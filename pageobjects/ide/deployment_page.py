"""
IDE 部署对话框页面对象
封装发布/预览对话框的所有 UI 元素和基础操作
"""

import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit

import allure
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page, Response, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from config.domain import EndType
from pageobjects.base_page import BasePage
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


class DeploymentPage(BasePage):
    """IDE 发布/预览页面对象"""

    # ============ 部署对话框 Locators ============

    @property
    def preview_button(self) -> Locator:
        """预览按钮"""
        return self.page.get_by_role("button", name="预览")

    @property
    def external_preview_button(self) -> Locator:
        return self.page.get_by_role("button", name="预 览")

    @property
    def publish_button(self) -> Locator:
        """发布按钮（生产环境）"""
        return self.page.get_by_role("button", name="发布")

    @property
    def confirm_button(self) -> Locator:
        """确认按钮"""
        return self.page.get_by_role("button", name="确定")

    @property
    def access_info_heading(self) -> Locator:
        """访问信息标题（部署完成标志）"""
        return self.page.get_by_role("heading", name="访问信息")

    @property
    def exception_dialog_title(self) -> Locator:
        """异常确认弹窗标题"""
        return self.page.locator("//div[contains(@class, 'el-message-box__title')]")

    @property
    def exception_dialog_message(self) -> Locator:
        """异常确认弹窗内容"""
        return self.page.locator("//div[contains(@class, 'el-message-box__message')]")

    # ============ 部署结果 Locators ============

    @property
    def access_info_dialog(self) -> Locator:
        """「访问信息」所在弹窗（制品 URL / 测试账号都在这个容器里）"""
        return self.page.get_by_role("dialog").filter(has=self.access_info_heading)

    @property
    def close_dialog_button(self) -> Locator:
        """关闭弹窗按钮"""
        return self.page.get_by_role("button", name="el.dialog.close")

    # ============ 部署操作 ============

    def select_ends(self, ends: tuple[EndType, ...]) -> None:
        # 先勾选目标端，避免切换时短暂取消全部前端。服务端由平台固定选择。
        group = self.page.locator(".el-checkbox-group:visible").filter(
            has=self.page.get_by_role("checkbox", name="PC端", exact=True)
        )
        expect(group).to_be_visible(timeout=15000)
        for end in sorted(EndType, key=lambda e: e not in ends):
            checkbox = group.get_by_role("checkbox", name=f"{end.value.upper()}端", exact=True)
            wanted = end in ends
            if checkbox.is_checked() != wanted:
                group.get_by_text(f"{end.value.upper()}端", exact=True).click()
        for end in EndType:
            checkbox = group.get_by_role("checkbox", name=f"{end.value.upper()}端", exact=True)
            expect(checkbox).to_be_checked(checked=end in ends)

    def start_preview(self) -> None:
        self.preview_button.click()

    def submit_preview(self, *, confirmation: bool, warning: bool) -> None:
        if warning:
            if confirmation:
                self.external_preview_button.click()
            self.handle_exception_dialog()
            self.wait_for_deployment("确定")
        else:
            self.wait_for_deployment("预 览" if confirmation else "预览")

    def open_release(self) -> None:
        self.publish_button.click()

    def confirm_release(self) -> None:
        self.wait_for_deployment("发 布")

    def wait_for_deployment(self, button_text: str, timeout: int = 300000) -> "DeploymentPage":
        """等待部署按钮可用 → 点击 → 等待访问信息出现"""
        expect(self.access_info_heading, "上次发布的访问信息尚未关闭").to_be_hidden()
        button = self.page.get_by_role("button", name=button_text, exact=True)
        expect(button).to_be_enabled(timeout=60000)
        button.click()
        expect(self.access_info_heading).to_be_visible(timeout=timeout)
        return self

    def handle_exception_dialog(self) -> "DeploymentPage":
        """等待异常确认弹窗出现并可用（不点击，留给 wait_for_deployment 点击）"""
        expect(self.exception_dialog_title).to_have_text("发布", timeout=2000)
        expect(self.confirm_button).to_have_attribute("aria-disabled", "false", timeout=60000)
        return self

    @staticmethod
    def _parse_urls(text: str, ends: tuple[EndType, ...]) -> dict:
        urls = {}
        current = None
        for line in text.splitlines():
            line = line.strip()
            label = re.match(r"^(PC|H5)端", line, re.I)
            if label:
                current = EndType(label[1].lower())
            if line.startswith(("http://", "https://")):
                end = current or (ends[0] if len(ends) == 1 else None)
                if end:
                    urls.setdefault(end, line)
                current = None
        return urls

    def get_deployment_info(self, ends: tuple[EndType, ...] = (EndType.PC,)) -> dict:
        """按端标签或明确的测试标识读取，不以 URL 顺序或域名猜端。"""
        dialog = self.access_info_dialog
        has_dialog = dialog.count() > 0
        scope = dialog if has_dialog else self.page
        urls = {}
        if has_dialog:
            expect(dialog, "访问信息弹窗未生成所选端地址").to_contain_text(
                re.compile(r"(?:https?://[\s\S]*?){%d}" % len(ends)), timeout=15000
            )
            urls = self._parse_urls(dialog.inner_text(), ends)
        for end in ends:
            suffix = "PcUrl" if end == EndType.PC else "H5Url"
            field = scope.locator(f'[data-test-id="dev{suffix}"], [data-test-id="{end.value}Url"]')
            if not has_dialog or field.count():
                expect(field).to_contain_text(re.compile(r"https?://"), timeout=8000)
                urls[end] = field.inner_text().strip()
        product_pc_url = urls.get(EndType.PC)
        product_h5_url = urls.get(EndType.H5)

        account = ""
        pwd = ""
        for tid in ("devUserAccount", "userAccount"):
            el = scope.locator(f"[data-test-id='{tid}']")
            if el.count() == 1:
                account = el.text_content().strip()
                break
        for tid in ("devUserAccountPwd", "devUserPassword", "userPassword"):
            el = scope.locator(f"[data-test-id='{tid}']")
            if el.count() == 1:
                pwd = el.text_content().strip()
                break

        info = {
            "product_h5_url": product_h5_url,
            "product_pc_url": product_pc_url,
            "user_account": account,
            "user_password": pwd,
        }
        return info

    # ============ 发布配置 ============

    @property
    def default_datasource(self) -> Locator:
        return self.page.locator("#app").get_by_text("defaultDS", exact=True)

    def prepare_datasource(self) -> None:
        expect(self.default_datasource).to_be_visible(timeout=15000)
        clear_btn = self.page.locator('i[class*="el-input__clear"]')
        if clear_btn.count() > 0:
            clear_btn.first.click()

    def configure_datasource(self, db_name: str | None = None) -> None:
        self.default_datasource.click(button="right")
        expect(self.page.get_by_role("menuitem", name="配置数据源")).to_be_visible(timeout=10000)
        self.page.get_by_role("menuitem", name="配置数据源").click()

        save_button = self.page.get_by_role("button", name="保 存", exact=True)
        expect(save_button).to_be_visible(timeout=10000)

        if db_name:
            logger.info(f"选择手动配置开发环境数据库：{db_name}")
            self.page.get_by_label("开发环境数据库").locator("label").filter(has_text="手动配置").locator("span").nth(
                1
            ).click()
            choice = (
                self.page.get_by_label("开发环境数据库连接")
                .locator("..")
                .locator("//div[contains(@class,'el-select__selected-item')]")
                .inner_text()
            )
            if choice == "请选择":
                self.page.get_by_role("group", name="开发环境数据库连接与名称").get_by_role("img").click()
            else:
                self.page.get_by_label("配置数据源").get_by_text(choice).click()
            self.page.get_by_role("option", name=db_name).click()

        save_button.click()
        logger.info("数据源配置完成")

    def configure_deployment_spec(self, deployment_spec) -> "DeploymentPage":
        """选择运行规格"""
        from config.domain import DeploymentSpec

        spec_map = {
            DeploymentSpec.NORMAL: "常规规格",
            DeploymentSpec.LARGE: "^大规格$",
            DeploymentSpec.EXTRA_LARGE: None,
        }
        label_text = spec_map.get(deployment_spec)
        if label_text:
            self.page.locator("label").filter(has_text=re.compile(label_text)).locator("span").nth(1).click()
        return self

    def fill_duplicate_num(self, num: str) -> "DeploymentPage":
        """填写运行副本数"""
        spin = self.page.get_by_role("spinbutton", name="应用运行副本数")
        spin.fill(num)
        spin.press("Enter")
        return self

    def close_result(self) -> None:
        if self.access_info_heading.is_visible():
            self.close_popup()
            expect(self.access_info_heading).not_to_be_visible(timeout=5000)
        self.fold_public_popup()

    def close_popup(self) -> "DeploymentPage":
        """关闭发布结束后信息弹框"""
        self.close_dialog_button.click()
        return self

    def fold_public_popup(self) -> "DeploymentPage":
        """折叠发布后下方弹框（可选操作：新版 IDE 可能没有该按钮，找不到则跳过）"""
        toggle = self.page.locator("//span[contains(@class,'s-designer-foot_toggle')]")
        try:
            toggle.first.click(timeout=3000)
        except PlaywrightError as e:
            logger.debug(f"未找到底部发布面板折叠按钮，跳过: {e}")
        return self


