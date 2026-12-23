"""页面重试工具（用于 popup 等无法用装饰器的场景）

    retry_until_success(popup, lambda p: IDECommonService(p).wait_for_ready(), error_msg="进入 IDE 可视化页面")

与用例级重试（pytest-rerunfailures）的分工：
- 用例级：整条用例重跑，代价是 setup/call/teardown 全部重来，只用于环境级偶发
- 步骤级（本模块）：只重试单个动作，失败后刷新页面再试，避免一次加载超时重跑 10 分钟主流程
"""
from typing import Callable, Optional, Tuple, Type

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

# 只重试「环境没准备好」类异常；AssertionError / RuntimeError 属于业务结果，重试只会掩盖缺陷
DEFAULT_RETRIABLE_EXCEPTIONS: Tuple[Type[Exception], ...] = (
    PlaywrightTimeoutError,
    PlaywrightError,
    TimeoutError,
)


def retry_until_success(
        page: Page,
        func: Callable[[Page], bool],
        *,
        max_retries: int = 3,
        delay: float = 1.0,
        error_msg: str = "操作未成功",
        retriable_exceptions: Tuple[Type[Exception], ...] = DEFAULT_RETRIABLE_EXCEPTIONS,
        on_retry: Optional[Callable[[Page, int], None]] = None,
) -> None:
    """重试一个返回 bool 的函数，直到返回 True 或达到最大重试次数

    - func 返回 False 或抛出 retriable_exceptions 视为本次失败；其他异常立即抛出
    - 每次失败后调用 on_retry(page, 下一次尝试序号)；不传时默认刷新页面
      （IDE 这类页面加载超时后停在半成品状态，不刷新直接重试几乎必然再次失败）
    - 全部失败抛 RuntimeError，并保留最后一次异常作为 cause
    """
    last_exception: Optional[BaseException] = None

    for attempt in range(max_retries + 1):
        try:
            if func(page) is True:
                logger.info(f"{error_msg} 成功（第 {attempt + 1} 次尝试）")
                return
            last_exception = None
            logger.warning(f"第 {attempt + 1} 次尝试未成功: {error_msg}")
        except retriable_exceptions as e:
            last_exception = e
            logger.warning(f"第 {attempt + 1} 次尝试出现可重试异常: {type(e).__name__}: {str(e)[:200]}")
        except Exception as e:
            logger.error(f"{error_msg} 出现不可重试异常: {type(e).__name__}: {e}")
            raise

        if attempt < max_retries:
            if on_retry is None:
                logger.info(f"刷新页面，{delay} 秒后重试...")
                page.reload(timeout=120000)
            else:
                on_retry(page, attempt + 1)
            if delay > 0:
                page.wait_for_timeout(delay * 1000)

    logger.error(f"{error_msg}：所有 {max_retries + 1} 次尝试均失败")
    raise RuntimeError(f"{error_msg} 经过 {max_retries + 1} 次重试后仍未成功") from last_exception
