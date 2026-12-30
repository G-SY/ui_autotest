"""应用、端和发布配置的业务枚举。"""

from enum import Enum


class AppType(str, Enum):
    """应用类型（创建应用表单的勾选项）"""

    PC = "PC"
    H5 = "H5"
    PC_H5 = "PC+H5"


class EndType(str, Enum):
    PC = "pc"
    H5 = "h5"

    @classmethod
    def for_app(cls, app_type: AppType) -> tuple["EndType", ...]:
        return {AppType.PC: (cls.PC,), AppType.H5: (cls.H5,), AppType.PC_H5: (cls.PC, cls.H5)}[app_type]


class ComponentType(str, Enum):
    """组件库框架"""

    VUE2 = "Vue2"
    VUE3 = "Vue3"
    REACT = "React"


class DbType(str, Enum):
    AUTO = "平台生成（MySQL）"
    MANUAL_SET = "手动设置"


class DeploymentType(str, Enum):
    """发布环境"""

    DEV = "dev"
    PROD = "prod"


class AppEnv(str, Enum):
    DEV = "开发环境"
    PROD = "生产环境"


class DeploymentSpec(str, Enum):
    NORMAL = "常规规格"
    LARGE = "大规格"
    EXTRA_LARGE = "超大规格"


class SwitchType(str, Enum):
    ON = "on"
    OFF = "off"
