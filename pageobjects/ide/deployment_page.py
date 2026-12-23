"""
IDE 部署对话框页面对象
封装发布/预览对话框的所有 UI 元素和基础操作
"""
import re

from playwright.sync_api import Page, Locator, expect
from playwright.sync_api import Error as PlaywrightError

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

    def wait_for_deployment(self, button_text: str, timeout: int = 300000) -> 'DeploymentPage':
        """等待部署按钮可用 → 点击 → 等待访问信息出现"""
        button = self.page.get_by_role("button", name=button_text)
        expect(button).to_have_attribute("aria-disabled", "false", timeout=60000)
        button.click()
        expect(self.access_info_heading).to_be_visible(timeout=timeout)
        return self

    def handle_exception_dialog(self) -> 'DeploymentPage':
        """等待异常确认弹窗出现并可用（不点击，留给 wait_for_deployment 点击）"""
        expect(self.exception_dialog_title).to_have_text("发布", timeout=2000)
        expect(self.confirm_button).to_have_attribute("aria-disabled", "false", timeout=60000)
        return self

    def get_deployment_info(self) -> dict:
        """获取部署后的制品信息（URL、账号、密码）"""
        # 显式等待访问信息里的 URL 渲染完成，替代固定 sleep。
        # 新版 IDE（4.5）的 URL 元素不一定带 data-test-id$='Url'，改为按 body 文本出现 http(s) 行判定
        try:
            self.page.wait_for_function(
                "() => document.body.innerText.split(String.fromCharCode(10))"
                ".some(line => /^\\s*https?:\\/\\//.test(line))",
                timeout=8000,
            )
        except Exception as e:
            logger.debug(f"等待制品 URL 渲染超时，继续尝试读取: {e}")

        product_h5_url = None
        product_pc_url = None

        # 方法1: data-test-id
        for tid in ("devPcUrl", "devH5Url", "pcUrl", "h5Url"):
            el = self.page.locator(f"[data-test-id='{tid}']")
            if el.count() == 1:
                text = el.text_content().strip()
                if text.startswith("http"):
                    if "h5" in tid.lower():
                        product_h5_url = text
                    else:
                        product_pc_url = text

        # 方法2: 从「访问信息」弹窗文本中提取 URL（不扫整个 body，避免把弹窗外的链接当成制品地址）
        if product_pc_url is None and product_h5_url is None:
            dialog = self.access_info_dialog
            scope = dialog if dialog.count() == 1 else self.page.locator("body")
            body_text = scope.inner_text()
            for line in body_text.split("\n"):
                stripped = line.strip()
                if stripped.startswith("https://") or stripped.startswith("http://"):
                    if "h5." in stripped.lower() or stripped.lower().endswith("/h5"):
                        product_h5_url = stripped
                    else:
                        product_pc_url = stripped

        account = ""
        pwd = ""
        for tid in ("devUserAccount", "userAccount"):
            el = self.page.locator(f"[data-test-id='{tid}']")
            if el.count() == 1:
                account = el.text_content().strip()
                break
        for tid in ("devUserAccountPwd", "devUserPassword", "userPassword"):
            el = self.page.locator(f"[data-test-id='{tid}']")
            if el.count() == 1:
                pwd = el.text_content().strip()
                break

        info = {
            "product_h5_url": product_h5_url,
            "product_pc_url": product_pc_url,
            "user_account": account,
            "user_password": pwd,
        }
        logger.info(f"部署信息: {info}")
        return info

    # ============ 发布配置 ============

    def configure_deployment_spec(self, deployment_spec) -> 'DeploymentPage':
        """选择运行规格"""
        from utils.enum_utils import DeploymentSpec
        spec_map = {
            DeploymentSpec.NORMAL: "常规规格",
            DeploymentSpec.LARGE: "^大规格$",
            DeploymentSpec.EXTRA_LARGE: None,
        }
        label_text = spec_map.get(deployment_spec)
        if label_text:
            self.page.locator("label").filter(has_text=re.compile(label_text)).locator("span").nth(1).click()
        return self

    def fill_duplicate_num(self, num: str) -> 'DeploymentPage':
        """填写运行副本数"""
        spin = self.page.get_by_role("spinbutton", name="应用运行副本数")
        spin.fill(num)
        spin.press("Enter")
        return self

    def close_popup(self) -> 'DeploymentPage':
        """关闭发布结束后信息弹框"""
        self.close_dialog_button.click()
        return self

    def fold_public_popup(self) -> 'DeploymentPage':
        """折叠发布后下方弹框（可选操作：新版 IDE 可能没有该按钮，找不到则跳过）"""
        toggle = self.page.locator("//span[contains(@class,'s-designer-foot_toggle')]")
        try:
            toggle.first.click(timeout=3000)
        except PlaywrightError as e:
            logger.debug(f"未找到底部发布面板折叠按钮，跳过: {e}")
        return self
