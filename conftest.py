"""
pytest 根配置：命令行参数、环境预检、浏览器上下文、结果钩子委托

执行：
    pytest --env=mock                       # 离线 mock 模式（默认）：不连真实环境、不启浏览器
    pytest --env=test                       # 真实环境（需先按 config/example.yaml 填好 config/test.yaml）
    pytest --env=test -n 2 --dist=loadscope # 多进程
    pytest --env=test --headed              # 有头模式调试
    pytest --env=test --owner=demo_owner    # 只跑某负责人
"""

import time
from collections.abc import Iterator

import pytest
from playwright.sync_api import BrowserContext

from config.settings import EnvironmentConfig
from mocks.context import MockBrowserContext
from utils.browser_manager import browser_context
from utils.failure_handler import resolve_worker_id
from utils.framework_precheck import FrameworkPrecheck
from utils.logger_util import WorkerLogger, configure_log_dir
from utils.paths import REPORT_DIR, create_run_dir, relpath
from utils.pytest_hooks import TestCaseOrganizer, TestResultCollector

logger = WorkerLogger.get_logger()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("uitest", "CodeWave UI 自动化")
    group.addoption(
        "--env", action="store", default="mock", help="执行环境，对应 config/<env>.yaml，默认 mock（离线 mock 模式）"
    )
    group.addoption("--build_id", action="store", default=0, help="构建 ID（结果上报用）")
    group.addoption("--build_name", action="store", default="", help="构建名称（结果上报用）")
    group.addoption(
        "--is_record",
        action="store_true",
        default=False,
        help="开启 lctp 结果上报（需设置环境变量 RESULT_REPORT_AK / RESULT_REPORT_SK）",
    )
    group.addoption("--owner", action="store", default=None, help="只执行指定负责人的用例（匹配 @owner marker）")
    group.addoption("--app-type", choices=("pc", "h5", "both"), default="pc", help="发布主流程创建的应用类型")
    group.addoption("--add-end", choices=("pc", "h5"), help="创建应用后在 IDE 增加的端")
    group.addoption("--deploy-ends", choices=("pc", "h5", "both"), help="发布端，默认全部当前端")
    group.addoption(
        "--deploy-target",
        choices=("dev", "prod", "both"),
        default="both",
        help="发布主流程的目标：dev、prod 或 both（默认先 DEV 后 PROD）",
    )
    group.addoption(
        "--strict-cleanup",
        action="store_true",
        default=False,
        help="用例结束后等待应用真正删除完成（删除接口需 5~14 分钟），默认只异步发起删除、确认服务端受理",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    FrameworkPrecheck.prepare_platform()
    config._start_time = time.monotonic()
    worker = getattr(config, "workerinput", None)
    config._run_dir = REPORT_DIR / worker["uitest_run"] if worker is not None else create_run_dir()
    configure_log_dir(config._run_dir / "logs")
    if not config.option.allure_report_dir:
        config.option.allure_report_dir = str(config._run_dir / "allure-results")
    if worker is not None:
        config.option.clean_alluredir = False
    logger.info(f"本次运行产物：{relpath(config._run_dir)}")
    config._env_config = FrameworkPrecheck(config).run()
    config._result_collector = TestResultCollector(config)


# ---------- fixtures ----------


@pytest.fixture(scope="session")
def env_config(request) -> EnvironmentConfig:
    return request.config._env_config


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node) -> None:
    node.workerinput["uitest_run"] = node.config._run_dir.name


@pytest.fixture(scope="class")
def get_context(
    request: pytest.FixtureRequest, env_config: EnvironmentConfig
) -> Iterator[BrowserContext | MockBrowserContext]:
    with browser_context(request, env_config) as context:
        yield context


# ---------- hooks（委托 utils.pytest_hooks）----------


def pytest_collection_modifyitems(config, items) -> None:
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


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    # 包住插件执行的全部尝试；不能用配置的重试次数推断最终结果。
    yield
    try:
        item.config._result_collector.finish_case(item)
    except Exception as exc:
        logger.error(f"汇总用例 {item.nodeid} 失败: {exc}")


def pytest_sessionfinish(session, exitstatus) -> None:
    config = session.config
    collector = getattr(config, "_result_collector", None)
    if collector is None:
        return
    duration = time.monotonic() - config._start_time
    try:
        if resolve_worker_id(config) == "master":
            collector.merge_workers()
            collector.print_summary()
        collector.write_summary(duration)
    except Exception as e:
        logger.warning(f"输出结果汇总失败: {e}")
