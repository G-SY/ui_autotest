"""
pytest 钩子：结果统计、失败现场采集、汇总输出。

xdist 约束：master 不执行用例，因此统计由每个进程写入 output/summary/summary_<worker>.json，
session 结束时 master 读取全部分片聚合并打印。

pytest-rerunfailures 约束：中间失败的 report 在 makereport 阶段 outcome 仍是 "failed"，
rerunfailures 在 pytest_runtest_protocol 结束后才把它改成 "rerun"。因此这里用
item.execution_count <= reruns 识别中间失败：只保存现场，不计数、不上报。
"""
import json
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pytest

from utils.failure_handler import get_handler_for_node, resolve_worker_id
from utils.logger_util import WorkerLogger
from utils.paths import SUMMARY_DIR, relpath

logger = WorkerLogger.get_logger()

MODULE_MAPPING = {"testcases/main_flow": "应用主流程"}
ENV_MARKERS = ("test", "internal", "external", "deliver")
PRIORITY_MARKERS = ("p0", "p1", "p2")


def _marker_value(item, name):
    marker = item.get_closest_marker(name)
    if marker and marker.args:
        return marker.args[0]
    return None


class TestCaseOrganizer:
    @staticmethod
    def filter_by_owner(config, items, owner) -> int:
        if not owner:
            return len(items)
        selected, deselected = [], []
        for item in items:
            (selected if _marker_value(item, "owner") == owner else deselected).append(item)
        if deselected:
            config.hook.pytest_deselected(items=deselected)
            items[:] = selected
        return len(selected)


