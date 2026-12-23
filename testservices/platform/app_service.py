"""
应用服务 - 应用生命周期的业务编排（创建 / 删除）

职责划分：
- 数据工厂：make_app_config（DR5 随机后缀命名）
- Dashboard 导航：goto_dashboard / is_card_view / query_by_name
- 创建：create_app（空白应用 → popup → 解析 appId）
- 删除：delete_app（导航 → 删除 → 确认 → 等待成功提示）
"""
import time
from typing import Optional
from urllib.parse import parse_qs, urlparse

from packaging.version import Version
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from pydantic import BaseModel

from config.settings import EnvironmentConfig
from pageobjects.base_page import BasePage
from pageobjects.platform.dashboard_page import DashboardPage
from testservices.ide.ide_common_service import IDECommonService
from utils.common_request_utils import wait_for_api_response
from utils.enum_utils import AppType, ComponentType
from utils.logger_util import WorkerLogger
from utils.random_utils import get_tem_app_name
from utils.retry_utils import retry_until_success

logger = WorkerLogger.get_logger()


# ============ 数据模型 ============

class DatabaseConfig(BaseModel):
    """手动指定数据库时才填写；AUTO 数据源留空"""
    dev_link: Optional[str] = None
    dev_name: Optional[str] = None
    pro_link: Optional[str] = None
    pro_name: Optional[str] = None


class AppConfig(BaseModel):
    app_type: AppType = AppType.PC
    app_name: str
    app_identification: str
    app_description: str = ""
    component_type: ComponentType = ComponentType.VUE3
    update_app_version: bool = False
    database: DatabaseConfig = DatabaseConfig()
    app_id: Optional[str] = None
    app_execute_version: Optional[str] = None


# ============ 应用服务 ============

