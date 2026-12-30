"""权限模块：按当前应用端选择导入路径，返回实际提示和入口状态。"""

import allure
from playwright.sync_api import Page

from config.domain import EndType
from pageobjects.ide.auth_page import AuthPage
from pageobjects.ide.ide_page import IDEPage
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()
DEFAULT_TEMPLATE = "系统默认权限模板"


class AuthService:
    def __init__(self, page: Page):
        self.auth_page = AuthPage(page)
        self.ide_page = IDEPage(page)

    def prepare_default_permissions(self) -> str | None:
        """仅纯 H5 跳过，不能把页面树未加载误认为无 PC 端。"""
        if set(self.ide_page.frontend_ends()) == {EndType.H5}:
            logger.info("应用无 PC 端，跳过默认权限模板")
            return None
        return self.import_auth_template()

    @allure.step("导入权限模板")
    def import_auth_template(self, template_name: str = DEFAULT_TEMPLATE) -> str:
        if EndType.PC not in self.ide_page.frontend_ends():
            raise ValueError("导入权限模块需要 PC 端，请先添加 PC 端")
        self.auth_page.open_permissions()
        if template_name == DEFAULT_TEMPLATE:
            self.auth_page.click_exact_text("系统默认")
        self.auth_page.select_template(template_name)
        self.auth_page.click_confirm()
        return self.auth_page.read_import_message()

    def has_permission_entry(self) -> bool:
        if self.ide_page.has_tab("权限"):
            self.ide_page.switch_to_tab("权限")
            return self.auth_page.permission_entry_visible()
        self.ide_page.switch_to_tab("页面")
        return self.auth_page.permission_center_visible()