class TestResultCollector:
    def __init__(self, config):
        self.config = config
        self.worker_id = resolve_worker_id(config)
        self.start_time = None
        self.results_summary = {}
        self._reporter = None
        self.is_record = bool(config.getoption("--is_record", default=False))

    @property
    def reporter(self):
        if self._reporter is None:
            from utils.result_reporter import ResultReporter
            self._reporter = ResultReporter()
        return self._reporter

    # ---------- 统计 ----------

    def _bucket(self, owner):
        return self.results_summary.setdefault(
            owner, {"passed": 0, "failed": 0, "broken": 0, "error": 0, "flaky_passed": 0, "total": 0, "cases": {}}
        )

    def _record(self, metadata, key, error_msg=""):
        duration = round(time.time() - self.start_time, 2) if self.start_time else 0
        bucket = self._bucket(metadata["owner"])
        bucket[key] += 1
        bucket["total"] += 1
        bucket["cases"][metadata["case_name"]] = {"result": key, "error": error_msg[:800], "duration": duration}
        self._report(metadata, key, error_msg, duration)

    def _report(self, metadata, result, error_msg, duration):
        if not self.is_record:
            return
        try:
            self.reporter.report_result(
                case_title=metadata["description"], module=metadata["module"], owner=metadata["owner"],
                status=result, error_msg=error_msg, duration=duration, env=metadata["env"],
                execute_env=self.config.getoption("--env", default="test"),
                build_id=str(self.config.getoption("--build_id", default=0) or ""),
            )
        except Exception as e:
            logger.warning(f"结果上报失败（不影响用例结果）: {e}")

    @staticmethod
    def _extract_metadata(item):
        module_path = relpath(Path(str(item.fspath)).parent)
        markers = {m.name for m in item.iter_markers()}
        return {
            "case_name": item.name,
            "nodeid": item.nodeid,
            "owner": _marker_value(item, "owner") or "unknown",
            "description": _marker_value(item, "description") or item.name,
            "priority": next((p for p in PRIORITY_MARKERS if p in markers), ""),
            "env": next((e for e in ENV_MARKERS if e in markers), ""),
            "module": MODULE_MAPPING.get(module_path, module_path),
            "is_unstable": "unstable" in markers,
        }

    @staticmethod
    def _error_text(call) -> str:
        excinfo = getattr(call, "excinfo", None)
        if excinfo is None:
            return ""
        return f"{excinfo.typename}: {excinfo.value}"[:1500]

    def _reruns_of(self, item) -> int:
        marker = item.get_closest_marker("flaky")
        try:
            if marker:
                return int(marker.kwargs.get("reruns", 0) or 0)
            return int(self.config.getoption("--reruns", default=0) or 0)
        except (ValueError, TypeError):
            return 0

    def _is_intermediate_rerun_failure(self, item, report) -> bool:
        if report.outcome != "failed":
            return False
        reruns = self._reruns_of(item)
        return reruns > 0 and getattr(item, "execution_count", 1) <= reruns

    # ---------- 报告处理 ----------

    def process_report(self, item, call, report):
        metadata = self._extract_metadata(item)
        handler = get_handler_for_node(item)
        owner = metadata["owner"]

        if self._is_intermediate_rerun_failure(item, report):
            attempt = getattr(item, "execution_count", 1)
            logger.warning(f"[{owner}] {item.name} 第 {attempt} 次执行失败，将重试（本次不计入统计）")
            if handler:
                handler.handle_failure(f"{item.name}-attempt{attempt}", call)
            return
        if report.outcome == "rerun":
            return

        if report.when == "setup":
            if report.failed:
                error = self._error_text(call)
                logger.error(f"[{owner}] {item.name} 前置阶段失败: {error}")
                self._record(metadata, "broken", error)
                if handler:
                    handler.handle_failure(item.name, call)
            elif report.passed:
                self.start_time = time.time()
                if handler:
                    handler.start_chunk(item.name)
            return

        if report.when == "call":
            if report.passed:
                rerun_count = getattr(report, "rerun", 0) or getattr(item, "execution_count", 1) - 1
                if rerun_count:
                    logger.warning(f"[{owner}] {item.name} 重试 {rerun_count} 次后通过（flaky）")
                    self._record(metadata, "flaky_passed")
                else:
                    logger.info(f"[{owner}] {item.name} 通过")
                    self._record(metadata, "passed")
                if handler:
                    handler.stop_chunk()
            elif report.failed:
                is_assertion = call.excinfo is not None and call.excinfo.errisinstance(
                    (AssertionError, pytest.fail.Exception)
                )
                error = self._error_text(call)
                logger.error(f"[{owner}] {item.name} 失败: {error}")
                self._record(metadata, "failed" if is_assertion else "broken", error)
                if handler:
                    handler.handle_failure(item.name, call)
            return

        if report.when == "teardown":
            if report.failed:
                error = self._error_text(call)
                logger.error(f"[{owner}] {item.name} teardown 失败: {error}")
                bucket = self._bucket(owner)
                case = bucket["cases"].setdefault(item.name, {"result": "broken", "error": "", "duration": 0})
                # 用例主体通过但清理失败：结果改为 error（清理异常），不能在汇总里记成通过
                if case.get("result") in ("passed", "flaky_passed"):
                    bucket[case["result"]] -= 1
                    bucket["error"] += 1
                    case["result"] = "error"
                case["teardown_error"] = error[:800]
                if handler:
                    handler.handle_failure(f"{item.name}-teardown", call)
            else:
                if self.start_time:
                    logger.info(f"[{owner}] {item.name} 执行耗时 {round(time.time() - self.start_time, 1)}s")
                self.start_time = None

    # ---------- 汇总 ----------

    def write_summary(self, duration: float):
        SUMMARY_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "worker": self.worker_id,
            "time": datetime.now().isoformat(timespec="seconds"),
            "duration": round(duration, 1),
            "summary": self.results_summary,
        }
        path = SUMMARY_DIR / f"summary_{self.worker_id}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        logger.info(f"结果分片已写入 {relpath(path)}")
        return path

    @staticmethod
    def print_summary():
        files = sorted(SUMMARY_DIR.glob("summary_*.json")) if SUMMARY_DIR.exists() else []
        if not files:
            logger.warning("未找到任何结果分片 output/summary/summary_*.json")
            return None
        merged = {}
        for file in files:
            try:
                with open(file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception as e:
                logger.warning(f"读取结果分片失败 {file.name}: {e}")
                continue
            for owner, bucket in data.get("summary", {}).items():
                target = merged.setdefault(owner, defaultdict(int, {"cases": {}}))
                for key in ("passed", "failed", "broken", "error", "flaky_passed", "total"):
                    target[key] += bucket.get(key, 0)
                target["cases"].update(bucket.get("cases", {}))

        logger.info("=" * 72)
        logger.info("执行结果汇总（按负责人）")
        not_passed = []
        for owner, bucket in merged.items():
            logger.info(
                f"  {owner}: 通过 {bucket['passed']} | flaky通过 {bucket['flaky_passed']} | "
                f"失败 {bucket['failed']} | 异常 {bucket['broken']} | 清理异常 {bucket['error']} | 合计 {bucket['total']}"
            )
            for name, case in bucket["cases"].items():
                if case.get("result") not in ("passed",) or case.get("teardown_error"):
                    not_passed.append(f"{owner} / {name} -> {case.get('result')} {case.get('error') or ''}".rstrip())
        if not_passed:
            logger.warning("未稳定通过用例：")
            for line in not_passed:
                logger.warning(f"  - {line}")
        logger.info("=" * 72)
        return merged
