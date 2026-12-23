"""
权限业务服务：导入权限模板（通过右键 PC端节点 → 权限模块配置）
"""
import re

from playwright.sync_api import Page, expect

from pageobjects.ide.auth_page import AuthPage
from pageobjects.ide.ide_page import IDEPage
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

DEFAULT_TEMPLATE = "系统默认权限模板"


class AuthService:
    def __init__(self, page: Page):
        self.page = page
        self.auth_page = AuthPage(page)
        self.ide_page = IDEPage(page)

    def import_auth_template(self, template_name: str = DEFAULT_TEMPLATE) -> "AuthService":
        """导入权限模板并等待「导入成功」提示"""
        logger.info(f"开始导入权限模板: {template_name}")

        self.auth_page.pc_node.click(button="right")
        expect(self.page.get_by_text("权限模块配置")).to_be_visible(timeout=10000)
        self.page.get_by_role("menuitem", name="权限模块配置").click()

        self._select_auth_template(template_name)
        self.auth_page.click_confirm()

        expect(self.auth_page.import_success_message).to_have_text("导入成功", timeout=240000)
        logger.info(f"导入权限模板 {template_name} 成功")
        return self

    def verify_auth_module_imported(self) -> "AuthService":
        """校验权限模块已生效（按 IDE 版本兼容）

        - 旧版（有独立「权限」tab）：切换后能看到 PC端 权限节点或「新建角色」入口
        - 新版 IDE 4.x（导航为 页面/逻辑/数据/流程/Spec…，无「权限」tab）：
          导入模板后页面树中会出现模板自带的 login / permissionCenter 等页面
        """
        if self.ide_page.tab_button("权限").count() > 0:
            self.ide_page.switch_to_tab("权限")
            pc_node = self.auth_page.pc_node
            role_entry = self.auth_page.new_role_button
            pc_node.or_(role_entry).first.wait_for(state="visible", timeout=15000)
            logger.info("权限 tab 已显示权限节点/角色管理入口")
            return self

        self.ide_page.switch_to_tab("页面")
        template_page = self.page.locator("#app").get_by_text(re.compile(r"permissionCenter|权限中心"))
        expect(template_page.first).to_be_visible(timeout=15000)
        logger.info("页面树已出现权限模板页面（permissionCenter / 权限中心）")
        return self

    def _select_auth_template(self, template_name: str):
        """选择权限模板：旧版是树形结构需先展开父节点「系统默认」，然后打开模板行的开关"""
        if template_name == DEFAULT_TEMPLATE:
            self.auth_page.click_exact_text("系统默认")
        self.auth_page.select_template(template_name)
