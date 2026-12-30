"""
权限管理Page Object
负责权限模块配置弹窗的元素定位和基础操作（导入权限模板）
"""

import re

from playwright.sync_api import Locator

from pageobjects.base_page import BasePage


class AuthPage(BasePage):
    """权限管理Page Object"""

    # ============ 元素定位器 ============

    @property
    def import_template_button(self) -> Locator:
        """导入权限模板按钮"""
        return self.page.get_by_role("button", name="导入权限模板")

    @property
    def confirm_button(self) -> Locator:
        """确定按钮"""
        return self.page.get_by_role("button", name="确定")

    @property
    def pc_node(self) -> Locator:
        """PC端节点"""
        return self.page.locator('[data-test-id="frontend-pc"]').get_by_text("PC端")

    @property
    def import_success_message(self) -> Locator:
        """导入成功消息"""
        return self.page.locator("//p[contains(@class,'el-message__content')]")

    @property
    def new_role_button(self) -> Locator:
        return self.page.get_by_text("新建角色", exact=True)

    @property
    def permission_center(self) -> Locator:
        return self.page.locator("#app").get_by_text(re.compile(r"permissionCenter|权限中心"))

    def read_import_message(self) -> str:
        message = self.import_success_message.filter(has_text="导入").last
        message.wait_for(state="visible", timeout=240000)
        return message.inner_text().strip()

    def permission_entry_visible(self) -> bool:
        return self.wait_for_state(self.pc_node.or_(self.new_role_button).first, "visible")

    def permission_center_visible(self) -> bool:
        return self.wait_for_state(self.permission_center.first, "visible")

    def open_permissions(self) -> None:
        self.pc_node.click(button="right")
        self.page.get_by_role("menuitem", name="权限模块配置").click(timeout=10000)

    # ============ 基础操作方法 ============

    def click_import_template(self) -> "AuthPage":
        """点击导入权限模板按钮"""
        self.logger.debug("点击导入权限模板按钮")
        self.import_template_button.click()
        return self

    def click_exact_text(self, text: str) -> bool:
        """点击精确匹配文本的元素（存在且唯一时才点），返回是否点击

        用于树节点等嵌套结构：模板名可能拆成「系统默认」+「权限模板」两级，需要先点父节点再点子节点
        """
        target = self.page.get_by_text(text, exact=True)
        if target.count() == 1:
            target.click()
            return True
        return False

    def select_template(self, template_name: str) -> "AuthPage":
        """选中权限模板：模板行右侧有一个开关（el-switch），打开后「确定」才可用

        模板行结构：<span> 系统默认权限模板 <div class="el-switch"><input role="switch" ...></div></span>
        直接点文本不会选中（点击落在行中间空白处），必须点开关本身。
        """
        row = self.page.get_by_text(template_name, exact=True)
        row.wait_for(state="visible", timeout=15000)
        switch_input = row.locator("input[role='switch']")
        if switch_input.count() == 0 or switch_input.get_attribute("aria-checked") != "true":
            row.locator(".el-switch__core").click()
        return self

    def click_confirm(self) -> "AuthPage":
        """点击确定按钮"""
        self.logger.debug("点击确定按钮")
        self.confirm_button.click()
        return self
