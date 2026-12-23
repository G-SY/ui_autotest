"""
mock 模式的浏览器替身：MockBrowserContext / MockPage / MockRequest

只实现框架与用例真正用到的最小接口（new_page / goto / url / close /
request.get / storage_state / cookies / on），不启动浏览器、不访问网络。
"""
from utils.logger_util import WorkerLogger

from mocks.platform import get_platform

logger = WorkerLogger.get_logger()


class MockResponse:
    def __init__(self, url: str, status: int = 200):
        self.url = url
        self.status = status

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 400


class MockRequest:
    """替代 page.request：制品可达性探测直接查 mock 平台记录"""

    def __init__(self):
        self.platform = get_platform()

    def get(self, url: str, **kwargs) -> MockResponse:
        reachable, _ = self.platform.probe_artifact(url)
        return MockResponse(url, 200 if reachable else 404)


class MockPage:
    def __init__(self, url: str = ""):
        self.platform = get_platform()
        self._url = url
        self._closed = False
        self.request = MockRequest()

    @property
    def url(self) -> str:
        return self._url

    def goto(self, url: str, **kwargs) -> "MockPage":
        self._url = url
        logger.debug(f"[MOCK] 打开页面：{url}")
        return self

    def close(self) -> None:
        self._closed = True

    def is_closed(self) -> bool:
        return self._closed

    def on(self, event: str, callback) -> None:
        """mock 页面不产生浏览器事件"""

    def evaluate(self, script: str, arg=None):
        return 0

    def title(self) -> str:
        return "mock"

    def inner_text(self, selector: str, **kwargs) -> str:
        return ""

    def wait_for_selector(self, selector: str, **kwargs):
        return self

    def screenshot(self, **kwargs) -> None:
        logger.debug("[MOCK] 跳过截图")


class MockBrowserContext:
    """替代 BrowserContext：页面由内存对象提供"""

    def __init__(self):
        self.platform = get_platform()
        self._pages: list = []
        self._closed = False

    @property
    def pages(self) -> list:
        return list(self._pages)

    def new_page(self) -> MockPage:
        page = MockPage()
        self._pages.append(page)
        return page

    def cookies(self) -> list:
        return []

    def storage_state(self, path=None) -> dict:
        """mock 登录态：不写真实 cookie / token（避免凭证落盘）"""
        return {"cookies": [], "origins": []}

    def add_cookies(self, cookies) -> None:
        """mock 模式不保留 cookie"""

    def route(self, *args, **kwargs) -> None:
        """mock 模式无网络请求可拦截"""

    def on(self, event: str, callback) -> None:
        """mock context 不产生浏览器事件"""

    def close(self) -> None:
        self._closed = True
        for page in self._pages:
            page.close()

    def is_closed(self) -> bool:
        return self._closed
