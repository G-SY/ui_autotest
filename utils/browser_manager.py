"""按测试类管理浏览器上下文和失败采集器。"""

import re
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager

import pytest
from playwright.sync_api import BrowserContext

from config.settings import EnvironmentConfig
from mocks.context import MockBrowserContext
from utils.auth_manager import mark_state_loaded
from utils.failure_handler import get_or_create_handler, remove_handler
from utils.logger_util import WorkerLogger
from utils.paths import auth_state_file

logger = WorkerLogger.get_logger()


@contextmanager
def browser_context(
    request: pytest.FixtureRequest, env: EnvironmentConfig
) -> Iterator[BrowserContext | MockBrowserContext]:
    with ExitStack() as stack:
        if env.is_mock:
            context = MockBrowserContext()
            stack.callback(context.close)
            yield context
            return

        browser = request.getfixturevalue("browser")
        options = dict(
            request.getfixturevalue("browser_context_args"),
            base_url=env.base_url,
            viewport={"width": 1550, "height": 900},
        )
        state = auth_state_file(env)
        loaded = state.is_file()
        if loaded:
            options["storage_state"] = str(state)
        context = browser.new_context(**options)
        stack.callback(context.close)
        if loaded:
            mark_state_loaded(context)
        hosts = env.get("blocked_hosts", []) or []
        if hosts:
            pattern = re.compile("|".join(re.escape(str(host)) for host in hosts))
            context.route(pattern, lambda route: route.abort())
            logger.info(f"已屏蔽第三方请求: {hosts}")
        handler = get_or_create_handler(context, request.config)
        stack.callback(remove_handler, context)
        stack.callback(handler.stop_tracing)
        handler.start_tracing()
        yield context
