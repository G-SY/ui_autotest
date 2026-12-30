"""各阶段即时采集现场；完整 pytest 协议结束后只结算最后一次尝试。"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest

from utils.failure_handler import get_handler_for_node, resolve_worker_id
from utils.logger_util import WorkerLogger
from utils.paths import relpath

logger = WorkerLogger.get_logger()
ENV_MARKERS = ("test", "internal", "external", "deliver")


def _marker_value(item, name):
    marker = item.get_closest_marker(name)
    if marker and marker.args:
        return marker.args[0]
    return None


class TestCaseOrganizer:
    @staticmethod
    def filter_by_owner(config, items, owner) -> int:
        selected, deselected = [], []
        for item in items:
            (selected if _marker_value(item, "owner") == owner else deselected).append(item)
        if deselected:
            config.hook.pytest_deselected(items=deselected)
            items[:] = selected
        return len(selected)


@dataclass
class Attempt:
    number: int
    duration: float = 0
    result: str = ""
    error: str = ""
    teardown_error: str = ""


class TestResultCollector:
    def __init__(self, config):
        self.config = config
        self.worker_id = resolve_worker_id(config)
        self.summary_dir = config._run_dir / "summary"
        self.results_summary = {}
        self.pending: dict[str, Attempt] = {}
        self._reporter = None
        self.is_record = bool(config.getoption("--is_record", default=False))

    @property
    def reporter(self):
        if self._reporter is None:
            from utils.result_reporter import ResultReporter

            self._reporter = ResultReporter()
        return self._reporter

    def _record(self, owner: str, nodeid: str, case: dict) -> None:
        bucket = self.results_summary.setdefault(
            owner,
            {
                "passed": 0,
                "failed": 0,
                "broken": 0,
                "error": 0,
                "flaky_passed": 0,
                "skipped": 0,
                "total": 0,
                "cases": {},
            },
        )
        previous = bucket["cases"].get(nodeid)
        if previous:
            bucket[previous["result"]] -= 1
        else:
            bucket["total"] += 1
        bucket[case["result"]] += 1
        bucket["cases"][nodeid] = case

    def _report(self, item, owner: str, case: dict) -> None:
        if not self.is_record or case["result"] == "skipped":
            return
        module_path = relpath(Path(str(item.fspath)).parent)
        markers = {m.name for m in item.iter_markers()}
        self.reporter.report_result(
            case_title=_marker_value(item, "description") or item.name,
            module=self.config._env_config.report_module(module_path),
            owner=owner,
            status=case["result"],
            error_msg="; ".join(filter(None, (case["error"], case.get("teardown_error")))),
            duration=case["duration"],
            env=next((e for e in ENV_MARKERS if e in markers), ""),
            execute_env=self.config.getoption("--env"),
            build_id=str(self.config.getoption("--build_id") or ""),
        )

    def process_report(self, item, call, report) -> None:
        nodeid = item.nodeid
        if report.when == "setup":
            previous = self.pending.get(nodeid)
            self.pending[nodeid] = Attempt(previous.number + 1, previous.duration) if previous else Attempt(1)
        attempt = self.pending[nodeid]
        attempt.duration += report.duration
        handler = get_handler_for_node(item)
        name = f"{nodeid}-attempt{attempt.number}"
        if report.failed:
            exc = call.excinfo
            error = f"{exc.typename}: {exc.value}"[:800] if exc else str(report.longrepr)[:800]
            if report.when == "teardown":
                attempt.teardown_error = error
                if attempt.result not in ("broken", "failed"):
                    attempt.result = "error"
            else:
                assertion = exc is not None and exc.errisinstance((AssertionError, pytest.fail.Exception))
                attempt.result = "failed" if report.when == "call" and assertion else "broken"
                attempt.error = error
            logger.error(f"{name} {report.when} 失败：{error}")
            if handler:
                handler.handle_failure(f"{name}-{report.when}", call)
        elif report.skipped and report.when != "teardown":
            attempt.result = "skipped"
        elif report.when == "setup" and handler:
            handler.start_chunk(name)
        elif report.when == "call" and report.passed:
            attempt.result = "flaky_passed" if attempt.number > 1 else "passed"
        if handler and report.when == "teardown":
            handler.stop_chunk()

    def finish_case(self, item) -> None:
        attempt = self.pending.pop(item.nodeid, None)
        if attempt is None:
            return
        owner = _marker_value(item, "owner") or "unknown"
        case = {
            "result": attempt.result or "broken",
            "error": attempt.error,
            "duration": round(attempt.duration, 2),
            "attempts": attempt.number,
        }
        if attempt.teardown_error:
            case["teardown_error"] = attempt.teardown_error
        self._record(owner, item.nodeid, case)
        logger.info(f"[{owner}] {item.nodeid} {case['result']}，共 {attempt.number} 次，耗时 {case['duration']}s")
        self._report(item, owner, case)

    def write_summary(self, duration: float) -> Path:
        self.summary_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "worker": self.worker_id,
            "time": datetime.now().isoformat(timespec="seconds"),
            "duration": round(duration, 1),
            "summary": self.results_summary,
        }
        path = self.summary_dir / f"summary_{self.worker_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(f"结果已写入 {relpath(path)}")
        return path

    def merge_workers(self) -> None:
        for file in sorted(self.summary_dir.glob("summary_*.json")):
            if file.name == "summary_master.json":
                continue
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
                for owner, bucket in data["summary"].items():
                    for nodeid, case in bucket["cases"].items():
                        self._record(owner, nodeid, case)
            except (OSError, ValueError, KeyError) as exc:
                logger.error(f"无法合并结果分片 {file.name}：{exc}")

    def print_summary(self) -> None:
        logger.info("执行结果汇总（按负责人）")
        for owner, bucket in self.results_summary.items():
            logger.info(
                f"  {owner}: 通过 {bucket['passed']} | flaky通过 {bucket['flaky_passed']} | "
                f"失败 {bucket['failed']} | 异常 {bucket['broken']} | 清理异常 {bucket['error']} | "
                f"跳过 {bucket['skipped']} | 合计 {bucket['total']}"
            )
            for nodeid, case in bucket["cases"].items():
                if case["result"] not in ("passed", "skipped"):
                    logger.warning(f"{nodeid}: {case['result']} {case['error']} {case.get('teardown_error', '')}")
