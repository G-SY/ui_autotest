"""框架预检：在 pytest_configure 阶段把"环境跑不起来"的问题提前暴露成友好提示"""

import os
import platform
import tempfile

import pytest

from config.settings import ConfigError, EnvironmentConfig
from utils.logger_util import WorkerLogger
from utils.paths import auth_state_file, relpath

logger = WorkerLogger.get_logger()


class FrameworkPrecheck:
    def __init__(self, config):
        self.config = config
        self.env = (config.getoption("--env", default="test") or "test").strip()

    @staticmethod
    def prepare_platform() -> None:
        if platform.system() == "Windows":
            path = os.path.join(tempfile.gettempdir(), "uitest_tmp")
            os.makedirs(path, exist_ok=True)
            os.environ["TMP"] = os.environ["TEMP"] = path
            tempfile.tempdir = None

    def run(self) -> EnvironmentConfig:
        env_config = self._load_env_config()
        self._validate_config(env_config)
        self._validate_reporter()
        self._log_state(env_config)
        return env_config

    def _load_env_config(self) -> EnvironmentConfig:
        try:
            return EnvironmentConfig(self.env)
        except ConfigError as e:
            raise pytest.UsageError(f"环境配置加载失败: {e}") from e

    @staticmethod
    def _validate_config(cfg: EnvironmentConfig):
        missing = cfg.missing_required()
        if missing:
            raise pytest.UsageError(f"环境 [{cfg.env}] 缺少关键配置: {missing}（{relpath(cfg.config_path)}）")
        if not cfg.get("username", "") or not cfg.get("password", ""):
            raise pytest.UsageError(
                f"环境 [{cfg.env}] 未配置账号密码（credentials.username/password，或设置环境变量 TEST_USERNAME/TEST_PASSWORD；"
                f"配置文件目录可用 UI_TEST_CONFIG_DIR 指定）"
            )
        if not cfg.base_url.startswith(("http://", "https://")):
            raise pytest.UsageError(f"base_url 必须以 http(s):// 开头: {cfg.base_url}")

    def _validate_reporter(self):
        if not self.config.getoption("--is_record", default=False):
            return
        missing = [k for k in ("RESULT_REPORT_AK", "RESULT_REPORT_SK", "LCTP_BASE_URL") if not os.environ.get(k)]
        if missing:
            raise pytest.UsageError(f"--is_record 需要设置环境变量 {missing}")

    @staticmethod
    def _log_state(cfg: EnvironmentConfig):
        state = auth_state_file(cfg)
        if cfg.is_mock:
            state_desc = "mock（内存模拟，不读写登录态文件）"
        else:
            state_desc = (
                f"{relpath(state)}（存在，将复用）" if state.exists() else f"{relpath(state)}（不存在，首次将执行登录）"
            )
        logger.info(
            f"环境={cfg.env} | base_url={cfg.base_url} | IDE={cfg.ide_version} | "
            f"配置={relpath(cfg.config_path)} | 登录态={state_desc}"
        )
