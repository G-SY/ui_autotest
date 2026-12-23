"""框架预检：在 pytest_configure 阶段把"环境跑不起来"的问题提前暴露成友好提示"""
import os

import pytest

from config.settings import ConfigError, EnvironmentConfig
from utils.logger_util import WorkerLogger
from utils.paths import ARTIFACT_DIRS, AUTH_DIR, LOGS_DIR, SUMMARY_DIR, auth_state_file, clean_artifacts, ensure_dirs, relpath

logger = WorkerLogger.get_logger()


class FrameworkPrecheck:
    def __init__(self, config):
        self.config = config
        self.env = (config.getoption("--env", default="test") or "test").strip()

    def run(self) -> EnvironmentConfig:
        env_config = self._load_env_config()
        self._validate_config(env_config)
        self._prepare_dirs()
        self._validate_reporter()
        self._clean_artifacts()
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
                f"环境 [{cfg.env}] 未配置账号密码（credentials.username/password，或设置 TEST_USERNAME/TEST_PASSWORD）"
            )
        if not cfg.base_url.startswith(("http://", "https://")):
            raise pytest.UsageError(f"base_url 必须以 http(s):// 开头: {cfg.base_url}")

    @staticmethod
    def _prepare_dirs():
        ensure_dirs(LOGS_DIR, SUMMARY_DIR, AUTH_DIR, *ARTIFACT_DIRS)

    def _validate_reporter(self):
        if not self.config.getoption("--is_record", default=False):
            return
        missing = [k for k in ("RESULT_REPORT_AK", "RESULT_REPORT_SK", "LCTP_BASE_URL") if not os.environ.get(k)]
        if missing:
            raise pytest.UsageError(f"--is_record 需要设置环境变量 {missing}")

    def _clean_artifacts(self):
        from utils.failure_handler import resolve_worker_id
        if resolve_worker_id(self.config) == "master":
            removed = clean_artifacts()
            logger.info(f"已清理 {removed} 个产物目录（output/screenshots/traces/diagnostics）")

    @staticmethod
    def _log_state(cfg: EnvironmentConfig):
        state = auth_state_file(cfg.env)
        if cfg.is_mock:
            state_desc = "mock（内存模拟，不读写登录态文件）"
        else:
            state_desc = f"{relpath(state)}（存在，将复用）" if state.exists() else f"{relpath(state)}（不存在，首次将执行登录）"
        logger.info(
            f"环境={cfg.env} | base_url={cfg.base_url} | IDE={cfg.ide_version} | "
            f"配置={relpath(cfg.config_path)} | 登录态={state_desc}"
        )
