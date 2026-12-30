"""用例层 fixture：登录态复用、已登录页面、应用（自动创建 / 自动删除）、服务工厂

mock 模式（--env=mock）下：登录、应用、IDE、权限、发布全部走 mocks/ 下的内存实现；
真实环境下走 testservices 的真实实现。用例只依赖接口，不感知差异。
"""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page

from config.settings import EnvironmentConfig
from mocks.platform import get_platform
from mocks.services import (
    MockAppApi,
    MockAppService,
    MockAuthService,
    MockEntityService,
    MockIDECommonService,
)
from pageobjects.platform.dashboard_page import DashboardPage
from testservices.ide.auth_service import AuthService
from testservices.ide.entity_service import EntityService
from testservices.ide.ide_common_service import IDECommonService
from testservices.platform.app_api import AppApi
from testservices.platform.app_service import AppConfig, AppLifecycle, AppService
from testservices.platform.login_service import LoginPageService
from utils.auth_manager import ensure_authenticated
from utils.logger_util import WorkerLogger
from utils.paths import auth_lock_file, auth_state_file

logger = WorkerLogger.get_logger()


@pytest.fixture(scope="class")
def _ensure_auth(get_context, env_config):
    """class 级：确保 context 处于登录态（跨 worker 文件锁 + 按环境的登录态文件）

    mock 模式：不打开登录页、不写登录态文件，直接在内存平台标记已登录。
    """
    if env_config.is_mock:
        get_platform().ensure_authenticated(env_config.username)
        logger.info("mock 模式：使用内存模拟登录态")
        return

    probe = get_context.new_page()
    try:

        def _login():
            LoginPageService(
                probe, env_config.login_full_url, env_config.username, env_config.password
            ).load_and_authenticate()

        reused = ensure_authenticated(
            page=probe,
            context=get_context,
            login_fn=_login,
            validate_selector=DashboardPage.READY_SELECTOR,
            state_file=auth_state_file(env_config),
            lock_file=auth_lock_file(env_config),
        )
        logger.info("复用已有登录态" if reused else "本次执行了登录并保存登录态")
        LoginPageService.close_announcement(probe)
    finally:
        probe.close()


@pytest.fixture(scope="function")
def authenticated_page(get_context, _ensure_auth) -> Iterator[Page]:
    """每条用例一个独立页面（共享登录态）"""
    page = get_context.new_page()
    yield page
    try:
        page.close()
    except Exception as e:
        logger.debug(f"关闭页面失败: {e}")


# ---------- 服务工厂（mock / 真实环境切换点）----------


@pytest.fixture(scope="function")
def ide_service(authenticated_page: Page, env_config: EnvironmentConfig) -> IDECommonService:
    """IDE 通用服务：导航 / 就绪检查 / 问题数读取"""
    if env_config.is_mock:
        return MockIDECommonService(authenticated_page, env_config)
    return IDECommonService(authenticated_page)


@pytest.fixture
def opened_ide(ide_service, app_fixture: AppConfig, env_config: EnvironmentConfig) -> IDECommonService:
    """仅需要 IDE 的用例才创建应用、导航并记录问题基线。"""
    ide_service.open_app(env_config.base_url, app_fixture.app_id, env_config.ide_version)
    return ide_service


@pytest.fixture
def entity_service(
    opened_ide, authenticated_page: Page, env_config: EnvironmentConfig
) -> EntityService | MockEntityService:
    if env_config.is_mock:
        return MockEntityService()
    return EntityService(authenticated_page)


@pytest.fixture(scope="function")
def auth_service(authenticated_page: Page, env_config: EnvironmentConfig) -> AuthService:
    """权限模块服务：导入权限模板"""
    if env_config.is_mock:
        return MockAuthService(authenticated_page, env_config)
    return AuthService(authenticated_page)


@pytest.fixture(scope="class")
def app_fixture(request, get_context, _ensure_auth, env_config: EnvironmentConfig) -> Iterator[AppConfig]:
    """创建本类独享的应用，回收时只操作本次创建的 ID。"""
    params = getattr(request, "param", None) or {}
    page = get_context.new_page()
    # 创建失败时保留管理页到 setup 报告采集完毕，再由 pytest 关闭。
    request.addfinalizer(page.close)
    api_cls, service_cls = (MockAppApi, MockAppService) if env_config.is_mock else (AppApi, AppService)
    manager = AppLifecycle(service_cls(page, env_config), api_cls(get_context, env_config.base_url), env_config)
    app = manager.create(params)
    try:
        yield app
    finally:
        manager.cleanup(app, strict=request.config.getoption("--strict-cleanup"))