class ArtifactPage(BasePage):
    @classmethod
    @contextmanager
    def new_tab(cls, source: Page, *, mobile: bool) -> Iterator["ArtifactPage"]:
        tab = source.context.new_page()
        try:
            if mobile:
                tab.set_viewport_size({"width": 390, "height": 844})
            yield cls(tab)
        except Exception:
            if not tab.is_closed():
                try:
                    allure.attach(
                        tab.screenshot(timeout=3000),
                        name="制品页面失败现场",
                        attachment_type=allure.attachment_type.PNG,
                    )
                except PlaywrightError as exc:
                    logger.warning(f"制品截图失败：{type(exc).__name__}")
            raise
        finally:
            tab.close()

    def open(self, url: str, timeout: int) -> Response | None:
        return self.page.goto(url, wait_until="domcontentloaded", timeout=timeout)

    def read_business_page(self, text: str, path: str, title: str, timeout: int) -> tuple[bool, str, str]:
        """等待 SPA 路由、标题与可见文案，超时后仍返回实际状态供用例诊断。"""
        marker = self.page.get_by_text(text, exact=True)
        deadline = time.monotonic() + timeout / 1000
        try:
            self.page.wait_for_function(
                "([path, title]) => (!path || location.pathname === path) && (!title || document.title === title)",
                arg=[path, title],
                timeout=timeout,
            )
            marker.wait_for(state="visible", timeout=max(1, (deadline - time.monotonic()) * 1000))
        except PlaywrightTimeoutError:
            pass
        return marker.is_visible(), urlsplit(self.page.url).path, self.page.title()
