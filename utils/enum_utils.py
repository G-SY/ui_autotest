"""框架结果状态。业务枚举已移至 config.domain，保留原导入路径。"""

from enum import Enum

from config.domain import AppEnv, AppType, ComponentType, DbType, DeploymentSpec, DeploymentType, EndType, SwitchType

__all__ = [
    "AppEnv",
    "AppType",
    "ComponentType",
    "DbType",
    "DeploymentSpec",
    "DeploymentType",
    "EndType",
    "SwitchType",
    "ExecuteResult",
]


class ExecuteResult(str, Enum):
    SUCCESS = "成功"
    FAIL = "失败"
    UNSTABLE = "不稳定"
