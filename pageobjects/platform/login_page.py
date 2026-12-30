"""
登录页面对象
负责登录页面的元素定位和基础操作
"""

import re

from playwright.sync_api import Locator, Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from pageobjects.base_page import BasePage


class LoginPage(BasePage):
    """登录页面对象"""

    def __init__(self, page: Page):
        super().__init__(page)

    # ============ 元素定位器 ============

    @property
    def account_input(self) -> Locator:
        """账号输入框"""
        return self.page.locator("input[name='account']")

    @property
    def password_input(self) -> Locator:
        """密码输入框"""
        return self.page.locator("input[name='password']")

    @property
    def login_button(self) -> Locator:
        """兼容标准按钮和没有 button 角色的登录链接。"""
        label = re.compile(r"^登\s*录$")
        return self.page.get_by_role("button", name=label).or_(self.page.locator("a").filter(has_text=label))

    @property
    def normal_login_tab(self) -> Locator:
        """普通登录标签"""
        return self.page.get_by_text("普通登录", exact=True)

    # ============ 基础操作方法 ============

    def open(self, url: str) -> None:
        try:
            self.page.goto(url, timeout=60000, wait_until="domcontentloaded")
        except PlaywrightTimeoutError:
            self.page.goto(url, timeout=60000, wait_until="commit")
        self.page.wait_for_load_state("domcontentloaded", timeout=30000)
        expect(self.page).to_have_title("登录", timeout=30000)

    def close_announcement(self) -> bool:
        if self.page.get_by_text("公告").count() > 0:
            know_btn = self.page.get_by_text("知道了", exact=True)
            if know_btn.count() > 0:
                know_btn.click()
                return True
        return self.close_dialog_if_present("text=知道了")

    def fill_account(self, username: str) -> "LoginPage":
        """填写账号"""
        self.account_input.click()
        self.account_input.fill(username)
        return self

    def fill_password(self, password: str) -> "LoginPage":
        """填写密码"""
        self.password_input.click()
        self.password_input.fill(password)
        return self

    def click_login(self) -> "LoginPage":
        """点击登录按钮"""
        self.login_button.click()
        return self

    def wait_for_login_form(self, timeout: int = 60000) -> "LoginPage":
        """等待登录表单可见（登录页 JS 较慢，给 60s）"""
        expect(self.normal_login_tab).to_be_visible(timeout=timeout)
        return self
