"""
pytest 根配置：命令行参数、环境预检、浏览器上下文、结果钩子委托

执行：
    pytest --env=mock                       # 离线 mock 模式（默认）：不连真实环境、不启浏览器
    pytest --env=test                       # 真实环境（需先按 config/example.yaml 填好 config/test.yaml）
    pytest --env=test -n 2 --dist=loadscope # 多进程
    pytest --env=test --headed              # 有头模式调试
    pytest --env=test --owner=demo_owner    # 只跑某负责人
"""
import os
import platform
import re
import tempfile
import time

import pytest
from playwright.sync_api import Browser, BrowserContext

from config.settings import EnvironmentConfig
from mocks.context import MockBrowserContext
from utils.auth_manager import mark_state_loaded
from utils.failure_handler import get_or_create_handler, remove_handler, resolve_worker_id
from utils.framework_precheck import FrameworkPrecheck
from utils.logger_util import WorkerLogger
from utils.paths import auth_state_file
from utils.pytest_hooks import TestCaseOrganizer, TestResultCollector

logger = WorkerLogger.get_logger()

# Windows 下临时目录含中文/特殊字符会导致 Chromium 启动失败，统一切到干净的英文路径
if platform.system() == "Windows":
    _tmp_dir = os.path.join(tempfile.gettempdir(), "uitest_tmp")
    os.makedirs(_tmp_dir, exist_ok=True)
    os.environ["TMP"] = os.environ["TEMP"] = _tmp_dir
    tempfile.tempdir = None


def pytest_addoption(parser):
    group = parser.getgroup("uitest", "CodeWave UI 自动化")
    group.addoption("--env", action="store", default="mock",
                    help="执行环境，对应 config/<env>.yaml，默认 mock（离线 mock 模式）")
    group.addoption("--build_id", action="store", default=0, help="构建 ID（结果上报用）")
    group.addoption("--build_name", action="store", default="", help="构建名称（结果上报用）")
    group.addoption("--is_record", action="store_true", default=False,
                    help="开启 lctp 结果上报（需设置环境变量 RESULT_REPORT_AK / RESULT_REPORT_SK）")
    group.addoption("--stability_check", action="store_true", default=False, help="稳定性检查模式")
    group.addoption("--owner", action="store", default=None, help="只执行指定负责人的用例（匹配 @owner marker）")
    group.addoption("--strict-cleanup", action="store_true", default=False,
                    help="用例结束后等待应用真正删除完成（删除接口需 5~14 分钟），默认只异步发起删除、确认服务端受理")


def pytest_configure(config):
    config._start_time = time.time()
    config._env_config = FrameworkPrecheck(config).run()
    config._result_collector = TestResultCollector(config)


# ---------- fixtures ----------

@pytest.fixture(scope="session")
def env_config(request) -> EnvironmentConfig:
    return request.config._env_config


@pytest.fixture(scope="class")
def get_context(request, env_config: EnvironmentConfig):
    """class 级 BrowserContext：复用 pytest-playwright 的 session 浏览器，按环境加载登录态，并开启 tracing

    mock 模式（env_config.is_mock）下返回内存替身 MockBrowserContext：不启动浏览器、不访问网络。
    """
    if env_config.is_mock:
        logger.info("mock 模式：使用内存替身 BrowserContext（不启动浏览器、不访问真实环境）")
        context = MockBrowserContext()
        yield context
        context.close()
        return

    # 延迟解析，避免 mock 模式下触发 pytest-playwright 启动浏览器
    browser: Browser = request.getfixturevalue("browser")
    browser_context_args: dict = request.getfixturevalue("browser_context_args")
    context_kwargs = {
        **browser_context_args,
        "base_url": env_config.base_url,
        "viewport": {"width": 1550, "height": 900},
    }
    state_file = auth_state_file(env_config.env)
    if state_file.exists():
        context_kwargs["storage_state"] = str(state_file)
        logger.info(f"context 使用已有登录态: {state_file.name}")

    context = browser.new_context(**context_kwargs)
    if state_file.exists():
        mark_state_loaded(context)  # storage_state 已包含 cookie + localStorage，后续无需再注入
    _block_third_party_requests(context, env_config)
    handler = get_or_create_handler(context, request.config)
    handler.start_tracing()
    yield context

    handler.stop_tracing()
    remove_handler(context)
    try:
        context.close()
    except Exception as e:
        logger.warning(f"关闭 context 失败: {e}")


def _block_third_party_requests(context: BrowserContext, env_config: EnvironmentConfig):
    """屏蔽与被测功能无关的第三方请求（如七鱼客服的长轮询 / 统计上报），减少网络抖动与 networkidle 干扰

    在 config/<env>.yaml 中配置：
        blocked_hosts: ["qiyukf.com", "qiyukf.nosdn.127.net"]
    """
    hosts = env_config.get("blocked_hosts", []) or []
    if not hosts:
        return
    pattern = re.compile("|".join(re.escape(str(h)) for h in hosts))
    blocked_count = {"n": 0}

    def _abort(route):
        blocked_count["n"] += 1
        route.abort()

    context.route(pattern, _abort)
    logger.info(f"已屏蔽第三方请求: {hosts}")
    context.on("close", lambda _: logger.debug(f"共拦截第三方请求 {blocked_count['n']} 个"))


# ---------- hooks（委托 utils.pytest_hooks）----------

def pytest_collection_modifyitems(config, items):
    owner = config.getoption("--owner", default=None)
    if owner:
        count = TestCaseOrganizer.filter_by_owner(config, items, owner)
        logger.info(f"--owner={owner} 筛选后剩余 {count} 条用例")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    collector = getattr(item.config, "_result_collector", None)
    if collector is not None:
        try:
            collector.process_report(item, call, report)
        except Exception as e:  # 统计/采集不能影响用例结果
            logger.error(f"处理测试报告时出错: {type(e).__name__}: {e}")


def pytest_sessionfinish(session, exitstatus):
    config = session.config
    collector = getattr(config, "_result_collector", None)
    if collector is None:
        return
    duration = time.time() - getattr(config, "_start_time", time.time())
    try:
        collector.write_summary(duration)
        if resolve_worker_id(config) == "master":
            collector.print_summary()
    except Exception as e:
        logger.warning(f"输出结果汇总失败: {e}")
