"""版本比较（纯逻辑，无 UI）"""

from packaging.version import Version

from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


def normalize_version(version: str) -> str:
    """归一化为 x.y.z"""
    parts = str(version).strip().lstrip("Vv").split(".")
    while len(parts) < 3:
        parts.append("0")
    return ".".join(parts)


def compare_version(current_version: str, target_version: str) -> bool:
    """返回 current > target"""
    current = normalize_version(current_version)
    target = normalize_version(target_version)
    logger.info(f"当前版本为 {current}，目标版本为 {target}")
    return Version(current) > Version(target)