class AppService:
    def __init__(self, page: Page, env_config: EnvironmentConfig):
        self.page = page
        self.env_config = env_config
        self.dashboard_page = DashboardPage(page)

    # ---------- 数据工厂 ----------

    @staticmethod
    def make_app_config(prefix: str = "uicore",
                        component_type: ComponentType = ComponentType.VUE3,
                        app_type: AppType = AppType.PC) -> AppConfig:
        name = get_tem_app_name(prefix)
        return AppConfig(
            app_type=app_type,
            app_name=name,
            app_identification=name,
            app_description=f"{name}的描述",
            component_type=component_type,
        )

    @staticmethod
    def database_from_env(env_config: EnvironmentConfig) -> DatabaseConfig:
        """从 config 的 db_config 段读取手动数据库；没有则返回空（AUTO）"""
        db = env_config.section("db_config")
        if not db:
            return DatabaseConfig()
        return DatabaseConfig(
            dev_link=db.get("dev_link") or db.get("link"),
            dev_name=db.get("dev_name") or db.get("name"),
            pro_link=db.get("pro_link") or db.get("link"),
            pro_name=db.get("pro_name") or db.get("name"),
        )

    # ---------- Dashboard 导航 ----------

    def goto_dashboard(self):
        BasePage(self.page).goto(
            self.env_config.app_list_full_url,
            timeout=30000,
            wait_for_selector="text=我的应用",
            max_retries=2,
            reload_on_retry=True,
        )

    def is_card_view(self) -> bool:
        return self.dashboard_page.is_card_view()

    def query_by_name(self, name: str) -> int:
        self.dashboard_page.search_app(name)
        count = self.dashboard_page.get_app_count()
        logger.info(f'应用名称为"{name}"的数量：{count}')
        return count

    # ---------- 创建 ----------

    def create_app(self, app: AppConfig) -> str:
        """创建空白应用，返回 app_id 并写回 app.app_id"""
        logger.info(f"开始创建应用：{app.app_name}")
        try:
            self.dashboard_page.click_create_app()
            self.dashboard_page.click_create_blank_app()
            self._fill_all_fields(app)
            app_id = self._submit_creation(app.app_name)
            app.app_id = app_id
            logger.info(f"应用创建成功：{app.app_name} app_id={app_id}")
            return app_id
        except Exception as e:
            logger.error(f"应用创建失败: {app.app_name}: {e}")
            raise

    def _fill_all_fields(self, app: AppConfig):
        self.dashboard_page.set_app_type(app.app_type)
        self.dashboard_page.fill_app_name(app.app_name)
        self.dashboard_page.fill_app_identification(app.app_identification)
        self.dashboard_page.fill_app_description(app.app_description)
        if app.update_app_version:
            self.dashboard_page.toggle_default_version()
        self.dashboard_page.set_component_type(app.component_type, app.app_type)
        self._configure_database(app.database)

    def _configure_database(self, db: DatabaseConfig):
        if Version(self.env_config.ide_version) > Version("3.14.0"):
            logger.info(f"IDE 版本 {self.env_config.ide_version} > 3.14.0，跳过数据库配置")
            return
        if db.dev_link and db.pro_link and db.pro_name:
            self.dashboard_page.configure_env_database(db.dev_link, db.dev_name, is_dev=True)
            self.dashboard_page.configure_env_database(db.pro_link, db.pro_name, is_dev=False)
        elif db.dev_link:
            self.dashboard_page.toggle_production_env()
            self.dashboard_page.configure_env_database(db.dev_link, db.dev_name, is_dev=True)

    def _submit_creation(self, app_name: str) -> str:
        """提交创建：等待 popup → IDE 就绪 → 解析 appId；失败时尝试恢复"""
        popup = None
        try:
            with self.page.expect_popup(timeout=60000) as popup_info:
                self.dashboard_page.click_create_button()
            popup = popup_info.value
            logger.info(f"创建后弹出的 IDE 页面：{popup.url}")
            retry_until_success(popup, lambda p: IDECommonService(p).wait_for_ready(), error_msg="进入 IDE 可视化页面")
            return self._extract_app_id(popup.url)
        except (TimeoutError, RuntimeError, AssertionError, PlaywrightError) as e:
            logger.warning(f"创建后进入 IDE 失败: {e}，尝试恢复")
            if popup is None:
                raise RuntimeError("创建后弹窗页面未打开，无法恢复") from e
            return self._recover_app_id(popup, app_name)
        finally:
            if popup is not None:
                popup.close()

    @staticmethod
    def _extract_app_id(url: str) -> str:
        app_id = parse_qs(urlparse(url).query).get("appId", [None])[0]
        if not app_id:
            raise RuntimeError(f"无法从 URL 解析 appId: {url}")
        return app_id

    def _recover_app_id(self, popup: Page, app_name: str) -> str:
        url = popup.url
        if "/dashboard/achievement/applist" not in url:
            app_id = self._extract_app_id(url)
            logger.info(f"从弹窗 URL 恢复 app_id={app_id}")
            return app_id

        logger.warning("弹窗落在应用列表页，搜索应用后重新进入可视化开发")
        self.dashboard_page.search_app(app_name)
        designer = self.dashboard_page.click_design_app_button(self.is_card_view(), app_name)
        try:
            retry_until_success(designer, lambda p: IDECommonService(p).wait_for_ready(), error_msg="进入 IDE 可视化页面")
            return self._extract_app_id(designer.url)
        finally:
            designer.close()

    # ---------- 删除 ----------

    def delete_app(self, app: AppConfig, api_timeout: int = 600000, list_polls: int = 6, poll_interval: int = 30):
        """导航到应用中心并删除应用

        删除接口 POST /api/v1/lcpapp/delete 在服务端同步清理资源（已发布应用还要先停止 DEV/PROD 环境），
        测试环境实测响应需要 5~14 分钟，期间确认弹窗一直停留在 loading、不会出现成功提示；
        即使客户端断开，服务端也会继续删完。因此：
        1. 只点一次「确定」，以「接口返回」为第一信号（默认最多等 10 分钟）；
        2. 接口超时不再重复点击（重复请求只会在服务端排队），改为轮询应用列表；
        3. 最终以「应用从列表消失」为成功标准。
        """
        start = time.time()
        logger.info(f"开始删除应用：{app.app_name}")
        self.goto_dashboard()
        is_card = self.is_card_view()
        self.dashboard_page.click_delete_app_button(is_card, app.app_name)
        self.dashboard_page.click_delete_menu_item()
        self.dashboard_page.fill_delete_confirmation(app.app_identification)

        try:
            response = wait_for_api_response(
                self.page,
                self.dashboard_page.click_delete_confirm,
                lambda url: "lcpapp/delete" in url,
                timeout=api_timeout,
            )
            logger.info(f"删除接口已返回（HTTP {response.status}，耗时 {time.time() - start:.1f}s），查询应用列表确认删除结果")
            self._warn_if_delete_failed(response)
        except PlaywrightError as e:
            logger.warning(
                f"{api_timeout / 1000:.0f}s 内删除接口未返回（服务端可能仍在清理），"
                f"改为轮询应用列表 {list_polls} 次 × {poll_interval}s: {e}"
            )

        for i in range(list_polls):
            if not self.app_exists(app.app_name):
                logger.info(f"删除应用完成，耗时 {time.time() - start:.1f}s")
                return
            logger.info(f"应用 {app.app_name} 仍在列表中（第 {i + 1}/{list_polls} 次检查），{poll_interval}s 后重查")
            time.sleep(poll_interval)  # lint: allow time-sleep —— 轮询应用列表的间隔
        raise AssertionError(f"应用 {app.app_name} 删除后仍存在于应用列表，请检查删除接口是否正常")

    @staticmethod
    def _warn_if_delete_failed(response):
        """删除接口 HTTP 200 但业务失败时给出提示（例如被之前的删除请求处理过：应用不存在），最终仍以列表为准"""
        try:
            body = response.json()
        except Exception:
            return
        if isinstance(body, dict) and body.get("success") is False:
            logger.warning(f"删除接口返回失败：code={body.get('code')} msg={body.get('msg')}")

    def app_exists(self, app_name: str) -> bool:
        self.goto_dashboard()
        return self.query_by_name(app_name) > 0
