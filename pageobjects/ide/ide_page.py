"""
IDE通用页面对象
负责IDE的通用操作，如切换tab、展开数据源、偏好设置等
"""

import re

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page, expect

from config.domain import ComponentType, EndType, SwitchType
from pageobjects.base_page import BasePage


class IDEPage(BasePage):
    """IDE通用页面对象"""

    # 偏好设置状态映射
    _ACTION_MAP = {
        SwitchType.ON: ("false", "开启"),
        SwitchType.OFF: ("true", "关闭"),
    }

    def __init__(self, page: Page):
        super().__init__(page)

    # ============ 元素定位器 ============

    def tab_button(self, tab_name: str) -> Locator:
        """Tab按钮"""
        return self.page.get_by_role("navigation").get_by_text(tab_name)

    def active_tab(self) -> Locator:
        """当前激活的tab"""
        return self.page.locator(
            "//span[contains(@class,'theme-left-categories tabItem') and contains(@class, 'active')]"
        )

    @property
    def preview_button(self) -> Locator:
        """预览按钮"""
        return self.page.locator('button:has-text("预览")')

    @property
    def problems_badge(self) -> Locator:
        """问题徽章"""
        return self.page.locator('//*[contains(@class, "s-designer-foot_problemsBadge")]')

    # ============ 基础操作方法 ============

    def switch_to_tab(self, tab_name: str) -> "IDEPage":
        """切换到指定tab"""
        # 检查是否已经在目标tab
        if self.is_tab_active(tab_name):
            self.logger.debug(f"当前已在 {tab_name} tab，无需切换")
            return self

        self.logger.debug(f"切换到 {tab_name} tab")
        self.tab_button(tab_name).click()
        # 等待tab激活完成
        self.active_tab().filter(has_text=tab_name).wait_for(state="visible", timeout=5000)
        return self

    def is_tab_active(self, tab_name: str) -> bool:
        """检查tab是否激活"""
        try:
            return self.active_tab().filter(has_text=tab_name).count() == 1
        except PlaywrightError:
            return False

    def wait_for_ide_ready(self, timeout: int = 180000) -> "IDEPage":
        """等待IDE加载完成"""
        self.logger.info("等待IDE加载完成")
        try:
            expect(self.preview_button).to_have_attribute("aria-disabled", "false", timeout=timeout)
            self.logger.info("IDE加载完成")
        except Exception as e:
            self.logger.error(f"IDE加载超时: {e}")
            raise
        return self

    def frontend_ends(self) -> tuple[EndType, ...]:
        self.switch_to_tab("页面")
        nodes = self.page.locator('[data-test-id="frontendType-pc"], [data-test-id="frontendType-h5"]')
        expect(nodes.first, "页面树中未找到 PC 或 H5 端").to_be_visible(timeout=15000)
        return tuple(
            EndType(value)
            for value in nodes.evaluate_all("nodes => nodes.map(n => n.getAttribute('data-test-id').split('-')[1])")
        )

    def wait_for_preview(self) -> None:
        self.preview_button.wait_for(state="visible", timeout=15000)

    def has_tab(self, name: str) -> bool:
        return self.tab_button(name).count() > 0

    def add_frontend(self, end: EndType) -> None:
        label = f"{end.value.upper()}端"
        self.page.locator('.tree-head:has-text("结构树") [primary=true]:visible').click()
        self.page.get_by_text("添加端", exact=True).hover()
        self.page.get_by_text(label, exact=True).click()
        dialog = self.page.get_by_role("dialog").filter(has_text=f"添加{label}")
        dialog.get_by_role("button", name="确 定", exact=True).click()
        expect(self.page.locator(f'[data-test-id="frontend-{end.value}"]')).to_be_visible(timeout=15000)

    def get_issue_count(self) -> int:
        """获取问题数量：没有徽章视为 0；徽章存在但读不出数字时直接抛出，避免把页面/定位异常当成「无问题」"""
        expect(self.preview_button, "读取问题数前 IDE 必须已就绪").to_be_visible(timeout=15000)
        badge = self.problems_badge
        if badge.count() == 0:
            return 0
        raw = (badge.text_content() or "").strip()
        numbers = re.findall(r"\d+", raw)
        if not numbers:
            raise RuntimeError(f"无法从问题徽章文本解析问题数: {raw!r}")
        self.logger.debug(f"当前问题数量: {raw}")
        return int(numbers[0])

    def close_ide_toast(self) -> "IDEPage":
        """关闭IDE左下角的提示弹框"""
        toast_locator = self.page.locator("//div[contains(@class,'s-tool-tips_root_')]")
        if toast_locator.count() != 1:
            return self
        try:
            self.logger.debug("关闭IDE提示弹框")
            self.page.locator("div").filter(
                has_text="欢迎来到 CodeWave 智能开发平台我是低代码客服，应用搭建问题，欢迎点击咨询！"
            ).locator("svg").click()
        except PlaywrightError as e:
            # 客服欢迎语只是提示，文案或结构变化不应影响用例
            self.logger.warning(f"关闭 IDE 提示弹框失败，忽略: {str(e)[:120]}")
        return self

    # ============ 偏好设置 ============

    def toggle_preference(self, button_name: str, switch_type: SwitchType) -> "IDEPage":
        """偏好设置：切换指定开关并保存"""
        self.logger.debug(f"开始设置{button_name}")

        # 打开偏好设置弹框（如果未打开）
        if self.page.get_by_role("heading", name="偏好设置").count() != 1:
            self.logger.debug("偏好设置弹框不存在，需要打开")
            self.page.get_by_role("button", name="更多", exact=True).click()
            self.page.get_by_role("menuitem", name="系统偏好设置", exact=True).click()

        expect(
            self.page.locator("//div[contains(@class, 's-preference-modal_row_')]").filter(has_text=f"{button_name}")
        ).to_be_visible(timeout=1000)

        ele = self.page.locator("[class*='s-preference-modal_row_']").filter(has_text=f"{button_name}")
        target_state, action_name = self._ACTION_MAP[switch_type]
        current_state = ele.locator("input").get_attribute("aria-checked")
        self.logger.debug(f"当前用户需要{action_name}{button_name}功能")

        if current_state == target_state:
            self.logger.debug(f"{button_name}功能需要{action_name}")
            ele.locator("[class*='el-switch__action']").click()
        else:
            self.logger.debug(f"{button_name}功能无需操作")

        expect(self.page.get_by_role("button", name="保 存")).to_be_visible(timeout=1000)
        self.page.get_by_role("button", name="保 存").click()

        ele = (
            self.page.locator("[class*='el-message--success']")
            .locator("[class*='el-message__content']")
            .filter(has_text="偏好设置保存成功！")
        )
        expect(ele).to_be_visible(timeout=2000)
        self.logger.info(f"{button_name}功能设置成功")
        return self

    # ============ 版本信息 ============

    def close_about_dialog(self) -> None:
        """关闭「关于 IDE」弹窗，避免遮挡后续操作"""
        about = self.page.locator("xpath=//p[contains(text(), 'IDE 版本')]")
        try:
            if not about.is_visible():
                return
            self.page.keyboard.press("Escape")
            if about.is_visible():
                about.wait_for(state="hidden", timeout=3000)
            self.logger.debug("已关闭「关于 IDE」弹窗")
        except Exception as e:
            self.logger.debug(f"关闭「关于 IDE」弹窗：{e}")

    def get_ide_version(self, get_component_type: bool = False) -> tuple[str, ComponentType | None]:
        """获取IDE版本号，可选获取组件框架类型

        Returns:
            tuple: (version_str, component_type) 如 ("V3.14.0", ComponentType.VUE3)
                   component_type 仅在 get_component_type=True 时有值，否则为 None
        """
        component_type = None
        self.page.locator("#leftHelp").click()
        self.page.get_by_text("关于 IDE", exact=True).click()

        raw_text = self.page.locator("xpath=//p[contains(text(), 'IDE 版本')]").inner_text()
        version_str = raw_text.split("：")[-1].strip()
        # 版本号只有两段（如 3.14）则补 .0
        if len(version_str.split(".")) == 2:
            version_str = version_str + ".0"

        execute_version = "V" + version_str
        self.logger.info(f"获取到应用ide版本为【{execute_version}】")

        if get_component_type:
            self.logger.debug("开始获取ide的组件框架类型")
            component_type_string = self.page.locator("xpath=//p[contains(text(), '前端框架-PC')]").inner_text()
            component_type_num = component_type_string.split("@")[1].split(".")[0]
            if component_type_num == "2":
                component_type = ComponentType.VUE2
            elif component_type_num == "3":
                component_type = ComponentType.VUE3

        self.page.get_by_role("button", name="el.dialog.close").click()
        return execute_version, component_type
