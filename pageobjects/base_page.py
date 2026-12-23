"""
基础Page Object类
所有Page Object都应该继承这个类

只保留通用的导航 / 等待能力；断言不放在这一层（断言只在 testcases 层）。
"""
import time
from typing import Callable, Optional

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from utils.logger_util import WorkerLogger
from utils.retry_utils import retry_until_success

logger = WorkerLogger.get_logger()


class BasePage:
    """基础页面对象"""

    def __init__(self, page: Page):
        self.page = page
        self.logger = logger

    def goto(
        self,
        url: str,
        timeout: int = 30000,
        *,
        wait_for_selector: Optional[str] = None,
        wait_for_function: Optional[Callable[[Page], bool]] = None,
        max_retries: int = 0,
        reload_on_retry: bool = False,
    ) -> "BasePage":
        """导航到指定 URL，并显式等待业务内容加载完成。

        加载超时按 max_retries 重试：默认重新导航，reload_on_retry=True 时只刷新页面。
        重试循环复用 utils.retry_utils.retry_until_success（与步骤级重试共用异常判定），
        全部失败抛 RuntimeError，cause 为最后一次超时 / 加载异常。
        """
        if max_retries == 0 and not wait_for_selector and not wait_for_function:
            self.logger.debug(f"导航到: {url}")
            self.page.goto(url, timeout=timeout)
            return self

        state = {"attempt": 0}

        def _load(p: Page) -> bool:
            attempt = state["attempt"]
            if attempt == 0:
                if p.url == url:
                    self.logger.info("当前页面已在目标 URL，刷新页面")
                    p.reload(timeout=timeout)
                else:
                    self.logger.info(f"导航到: {url}")
                    p.goto(url, timeout=timeout)
            elif reload_on_retry:
                self.logger.info(f"第 {attempt} 次重试：刷新页面")
                p.reload(timeout=timeout)
            else:
                self.logger.info(f"第 {attempt} 次重试：重新导航到 {url}")
                p.goto(url, timeout=timeout)

            if wait_for_selector:
                self.logger.debug(f"等待元素出现: {wait_for_selector}")
                p.wait_for_selector(wait_for_selector, timeout=timeout, state="visible")
            elif wait_for_function:
                self.logger.debug("执行自定义加载检查函数")
                self._wait_until(p, wait_for_function, timeout)

            self.logger.info(f"页面加载成功（第 {attempt + 1} 次）")
            return True

        def _next_attempt(_p: Page, attempt: int) -> None:
            state["attempt"] = attempt

        retry_until_success(
            self.page,
            _load,
            max_retries=max_retries,
            delay=0,
            error_msg=f"页面加载 {url}",
            on_retry=_next_attempt,
        )
        return self

    def _wait_until(self, page: Page, condition: Callable[[Page], bool], timeout: int) -> None:
        """按 500ms 轮询自定义加载检查函数；超时抛 TimeoutError，交给上层重试"""
        start = time.time()
        while time.time() - start < timeout / 1000:
            if condition(page):
                return
            page.wait_for_timeout(500)
        raise TimeoutError("自定义加载检查函数超时")

    def wait_for_loading_to_disappear(self, selector: str = "[class*='loading'], .loading", timeout: int = 10000):
        """等待常见 loading 消失；超时只告警（loading 可能是常驻的骨架屏）"""
        try:
            self.page.locator(selector).last.wait_for(state="hidden", timeout=timeout)
        except PlaywrightTimeoutError:
            self.logger.warning(f"loading 元素 {timeout}ms 内未消失，继续执行")
        return self

    def close_dialog_if_present(self, close_selector: str, timeout: int = 1000) -> bool:
        """若弹窗关闭按钮存在则尝试关闭（只把「没出现」当成 False，其他异常抛出）"""
        try:
            locator = self.page.locator(close_selector)
            locator.wait_for(state="visible", timeout=timeout)
            locator.click()
            return True
        except PlaywrightTimeoutError:
            return False
