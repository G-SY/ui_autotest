"""随机值生成与应用名称工具"""
import random
import string

from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


def generate_random_string_lowercase(length: int) -> str:
    """包含小写和数字的随机值（可用于应用标识）"""
    chars = string.ascii_lowercase + string.digits
    return "".join(random.choice(chars) for _ in range(length))


def get_tem_app_name(app_name: str) -> str:
    """按 DR5：用唯一随机后缀命名，避免并行/残留数据冲突"""
    template_name = app_name + generate_random_string_lowercase(3)
    logger.debug(f"生成的临时应用名称为：{template_name}")
    return template_name
