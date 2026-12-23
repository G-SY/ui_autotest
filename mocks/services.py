"""
mock 服务层：与 testservices 中真实实现接口一致的内存实现

对应关系：
    LoginPageService   -> MockLoginPageService
    AppApi             -> MockAppApi
    AppService         -> MockAppService
    IDECommonService   -> MockIDECommonService
    AuthService        -> MockAuthService
    DeploymentService  -> MockDeploymentService

用例层与 fixture 只依赖接口，因此同一套用例既能在真实环境跑，也能在 --env=mock 下离线跑通。
"""
import time

from mocks.platform import get_platform
from testservices.platform.app_api import STATUS_DELETING, STATUS_GONE
from testservices.platform.app_service import AppService
from utils.enum_utils import DeploymentType
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


# ============ 登录 ============

class MockLoginPageService:
    def __init__(self, page, login_url: str, username: str, password: str):
        self.page = page
        self.login_url = login_url
        self.username = username
        self.password = password
        self.platform = get_platform()

    def load_and_authenticate(self):
        self.platform.ensure_authenticated(self.username)
        return self

    @staticmethod
    def close_announcement(page) -> bool:
        return False


# ============ 应用接口 ============

class MockAppApi:
    """替代 AppApi：应用列表 / 状态 / 删除全部走内存状态"""

    def __init__(self, context, base_url: str):
        self.context = context
        self.base_url = base_url.rstrip("/")
        self.platform = get_platform()

    def list_apps(self, keyword: str = "", size: int = 100) -> list:
        return self.platform.list_apps(keyword, size)

    def find_app(self, name: str):
        return self.platform.find_app(name)

    def app_status(self, name: str) -> str:
        row = self.find_app(name)
        return STATUS_GONE if row is None else str(row.get("status") or "")

    def wait_until(self, name: str, predicate, timeout: float = 30, interval: float = 3):
        deadline = time.time() + max(float(timeout), 0)
        while True:
            status = self.app_status(name)
            if predicate(status):
                return status
            if time.time() >= deadline:
                return None
            time.sleep(min(max(float(interval), 0), 0.05))

    def delete_app_async(self, app_id: str, app_name: str = "") -> None:
        self.platform.mark_deleting(app_id, app_name)

    def delete_app(self, app_id: str, app_name: str = "", timeout: float = 900):
        self.platform.mark_deleting(app_id, app_name)
        return None

    def join_delete_threads(self, timeout: float = 0) -> None:
        """mock 模式没有后台线程"""


# ============ 应用服务 ============

class MockAppService:
    """替代 AppService：创建 / 删除应用均为内存操作"""

    # 数据工厂复用真实实现，保证 mock 与真实环境的命名、DB 解析规则一致
    make_app_config = staticmethod(AppService.make_app_config)
    database_from_env = staticmethod(AppService.database_from_env)

    def __init__(self, page, env_config):
        self.page = page
        self.env_config = env_config
        self.platform = get_platform()

    def goto_dashboard(self):
        logger.info("[MOCK] 进入应用列表")
        return self

    def create_app(self, app) -> str:
        app.app_id = self.platform.create_app(app)
        return app.app_id

    def delete_app(self, app, api_timeout: int = 0, list_polls: int = 0, poll_interval: int = 0):
        app_id = getattr(app, "app_id", "") or ""
        self.platform.mark_deleting(app_id, app.app_name)
        self.platform.remove_app(app_id, app.app_name)
        return self


# ============ IDE ============

class _MockIDEPage:
    """替代 pageobjects.ide.ide_page.IDEPage 中被用例直接用到的方法"""

    def __init__(self):
        self.platform = get_platform()

    def get_issue_count(self) -> int:
        return self.platform.issue_count


class MockIDECommonService:
    def __init__(self, page, env_config=None):
        self.page = page
        self.env_config = env_config
        self.platform = get_platform()
        self.ide_page = _MockIDEPage()

    def wait_for_ready(self) -> bool:
        return True

    def goto_design_url(self, base_url: str, app_id: str, expected_version=None):
        if app_id not in self.platform.apps:
            raise AssertionError(f"[MOCK] 应用不存在，无法进入 IDE：appId={app_id}")
        if self.page is not None and hasattr(self.page, "goto"):
            self.page.goto(f"{base_url}/designer/app?appId={app_id}")
        logger.info(f"[MOCK] 已进入 IDE：appId={app_id}")
        if expected_version:
            self.check_ide_version(expected_version)
        return self

    def get_ide_version(self) -> str:
        env_config = self.env_config
        return str(env_config.ide_version) if env_config is not None else "0.0.0"

    def check_ide_version(self, expected_version: str) -> bool:
        logger.info(f"[MOCK] IDE 版本自检通过：配置 {expected_version}")
        return True

    def validate_results(self, initial_issue_count: int, operate: str, expect_issue_count: int = 0):
        new_issue_count = int(self.ide_page.get_issue_count()) - int(initial_issue_count)
        logger.info(f"[MOCK] 操作：{operate}，新发现 {new_issue_count} 个问题")
        assert new_issue_count == expect_issue_count, f"{operate}，新发现 {new_issue_count} 个问题（期望 {expect_issue_count}）"


# ============ 权限模块 ============

DEFAULT_TEMPLATE = "系统默认权限模板"


class MockAuthService:
    def __init__(self, page, env_config=None):
        self.page = page
        self.env_config = env_config
        self.platform = get_platform()

    def import_auth_template(self, template_name: str = DEFAULT_TEMPLATE):
        self.platform.import_auth_template(template_name)
        return self

    def verify_auth_module_imported(self):
        assert self.platform.auth_templates, "[MOCK] 权限模板尚未导入"
        logger.info("[MOCK] 权限模块已生效")
        return self


# ============ 发布 ============

class MockDeploymentService:
    def __init__(self, page, env_config=None):
        self.page = page
        self.env_config = env_config
        self.platform = get_platform()

    def signal_app_deploy(
            self,
            env: str,
            db_type=None,
            issue_count=None,
            deployment_type: DeploymentType = DeploymentType.DEV,
            db_name=None,
            deployment_spec=None,
            duplicate_num=None,
    ) -> dict:
        current = self.platform.current_app
        if not current:
            raise RuntimeError("[MOCK] 当前没有已创建的应用，无法发布")

        class _AppRef:
            app_id = current["appId"]
            app_identification = current.get("identification") or current["name"]

        stage = "dev" if deployment_type == DeploymentType.DEV else "prod"
        return self.platform.deploy(_AppRef, stage, env)

    def check_artifact_reachable(self, info: dict, attempts: int = 6, interval: int = 10, timeout: int = 30000) -> tuple:
        url = (info or {}).get("product_pc_url")
        if not url:
            return False, "未生成 PC 端访问地址"
        return self.platform.probe_artifact(url)

    def close_result_dialog(self):
        return self
