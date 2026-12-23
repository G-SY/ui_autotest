"""
IDE 通用服务：导航编排、就绪检查、问题数校验
UI 元素操作在 pageobjects/ide/ide_page.py
"""
from typing import Optional

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from pageobjects.base_page import BasePage
from pageobjects.ide.ide_page import IDEPage
from utils.logger_util import WorkerLogger
from utils.version_utils import normalize_version

logger = WorkerLogger.get_logger()


class IDECommonService:
    def __init__(self, page: Page):
        self.page = page
        self.ide_page = IDEPage(page)

    def wait_for_ready(self) -> bool:
        """等待 IDE 加载完成（返回 bool 以兼容 retry_until_success）"""
        try:
            self.ide_page.wait_for_ide_ready()
            return True
        except (PlaywrightTimeoutError, TimeoutError, AssertionError) as e:
            # 加载超时 → 返回 False 交给重试器刷新重试；页面被关闭等非超时异常直接抛出
            logger.warning(f"IDE 加载未就绪: {str(e)[:200]}")
            return False

    def goto_design_url(self, base_url: str, app_id: str, expected_version: Optional[str] = None):
        """跳转到应用可视化编辑页面并等待就绪；传入 expected_version 时与实际 IDE 版本比对（不一致只告警）"""
        BasePage(self.page).goto(
            f"{base_url}/designer/app?appId={app_id}",
            timeout=30000,
            wait_for_function=lambda p: IDECommonService(p).wait_for_ready(),
            max_retries=2,
            reload_on_retry=True,
        )
        BasePage(self.page).wait_for_loading_to_disappear()
        self.ide_page.close_ide_toast()
        logger.info(f"已进入 IDE：appId={app_id}")
        if expected_version:
            self.check_ide_version(expected_version)

    def get_ide_version(self) -> str:
        """获取当前应用实际运行的 IDE 版本，如 V4.1.0（会打开「关于 IDE」弹窗，调用方负责关闭）"""
        version, _ = self.ide_page.get_ide_version()
        return version

    def check_ide_version(self, expected_version: str) -> bool:
        """环境配置 ide_version 与实际 IDE 版本比对（只比 major.minor），不一致只告警、不影响用例

        配置版本会影响创建应用时的分支（例如 <= 3.14 需要手动配置数据库），版本漂移时提醒维护配置。
        """
        actual = ""
        try:
            actual = self.get_ide_version()
        except Exception as e:
            logger.debug(f"读取 IDE 实际版本失败，跳过版本比对: {e}")
        finally:
            self._close_about_dialog()

        expected_mm = ".".join(normalize_version(expected_version).split(".")[:2])
        actual_mm = ".".join(normalize_version(actual).split(".")[:2]) if actual else ""
        if actual_mm == expected_mm:
            logger.info(f"IDE 版本自检通过：配置 {expected_version}，实际 {actual}")
            return True
        logger.warning(f"环境配置 ide_version={expected_version} 与实际 IDE 版本 {actual or '未知'} 不一致，请更新 config/<env>.yaml")
        return False

    def _close_about_dialog(self):
        """关闭「关于 IDE」弹窗，避免遮挡后续操作"""
        about = self.page.locator("xpath=//p[contains(text(), 'IDE 版本')]")
        try:
            if not about.is_visible():
                return
            self.page.keyboard.press("Escape")
            if about.is_visible():
                about.wait_for(state="hidden", timeout=3000)
            logger.debug("已关闭「关于 IDE」弹窗")
        except Exception as e:
            logger.debug(f"关闭「关于 IDE」弹窗：{e}")

    def validate_results(self, initial_issue_count: int, operate: str, expect_issue_count: int = 0):
        """校验 IDE 左下角的问题数没有新增"""
        new_issue_count = int(self.ide_page.get_issue_count()) - int(initial_issue_count)
        logger.info(f"操作：{operate}，新发现 {new_issue_count} 个问题")
        assert new_issue_count == expect_issue_count, f"{operate}，新发现 {new_issue_count} 个问题（期望 {expect_issue_count}）"
