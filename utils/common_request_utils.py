"""Playwright 网络层工具"""
from typing import Any, Callable, Union

from playwright.sync_api import Page, Response

from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


def wait_for_api_response(
        page: Page,
        trigger_action: Callable[[], Any],
        url_matcher: Union[str, Callable[[str], bool]],
        timeout: float = 30000,
    expect_ok: bool = False,
) -> Response:
    """执行触发动作并等待匹配的接口响应，避免用固定 sleep 等待后台任务

    expect_ok=True 时接口返回非 2xx 直接抛错（否则调用方可能拿着旧数据继续走）
    """
    if isinstance(url_matcher, str):
        predicate = lambda r: url_matcher in r.url  # noqa: E731
    else:
        predicate = lambda r: url_matcher(r.url)  # noqa: E731

    with page.expect_response(predicate, timeout=timeout) as resp_info:
        trigger_action()

    response = resp_info.value
    if expect_ok and not response.ok:
        raise RuntimeError(f"接口返回异常 HTTP {response.status}: {response.url}")
    return response
