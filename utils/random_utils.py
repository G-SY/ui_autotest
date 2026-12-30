"""随机值生成"""

import random
import string


def generate_random_string_lowercase(length: int) -> str:
    """包含小写和数字的随机值（可用于应用标识）"""
    chars = string.ascii_lowercase + string.digits
    return "".join(random.choice(chars) for _ in range(length))
