"""
日志模块 - 支持 xdist 多 worker 日志隔离

- 模块级调用 logger = WorkerLogger.get_logger() 得到代理 logger
- 代理在每次写日志时动态解析当前 worker_id，写入本批次 logs/autotest_<worker_id>.log
- propagate=False：日志只经由本模块的 handler 输出一次，不会被 pytest 的 live-log 重复捕获
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from utils.paths import LOGS_DIR

_LOG_FORMAT = "%(asctime)s [%(levelname)s] [%(worker_id)s] %(filename)s:%(lineno)d - %(message)s"
_MAX_BYTES = 50 * 1024 * 1024
_BACKUP_COUNT = 10

_initialized_loggers: dict = {}
_log_dir = LOGS_DIR


def configure_log_dir(path: Path) -> None:
    """同一进程多次调用 pytest.main 时关闭上一批次的日志句柄。"""
    global _log_dir
    for logger in _initialized_loggers.values():
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()
        logger.filters.clear()
    _initialized_loggers.clear()
    _log_dir = path


class _WorkerIdFilter(logging.Filter):
    def __init__(self, worker_id: str):
        super().__init__()
        self.worker_id = worker_id

    def filter(self, record):
        record.worker_id = self.worker_id
        return True


def _resolve_worker_id() -> str:
    return os.environ.get("PYTEST_XDIST_WORKER", "master")


def _console_level() -> int:
    return getattr(logging, os.environ.get("UI_TEST_LOG_LEVEL", "INFO").upper(), logging.INFO)


def _create_real_logger(worker_id: str) -> logging.Logger:
    if worker_id in _initialized_loggers:
        return _initialized_loggers[worker_id]

    logger = logging.getLogger(f"uitest.worker_{worker_id}")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    if not logger.handlers:
        _log_dir.mkdir(parents=True, exist_ok=True)
        formatter = logging.Formatter(_LOG_FORMAT)

        file_handler = RotatingFileHandler(
            filename=str(_log_dir / f"autotest_{worker_id}.log"),
            maxBytes=_MAX_BYTES,
            backupCount=_BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(logging.DEBUG)
        logger.addHandler(file_handler)

        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        console_handler.setLevel(_console_level())
        logger.addHandler(console_handler)

        logger.addFilter(_WorkerIdFilter(worker_id))

    _initialized_loggers[worker_id] = logger
    return logger


class _ProxyLogger:
    """代理 logger：延迟到真正写日志时再解析 worker_id"""

    def _real(self) -> logging.Logger:
        return _create_real_logger(_resolve_worker_id())

    def debug(self, msg, *args, **kwargs):
        self._real().debug(msg, *args, **kwargs)

    def info(self, msg, *args, **kwargs):
        self._real().info(msg, *args, **kwargs)

    def warning(self, msg, *args, **kwargs):
        self._real().warning(msg, *args, **kwargs)

    def error(self, msg, *args, **kwargs):
        self._real().error(msg, *args, **kwargs)

    def critical(self, msg, *args, **kwargs):
        self._real().critical(msg, *args, **kwargs)

    def exception(self, msg, *args, **kwargs):
        self._real().exception(msg, *args, **kwargs)

    def log(self, level, msg, *args, **kwargs):
        self._real().log(level, msg, *args, **kwargs)

    def isEnabledFor(self, level):
        return self._real().isEnabledFor(level)

    @property
    def handlers(self):
        return self._real().handlers


_proxy_logger = _ProxyLogger()


class WorkerLogger:
    @staticmethod
    def get_logger(worker_id: str | None = None):
        """无参返回代理 logger（推荐）；指定 worker_id 返回该 worker 的真实 logger"""
        if worker_id is not None:
            return _create_real_logger(worker_id)
        return _proxy_logger
