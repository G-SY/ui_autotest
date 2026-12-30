"""
应用服务 - 应用生命周期的业务编排（创建 / 删除）

职责划分：
- 数据工厂：make_app_config（DR5 随机后缀命名）
- Dashboard 导航：goto_dashboard / is_card_view / query_by_name
- 创建：create_app（空白应用 → 创建响应 → 端配置完成）
- 删除：delete_app（导航 → 删除 → 确认 → 等待成功提示）
"""

import time
from typing import Optional

from packaging.version import Version
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Response
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from pydantic import BaseModel

from config.domain import AppType, ComponentType, EndType
from config.settings import EnvironmentConfig
from pageobjects.platform.dashboard_page import DashboardPage
from testservices.platform.app_api import STATUS_DELETE_FAILED, STATUS_DELETING, STATUS_GONE, AppApi
from utils.common_request_utils import wait_for_api_response
from utils.logger_util import WorkerLogger
from utils.random_utils import generate_random_string_lowercase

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
    def make_app_config(
        prefix: str = "uicore", component_type: ComponentType = ComponentType.VUE3, app_type: AppType = AppType.PC
    ) -> AppConfig:
        name = prefix + generate_random_string_lowercase(3)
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

    def goto_dashboard(self) -> None:
        self.dashboard_page.open(self.env_config.app_list_full_url)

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
            app_id = self._submit_creation(app)
            logger.info(f"应用创建成功：{app.app_name} app_id={app_id}")
            return app_id
        except Exception as e:
            logger.error(f"应用创建失败: {app.app_name}: {e}")
            raise

    def _fill_all_fields(self, app: AppConfig) -> None:
        ends = EndType.for_app(app.app_type)
        for end in sorted(EndType, key=lambda e: e not in ends):
            self.dashboard_page.set_frontend_checked(end, end in ends)
        self.dashboard_page.fill_app_name(app.app_name)
        self.dashboard_page.fill_app_identification(app.app_identification)
        self.dashboard_page.fill_app_description(app.app_description)
        if app.update_app_version:
            self.dashboard_page.toggle_default_version()
        if EndType.PC in ends and app.component_type != ComponentType.VUE3:
            self.dashboard_page.select_component(app.component_type.value)
        self._configure_database(app.database)

    def _configure_database(self, db: DatabaseConfig) -> None:
        if Version(self.env_config.ide_version) > Version("3.14.0"):
            logger.info(f"IDE 版本 {self.env_config.ide_version} > 3.14.0，跳过数据库配置")
            return
        if db.dev_link and db.pro_link and db.pro_name:
            self.dashboard_page.configure_env_database(db.dev_link, db.dev_name, is_dev=True)
            self.dashboard_page.configure_env_database(db.pro_link, db.pro_name, is_dev=False)
        elif db.dev_link:
            self.dashboard_page.toggle_production_env()
            self.dashboard_page.configure_env_database(db.dev_link, db.dev_name, is_dev=True)

    @staticmethod
    def _creation_result(response: Response, stage: str):
        if not response.ok:
            raise RuntimeError(f"{stage}失败：HTTP {response.status}")
        try:
            body = response.json()
        except (ValueError, PlaywrightError) as exc:
            raise RuntimeError(f"{stage}未返回有效 JSON") from exc
        if not isinstance(body, dict) or body.get("success") is not True:
            message = body.get("msg") if isinstance(body, dict) else "响应格式异常"
            raise RuntimeError(f"{stage}失败：{str(message)[:200]}")
        return body.get("result")

    def _submit_creation(self, app: AppConfig) -> str:
        """仅提交一次。IDE 由 opened_ide 独立打开，不依赖浏览器是否允许弹窗。"""
        stage = "创建应用"
        try:
            with self.dashboard_page.creation_events() as configs:
                created = self.dashboard_page.submit_creation(app.app_name)
                app_id = self._creation_result(created, stage)
                if not isinstance(app_id, str) or not app_id.strip():
                    raise RuntimeError("创建应用响应缺少有效 appId")
                # 先记录本次创建返回的 ID，后续配置失败时仍可核对并回收。
                app.app_id = app_id
                stage = "配置应用端"
                configured = self.dashboard_page.wait_for_configuration(app_id, configs)
                self._creation_result(configured, stage)
                return app_id
        except PlaywrightTimeoutError as exc:
            raise RuntimeError(f"{stage}超时：{app.app_name}，未重复提交，请核对创建结果") from exc

    # ---------- 删除 ----------

    def delete_app(
        self, app: AppConfig, api_timeout: int = 600000, list_polls: int = 6, poll_interval: int = 30
    ) -> None:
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
            logger.info(
                f"删除接口已返回（HTTP {response.status}，耗时 {time.time() - start:.1f}s），查询应用列表确认删除结果"
            )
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
        raise RuntimeError(f"应用 {app.app_name} 清理超时，应用列表仍存在该应用")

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


class AppLifecycle:
    """管理临时应用所有权。删除请求一旦发出，确认超时也不重复提交。"""

    def __init__(self, service: AppService, api: AppApi, env: EnvironmentConfig):
        self.service = service
        self.api = api
        self.env = env

    def create(self, params: dict) -> AppConfig:
        app = self.service.make_app_config(
            prefix=params.get("prefix", "uicore"),
            component_type=params.get("component_type", ComponentType.VUE3),
            app_type=params.get("app_type", AppType.PC),
        )
        app.database = self.service.database_from_env(self.env)
        if self.api.find_app(app.app_name) is not None:
            raise RuntimeError(f"应用名称已存在，停止创建：{app.app_name}")
        self.service.goto_dashboard()
        try:
            self.service.create_app(app)
        except Exception:
            if app.app_id:
                try:
                    self.cleanup(app, strict=False)
                except Exception:
                    logger.exception(f"创建中断后的清理失败：{app.app_name}，请手动核对")
            raise
        if not app.app_id:
            raise RuntimeError(f"没有取得应用 ID，需核对本次创建结果：{app.app_name}")
        return app

    def cleanup(self, app: AppConfig, *, strict: bool) -> None:
        try:
            self._cleanup(app, strict)
        except Exception:
            logger.error(f"未确认清理结果，请核对应用 {app.app_name}（{app.app_id}），不要重复提交删除")
            raise

    def _cleanup(self, app: AppConfig, strict: bool) -> None:
        row = self.api.find_app(app.app_name)
        if not app.app_id or not row or row.get("appId") != app.app_id:
            raise RuntimeError("无法确认本次应用的名称和 ID，已停止自动删除")
        deleting = row.get("status") in (STATUS_DELETING, STATUS_DELETE_FAILED)
        if strict and not deleting:
            self.service.delete_app(
                app,
                api_timeout=int(self.env.get("delete_api_timeout", 600)) * 1000,
                list_polls=int(self.env.get("delete_list_polls", 6)),
                poll_interval=int(self.env.get("delete_list_interval", 30)),
            )
            return
        if not deleting:
            self.api.delete_app_async(app.app_id, app.app_name)
        timeout = float(
            self.env.get("delete_api_timeout", 600) if strict else self.env.get("delete_accept_timeout", 30)
        )
        accepted = (STATUS_GONE,) if strict else (STATUS_DELETING, STATUS_GONE)
        status = self.api.wait_until(app.app_name, lambda value: value in accepted, timeout=timeout)
        if status is None:
            raise RuntimeError(f"{timeout:g}s 内无法确认应用 {app.app_name} 删除状态，未重复提交")
        logger.info(f"应用 {app.app_name} 清理状态：{status}")
