"""只在临时项目中执行故意失败的用例，不发送真实上报。"""

import json
import os
import shutil
import subprocess
import sys
from unittest.mock import Mock

import pytest

from testservices.platform.app_service import AppLifecycle, AppService
from utils.browser_manager import browser_context
from utils.failure_handler import FailureHandler
from utils.paths import PROJECT_ROOT, auth_lock_file, auth_state_file


@pytest.mark.parametrize("workers", [1, 2])
def test_final_result_after_retries_and_cleanup(tmp_path, workers):
    for folder in ("config", "utils", "mocks", "pageobjects", "testservices"):
        shutil.copytree(
            PROJECT_ROOT / folder, tmp_path / folder, ignore=shutil.ignore_patterns("__pycache__", "*.yaml", "*.yml")
        )
    for name in ("config/mock.yaml", "conftest.py", "pytest.ini"):
        shutil.copy(PROJECT_ROOT / name, tmp_path / name)
    (tmp_path / "test_sample.py").write_text(
        """
import json
from pathlib import Path
import pytest

@pytest.fixture(scope="session", autouse=True)
def local_reporter(pytestconfig):
    class Recorder:
        def report_result(self, **data):
            with (pytestconfig._run_dir / f"sent-{collector.worker_id}.jsonl").open("a") as f:
                print(json.dumps(data), file=f)
    collector = pytestconfig._result_collector
    collector._reporter = Recorder()
    collector.is_record = True

class TestA:
    @pytest.mark.flaky(reruns=1)
    def test_save(self):
        assert False, "business assertion"

class TestB:
    def test_save(self):
        pass

@pytest.fixture
def cleanup():
    yield
    raise RuntimeError("cleanup failed")

def test_cleanup(cleanup):
    pass

@pytest.mark.flaky(reruns=1)
def test_recover(request):
    if request.node.execution_count == 1:
        raise RuntimeError("first attempt")

@pytest.mark.flaky(reruns=1)
def test_exhausted():
    raise RuntimeError("persistent failure")
""",
        encoding="utf-8",
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PYTEST_", "TEST_", "UI_TEST_", "RESULT_REPORT_", "LCTP_"))
    }
    previous = tmp_path / "report/run_previous/summary"
    previous.mkdir(parents=True)
    (previous / "summary_master.json").write_text("previous", encoding="utf-8")
    cmd = [sys.executable, "-m", "pytest", "--env=mock", "test_sample.py", "-q", "--tb=no"]
    if workers > 1:
        cmd.extend(["-n", str(workers)])
    result = subprocess.run(cmd, cwd=tmp_path, env=env, text=True, capture_output=True, timeout=60)
    assert result.returncode == 1, result.stdout + result.stderr
    assert (previous / "summary_master.json").read_text() == "previous"
    (run,) = [p for p in (tmp_path / "report").glob("run_*") if p.name != "run_previous"]
    summary = json.loads((run / "summary/summary_master.json").read_text())["summary"]["unknown"]
    cases = summary["cases"]
    assert summary["total"] == len(cases) == 5
    assert cases["test_sample.py::TestA::test_save"]["result"] == "failed"
    assert cases["test_sample.py::TestA::test_save"]["attempts"] == 1
    assert cases["test_sample.py::TestB::test_save"]["result"] == "passed"
    assert cases["test_sample.py::test_cleanup"]["result"] == "error"
    assert cases["test_sample.py::test_recover"]["result"] == "flaky_passed"
    assert cases["test_sample.py::test_exhausted"]["attempts"] == 2
    sent = [json.loads(line) for file in run.glob("sent-*.jsonl") for line in file.read_text().splitlines()]
    assert sorted(row["status"] for row in sent) == ["broken", "error", "failed", "flaky_passed", "passed"]
    assert "cleanup failed" in next(row["error_msg"] for row in sent if row["status"] == "error")


def test_login_state_and_lock_are_scoped_by_identity():
    cfg = Mock(env="test", base_url="https://qa.invalid", username="admin")
    values = {"tenant_id": "a"}
    cfg.get = values.get
    files = {auth_state_file(cfg)}
    for field, value in [("env", "prod"), ("base_url", "https://other.invalid"), ("username", "user")]:
        setattr(cfg, field, value)
        files.add(auth_state_file(cfg))
    values["tenant_id"] = "b"
    files.add(auth_state_file(cfg))
    assert len(files) == 5
    assert auth_lock_file(cfg) == auth_state_file(cfg).with_suffix(".lock")


def test_artifact_names_distinguish_same_suffix_and_sanitized_names():
    suffix = "::test_case[" + "value" * 40 + "]"
    assert FailureHandler._safe_name("a/b" + suffix) != FailureHandler._safe_name("a_b" + suffix)


def test_browser_initialization_failure_closes_context(monkeypatch, tmp_path):
    env = Mock(is_mock=False)
    env.get.return_value = ["example.invalid"]
    request = Mock()
    browser = Mock()
    request.getfixturevalue.side_effect = [browser, {}]
    context = browser.new_context.return_value
    context.route.side_effect = RuntimeError("route failed")
    monkeypatch.setattr("utils.browser_manager.auth_state_file", lambda cfg: tmp_path / "missing.json")
    with pytest.raises(RuntimeError, match="route failed"), browser_context(request, env):
        pytest.fail("初始化失败时不应返回上下文")
    context.close.assert_called_once()


@pytest.mark.parametrize("outcome", ["unknown", "lookup_failed", "other_id", "deleting"])
def test_cleanup_does_not_submit_twice(outcome):
    app = AppService.make_app_config()
    app.app_id = "new"
    api, service = Mock(), Mock()
    api.find_app.return_value = {
        "appId": "old" if outcome == "other_id" else "new",
        "status": "DELETING" if outcome == "deleting" else "ACTIVE",
    }
    api.wait_until.return_value = None
    if outcome == "lookup_failed":
        api.wait_until.side_effect = RuntimeError("lookup failed")
    if outcome == "deleting":
        api.wait_until.return_value = "DELETING"
        AppLifecycle(service, api, {}).cleanup(app, strict=False)
    else:
        with pytest.raises(RuntimeError):
            AppLifecycle(service, api, {}).cleanup(app, strict=False)
    assert api.delete_app_async.call_count == (0 if outcome in ("other_id", "deleting") else 1)
    service.delete_app.assert_not_called()
