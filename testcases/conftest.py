"""用例层 fixture：登录态复用、已登录页面、应用（自动创建 / 自动删除）、服务工厂

mock 模式（--env=mock）下：登录、应用、IDE、权限、发布全部走 mocks/ 下的内存实现；
真实环境下走 testservices 的真实实现。用例只依赖接口，不感知差异。
"""
import pytest
from playwright.sync_api import Page

from config.settings import EnvironmentConfig
from mocks.platform import get_platform
from mocks.services import (
    MockAppApi,
    MockAppService,
    MockAuthService,
    MockDeploymentService,
    MockIDECommonService,
)
from testservices.ide.auth_service import AuthService
from testservices.ide.deployment_service import DeploymentService
from testservices.ide.ide_common_service import IDECommonService
from testservices.platform.app_api import STATUS_DELETING, STATUS_DELETE_FAILED, STATUS_GONE, AppApi
from testservices.platform.app_service import AppConfig, AppService
from testservices.platform.login_service import LoginPageService
from utils.auth_manager import ensure_authenticated
from utils.enum_utils import AppType, ComponentType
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
            LoginPageService(probe, env_config.login_full_url, env_config.username, env_config.password).load_and_authenticate()

        reused = ensure_authenticated(
            page=probe,
            context=get_context,
            login_fn=_login,
            state_file=auth_state_file(env_config.env),
            lock_file=auth_lock_file(env_config.env),
        )
        logger.info("复用已有登录态" if reused else "本次执行了登录并保存登录态")
        LoginPageService.close_announcement(probe)
    finally:
        probe.close()


@pytest.fixture(scope="function")
def authenticated_page(get_context, _ensure_auth) -> Page:
    """每条用例一个独立页面（共享登录态）"""
    page = get_context.new_page()
    yield page
    try:
        page.close()
    except Exception as e:
        logger.debug(f"关闭页面失败: {e}")


# ---------- 服务工厂（mock / 真实环境切换点）----------

@pytest.fixture(scope="function")
def ide_service(authenticated_page: Page, env_config: EnvironmentConfig):
    """IDE 通用服务：导航 / 就绪检查 / 问题数校验"""
    if env_config.is_mock:
        return MockIDECommonService(authenticated_page, env_config)
    return IDECommonService(authenticated_page)


@pytest.fixture(scope="function")
def auth_service(authenticated_page: Page, env_config: EnvironmentConfig):
    """权限模块服务：导入权限模板"""
    if env_config.is_mock:
        return MockAuthService(authenticated_page, env_config)
    return AuthService(authenticated_page)


@pytest.fixture(scope="function")
def deployment_service(authenticated_page: Page, env_config: EnvironmentConfig):
    """部署服务：DEV / PROD 发布与制品可达性探测"""
    if env_config.is_mock:
        return MockDeploymentService(authenticated_page, env_config)
    return DeploymentService(authenticated_page)


def _cleanup_leftovers(api, prefix: str):
    """上次运行异常退出可能留下应用：创建新应用前，先把残留应用的删除请求再次异步发出"""
    try:
        rows = api.list_apps(prefix)
    except Exception as e:
        logger.warning(f"查询残留应用失败（忽略，继续创建）: {e}")
        return
    for row in rows:
        name = str(row.get("name") or "")
        if not name.startswith(prefix):
            continue
        if row.get("status") == STATUS_DELETING:
            logger.warning(f"残留应用 {name} 正在删除中（服务端清理较慢），跳过")
            continue
        if row.get("status") == STATUS_DELETE_FAILED:
            logger.warning(f"残留应用 {name} 上次删除失败（DELETEFAILED），重新发起删除")
        else:
            logger.warning(f"发现上次运行残留的应用 {name}，异步发起删除")
        api.delete_app_async(row["appId"], name)


def _delete_async(api, app: AppConfig, accept_timeout: float):
    """异步发起删除并确认服务端已受理（status 变为 DELETING 或已消失）"""
    api.delete_app_async(app.app_id, app.app_name)
    status = api.wait_until(app.app_name, lambda s: s in (STATUS_DELETING, STATUS_GONE), timeout=accept_timeout)
    if status is None:
        raise RuntimeError(f"删除请求 {accept_timeout:.0f}s 内未被服务端受理（当前 status={api.app_status(app.app_name)}）")
    logger.info(f"删除请求已被服务端受理（status={status}），服务端将在后台完成清理，不阻塞用例")


@pytest.fixture(scope="class")
def app_fixture(request, get_context, _ensure_auth, env_config: EnvironmentConfig) -> AppConfig:
    """class 级应用：进入时创建空白应用（先清理上次残留），退出时自动删除

    mock 模式下 create/delete/listApp 全部走内存实现，行为与真实环境一致。

    删除接口由服务端同步清理资源（已发布应用要先停止 DEV/PROD 环境），实测 5~14 分钟才返回，因此：
    - 默认：通过接口异步发起删除，只确认服务端已受理（status=DELETING），不阻塞用例；
      万一仍有残留，下次运行会在创建前再次发起删除（见 _cleanup_leftovers）。
    - --strict-cleanup：走 UI 删除并等待服务端真正删完（最长 timeouts.delete_api_timeout 秒），
      用于要求零残留的场合。

    用法：
        @pytest.mark.parametrize("app_fixture", [{"prefix": "uicore", "component_type": ComponentType.VUE3,
                                                  "app_type": AppType.PC}], indirect=True)
    """
    params = dict(getattr(request, "param", None) or {})
    prefix = params.get("prefix", "uicore")
    app = AppService.make_app_config(
        prefix=prefix,
        component_type=params.get("component_type", ComponentType.VUE3),
        app_type=params.get("app_type", AppType.PC),
    )
    app.database = AppService.database_from_env(env_config)

    is_mock = env_config.is_mock
    api = (MockAppApi if is_mock else AppApi)(get_context, env_config.base_url)
    _cleanup_leftovers(api, prefix)

    mgmt_page = get_context.new_page()
    service = (MockAppService if is_mock else AppService)(mgmt_page, env_config)
    try:
        service.goto_dashboard()
        service.create_app(app)
    except Exception:
        mgmt_page.close()
        raise

    yield app

    strict = request.config.getoption("--strict-cleanup", default=False)
    try:
        if strict:
            service.delete_app(
                app,
                api_timeout=int(env_config.get("delete_api_timeout", 600)) * 1000,
                list_polls=int(env_config.get("delete_list_polls", 6)),
                poll_interval=int(env_config.get("delete_list_interval", 30)),
            )
        else:
            try:
                _delete_async(api, app, accept_timeout=float(env_config.get("delete_accept_timeout", 30)))
            except Exception as e:
                logger.error(f"{e}，改为走 UI 删除并等待服务端完成")
                service.delete_app(app, api_timeout=int(env_config.get("delete_api_timeout", 600)) * 1000)
    except Exception as e:
        logger.error(f"应用 {app.app_name}（{app.app_identification}）未能自动清理，请手动删除: {e}")
    finally:
        try:
            mgmt_page.close()
        except Exception:
            pass
