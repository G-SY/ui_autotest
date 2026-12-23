"""
Dashboard/应用中心 页面对象
封装应用中心页面及创建/删除应用弹框的所有 UI 元素和基础操作
"""
import re
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, expect

from pageobjects.base_page import BasePage
from utils.common_request_utils import wait_for_api_response
from utils.enum_utils import AppType, ComponentType
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


class DashboardPage(BasePage):
    """应用中心/Dashboard 页面对象（含创建/删除应用弹框）"""

    # ============ Dashboard Locators ============

    @property
    def create_app_button(self):
        """创建应用按钮"""
        return self.page.locator("//a[contains(@class,'u-button__')]").filter(has_text="创建应用")

    @property
    def search_input(self):
        """搜索输入框

        新版应用中心（IDE 4.5）的搜索框是 u-input 组件（div[prefix='search'] > input），
        没有 placeholder 属性，且不再与「创建应用」按钮同属一个 div，旧版按
        has_text="b输入关键字查询 创建应用" 的写法会永远匹配不到。
        这里优先按组件特征定位，旧版页面回退到首个 textbox。
        """
        primary = self.page.locator("div[class^='u-input___'][prefix='search'] input")
        if primary.count() > 0:
            return primary.first
        return self.page.get_by_role("textbox").first

    @property
    def search_submit_input(self):
        """搜索提交输入框（回车触发搜索），与搜索输入框为同一个元素"""
        return self.search_input

    @property
    def pagination_total(self):
        """分页总数文本"""
        return self.page.locator("//span[contains(@class,'u-pagination_total__')]")

    @property
    def view_toggle(self):
        """卡片/列表视图切换（第一个 capsule 元素）"""
        return self.page.locator("[class*='u-capsules_capsule__']").first

    @property
    def empty_tip(self):
        """空结果提示"""
        return self.page.get_by_text("没有任何应用~", exact=True)

    def app_card(self, name: str):
        """应用卡片（按名称）"""
        return self.page.locator(f"div[class*='u-app-card_card__']:has-text('{name}')")

    def app_row(self, name: str):
        """应用列表行（按名称）"""
        return self.page.get_by_role("row", name=name)

    # ============ 创建表单 Locators ============

    @property
    def create_button(self):
        """创建按钮"""
        return self.page.locator('a[class*="u-button__"]:has-text("创 建")')

    @property
    def create_form(self) -> Locator:
        """创建应用表单容器"""
        return self.page.locator("div[class*='u-form___']")

    @property
    def app_name_input(self) -> Locator:
        """应用名称输入框"""
        return self._form_item("应用名称").get_by_role("textbox")

    @property
    def app_identification_input(self) -> Locator:
        """应用标识输入框"""
        return self._form_item("应用标识").get_by_role("textbox")

    @property
    def textarea(self) -> Locator:
        """描述文本域"""
        return self._form_item("应用描述").get_by_role("textbox")

    @property
    def default_version_checkbox(self):

        """平台默认正式版本勾选"""
        return self.page.get_by_text("（平台默认正式版本）").first

    # ============ 删除表单 Locators ============

    @property
    def delete_menu_item(self):
        """删除菜单项（弹出菜单没有 menuitem 角色，按精确文本定位）"""
        return self.page.get_by_text("删除", exact=True)

    @property
    def delete_confirm_input(self):
        """删除确认输入框（提示文案「请输入应用标识：xxx」旁边的输入框）"""
        return self._nearest_input(re.compile(r"^请输入应用标识"))

    @property
    def delete_confirm_button(self):
        """确定按钮"""
        return self.page.get_by_text("确 定")

    # ============ Dashboard 操作 ============

    def click_create_app(self) -> 'DashboardPage':
        """点击创建应用按钮，并按版本兼容处理菜单层级

        新版（IDE 4.x）：创建应用 → 下拉「创建可视化应用」→ 二级弹窗「创建空白应用」
        旧版：创建应用 → 直接出现「创建空白应用」
        """
        self.create_app_button.click()
        visual_entry = self.page.get_by_text("创建可视化应用", exact=True)
        try:
            visual_entry.wait_for(state="visible", timeout=3000)
            visual_entry.click()
            self.logger.debug("新版菜单：已点击「创建可视化应用」")
        except Exception:
            self.logger.debug("未出现「创建可视化应用」入口，按旧版菜单处理")
        return self

    def click_create_blank_app(self) -> 'DashboardPage':
        """点击创建空白应用"""
        expect(self.page.get_by_text("创建空白应用", exact=True)).to_be_visible(timeout=15000)
        self.page.get_by_text("创建空白应用", exact=True).click()
        return self

    def is_card_view(self) -> bool:
        """判断当前是否卡片视图

        卡片视图的 toggle 是 first capsule，标识不是 class 里的 'selected'，
        而是 HTML 属性 selected="selected"（旧版判错，导致默认走 list 分支）。
        """
        self.view_toggle.wait_for(state="visible", timeout=5000)
        return self.view_toggle.get_attribute("selected") == "selected"

    def wait_for_list_ready(self, timeout: int = 15000) -> 'DashboardPage':
        """等待应用列表首屏渲染完成（分页总数或空结果提示出现）

        “我的应用”文本出现时列表组件可能尚未挂载，此时操作搜索框回车会被丢弃，导致读到旧列表。
        """
        expect(self.pagination_total.or_(self.empty_tip).first).to_be_visible(timeout=timeout)
        return self

    def search_app(self, name: str) -> 'DashboardPage':
        """搜索应用（填写关键词 + 回车 + 等待列表接口返回）

        列表是否刷新以 GET /api/v1/lcpapp/listApp?...keyword=<name> 的响应为准：
        应用中心有客服组件等长轮询，networkidle 不可靠，而且可能在列表渲染前就返回，读到旧的总数。
        """

        def _is_search_response(url: str) -> bool:
            # 首屏加载也会请求 listApp（keyword 为空），必须精确匹配本次搜索的关键词
            if "lcpapp/listApp" not in url:
                return False
            return parse_qs(urlsplit(url).query).get("keyword", [""])[0] == name

        self.wait_for_list_ready()
        self.search_input.click()
        self.search_input.fill(name)
        # 刚刷新页面时首次回车偶尔会被组件丢弃（接口未发出），第一次只等 5s，未触发则重试一次
        for attempt, timeout in enumerate((5000, 15000)):
            try:
                wait_for_api_response(
                    self.page,
                    lambda: self.search_submit_input.press("Enter"),
                    _is_search_response,
                    timeout=timeout,
                    expect_ok=True,
                )
                break
            except PlaywrightError as e:
                if attempt == 0:
                    logger.debug(f"回车未触发应用列表接口，重试一次: {e}")
                    continue
                logger.debug(f"重试后仍未捕获到应用列表接口响应，回退为固定等待: {e}")
        self.page.wait_for_timeout(500)  # 等待列表根据响应完成渲染
        return self

    def get_app_count(self) -> int:
        """从分页文本提取应用数量，无结果返回0"""
        if self.empty_tip.is_visible():
            return 0
        pagination_text = self.pagination_total.inner_text()
        numbers = re.findall(r'\d+', pagination_text)
        return int(numbers[0]) if numbers else 0

    def click_delete_app_button(self, is_card: bool, app_name: str) -> 'DashboardPage':
        """点击删除应用按钮（区分卡片/列表视图）

        卡片视图：右上角第 2 个圆形 32×32 图标 = "更多 ⋮"，点开弹菜单后再点"删除"
        旧版的 `card 内 u-button__` nth(1) 写法会命中底部"协作仓库"按钮（DOM 里它也是 u-button__），
        不是想要的更多菜单。修复方式是按 width:32px 圆形按钮特征精确定位（I005）。
        """
        expect(self.page).to_have_title(re.compile(r".*应用中心.*"), timeout=10000)
        if is_card:
            # 右上角圆形小按钮：编辑/截图（nth=0）+ 更多菜单（nth=1）；图标按钮无可访问名称，暂时保留位置索引
            self.app_card(app_name).locator(
                "a[class*='u-button___'][style*='width: 32px']"
            ).nth(1).click()  # lint: allow nth
        else:
            # 列表视图在测试环境未启用，无法验证更稳的定位方式，暂时保留位置索引
            self.app_row(app_name).locator("a").nth(1).click()  # lint: allow nth
        return self

    def click_design_app_button(self, is_card: bool, app_name: str):
        """点击可视化开发按钮，返回 popup page"""
        if is_card:
            with self.page.expect_popup() as popup_info:
                self.app_card(app_name).locator(
                    "//a[contains(@class,'u-button__')]"
                ).nth(0).click()
        else:
            with self.page.expect_popup() as popup_info:
                self.page.locator(f"tr:has(td:has-text('{app_name}'))").locator("a:has-text('可视化开发')").click()
        return popup_info.value

    # ============ 创建表单操作 ============

    def set_app_type(self, app_type: AppType) -> 'DashboardPage':
        """设置应用类型（PC/H5/PC+H5）"""
        if app_type == AppType.H5:
            self.create_form.get_by_text("PC端", exact=True).click()
            self.create_form.get_by_text("H5端", exact=True).click()
        elif app_type == AppType.PC_H5:
            self.create_form.get_by_text("H5端", exact=True).click()
        return self

    def fill_app_name(self, name: str) -> 'DashboardPage':
        """填写应用名称"""
        self.app_name_input.fill(name)
        return self

    def fill_app_identification(self, identification: str) -> 'DashboardPage':
        """填写应用标识"""
        self.app_identification_input.fill(identification)
        return self

    def fill_app_description(self, desc: str) -> 'DashboardPage':
        """填写应用描述"""
        self.textarea.click()
        self.textarea.fill(desc)
        return self

    def toggle_default_version(self) -> 'DashboardPage':
        """勾选平台默认正式版本"""
        self.default_version_checkbox.click()
        return self

    def set_component_type(self, component_type: ComponentType, app_type: AppType) -> 'DashboardPage':
        """选择组件框架"""
        if component_type != ComponentType.VUE3 and app_type != AppType.H5:
            if self.page.get_by_text("选择框架").is_visible(timeout=2000):
                self.logger.debug("框架已展开，无需点击展开")
            else:
                self.page.locator("text='组件库框架 (高级设置)'").click()
            self.page.get_by_text(f'{component_type.value}', exact=True).click()
        return self

    def configure_env_database(self, link: str, name: str, is_dev: bool) -> 'DashboardPage':
        """配置环境数据库"""
        if link and name:
            index = 1 if is_dev else 3
            self.page.locator("label").filter(has_text="手动配置").nth(0 if is_dev else 1).click()
            self.select_dropdown_option(index, link)
            self.select_dropdown_option(index + 1, name)
        return self

    def toggle_production_env(self) -> 'DashboardPage':
        """取消勾选生产环境"""
        self.page.locator("label").filter(has_text="生产环境").locator("span").first.click()
        return self

    def select_dropdown_option(self, index: int, value: str) -> 'DashboardPage':
        """通用下拉选择"""
        self.page.locator(f'//span[text()="请选择"]/../..//input').nth(index).click()
        self.page.get_by_text(value).first.click()
        return self

    def click_create_button(self) -> 'DashboardPage':
        """等待创建按钮可用并点击"""
        expect(self.create_button).to_be_enabled(timeout=60000)
        self.create_button.click()
        return self

    # ============ 删除表单操作 ============

    def click_delete_menu_item(self) -> 'DashboardPage':
        """点击删除菜单"""
        self.delete_menu_item.click()
        return self

    def fill_delete_confirmation(self, app_mark: str) -> 'DashboardPage':
        """填写删除确认标识"""
        self.delete_confirm_input.click()
        self.delete_confirm_input.fill(app_mark)
        return self

    def click_delete_confirm(self) -> 'DashboardPage':
        """点击确定删除"""
        self.delete_confirm_button.click()
        return self

    # ============ 内部方法 ============

    def _form_item(self, label_text: str) -> Locator:
        """表单项容器：标签文本所在、且包含输入框的最近祖先

        应用中心的 u-input 没有 placeholder / aria-label / label[for]，无法按角色或标签定位，
        只能借助标签文本找到它所在的表单容器，再在容器内找输入框。
        """
        return self._nearest_input(self.page.get_by_text(label_text, exact=True))

    def _nearest_input(self, locator: Locator) -> Locator:
        """locator 所在的、包含输入框的最近祖先元素"""
        return locator.locator("xpath=ancestor::*[.//input or .//textarea][1]")
