"""
lctp 结果上报（可选，公司内部集成）

默认关闭。开启方式：
    pytest --is_record
并设置环境变量 RESULT_REPORT_AK / RESULT_REPORT_SK / LCTP_BASE_URL（预检会校验，仓库内不硬编码任何上报地址）。
上报失败只记录 warning，绝不影响用例结果。
"""

import os

import requests

from utils.enum_utils import ExecuteResult
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

_STATUS_MAP = {
    "passed": ExecuteResult.SUCCESS.value,
    "flaky_passed": ExecuteResult.UNSTABLE.value,
    "failed": ExecuteResult.FAIL.value,
    "broken": ExecuteResult.FAIL.value,
    "error": ExecuteResult.FAIL.value,
}
CASE_TYPE_MAPPING = {
    "测试环境": "test",
    "内部SaaS环境": "internal",
    "外部SaaS环境": "external",
    "私有化部署环境": "deliver",
}


class ResultReporter:
    def __init__(self):
        self.ak = os.environ.get("RESULT_REPORT_AK", "")
        self.sk = os.environ.get("RESULT_REPORT_SK", "")
        self.base_url = os.environ.get("LCTP_BASE_URL", "").rstrip("/")
        self.timeout = 10

    @property
    def enabled(self) -> bool:
        return bool(self.ak and self.sk and self.base_url)

    def report_result(
        self, *, case_title, module, owner, status, error_msg="", duration=0.0, env="", execute_env="", build_id=""
    ):
        if not self.enabled:
            return
        payload = {
            "caseTitle": case_title,
            "module": module,
            "owner": owner,
            "result": _STATUS_MAP.get(status, status),
            "errorMsg": error_msg,
            "duration": duration,
            "env": CASE_TYPE_MAPPING.get(env, env),
            "executeEnv": execute_env,
            "buildId": build_id,
        }
        try:
            resp = requests.post(
                f"{self.base_url}/api/ui/autotest/result",
                json=payload,
                headers={"Authorization": f"{self.ak}:{self.sk}"},
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                logger.warning(f"结果上报非 200: {resp.status_code} {resp.text[:200]}")
        except Exception as e:
            logger.warning(f"结果上报失败: {e}")
