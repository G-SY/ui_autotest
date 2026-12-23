"""
应用主流程（最小用例集）

登录态复用 → 创建空白应用 → 进入 IDE → 导入权限模块 → 发布到开发环境 → 发布到生产环境
→ 校验制品访问地址可达 → 校验 IDE 问题数未新增 → 自动删除应用（异步，不阻塞用例）
"""
import json

import allure
import pytest
from playwright.sync_api import Page

from config.settings import EnvironmentConfig
from testservices.platform.app_service import AppConfig
from utils.decorator_utils import case_decorator, class_decorator
from utils.enum_utils import AppType, ComponentType, DbType, DeploymentType
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

APP_PARAMS = {"prefix": "uicore", "component_type": ComponentType.VUE3, "app_type": AppType.PC}


def _attach_info(name: str, info: dict):
    allure.attach(json.dumps(info, ensure_ascii=False, indent=2), name=name, attachment_type=allure.attachment_type.JSON)


def _assert_pc_url(info: dict, stage: str):
    url = (info or {}).get("product_pc_url")
    assert url and url.startswith("http"), f"{stage}：未生成 PC 端访问地址，实际发布信息：{info}"
    logger.info(f"{stage}：PC 端访问地址 {url}")


def _assert_artifact_reachable(deploy, info: dict, stage: str, timeout: int):
    """发布后访问地址必须可以访问（刚发布实例可能还在启动，服务层会重试）"""
    ok, detail = deploy.check_artifact_reachable(info, timeout=timeout)
    allure.attach(detail or "-", name=f"{stage}制品可达性", attachment_type=allure.attachment_type.TEXT)
    assert ok, f"{stage}：发布后制品访问地址不可达（{detail}）"


@class_decorator(parent_suite="CodeWave 主流程", suite="应用生命周期", sub_suite="应用主流程")
@pytest.mark.parametrize("app_fixture", [APP_PARAMS], indirect=True)
class TestAppLifecycle:

    @case_decorator(
        title="应用主流程：创建应用 → 导入权限模块 → 发布开发环境 → 发布生产环境",
        description="验证新建应用可以导入系统默认权限模板，并依次发布到开发环境与生产环境，且 IDE 无新增问题",
        owner="demo_owner",
        severity="critical",
        mark=["test", "smoke", "p0", "core_cases"],
    )
    def test_app_lifecycle(
            self,
            authenticated_page: Page,
            app_fixture: AppConfig,
            env_config: EnvironmentConfig,
            ide_service,
            auth_service,
            deployment_service,
    ):
        """服务由 fixture 注入：mock 模式（--env=mock）拿到内存实现，真实环境拿到 testservices 实现"""
        app = app_fixture
        logger.info(f"开始执行主流程，应用：{app.app_name}（appId={app.app_id}）")

        ide = ide_service
        ide.goto_design_url(env_config.base_url, app.app_id, expected_version=env_config.ide_version)
        initial_issue_count = ide.ide_page.get_issue_count()
        probe_timeout = int(env_config.get("artifact_probe_timeout", 30)) * 1000

        with allure.step(f"导入权限模块（{app.app_name}）"):
            auth_service.import_auth_template().verify_auth_module_imported()

        deploy = deployment_service
        with allure.step("发布到开发环境（预览）"):
            dev_info = deploy.signal_app_deploy(
                env_config.env, db_type=DbType.AUTO, issue_count=initial_issue_count, deployment_type=DeploymentType.DEV
            )
            _attach_info("开发环境访问信息", dev_info)
            _assert_pc_url(dev_info, "开发环境")
            _assert_artifact_reachable(deploy, dev_info, "开发环境", probe_timeout)
            deploy.close_result_dialog()

        with allure.step("发布到生产环境"):
            prod_info = deploy.signal_app_deploy(
                env_config.env, db_type=DbType.AUTO, issue_count=initial_issue_count, deployment_type=DeploymentType.PROD
            )
            _attach_info("生产环境访问信息", prod_info)
            _assert_pc_url(prod_info, "生产环境")
            _assert_artifact_reachable(deploy, prod_info, "生产环境", probe_timeout)
            deploy.close_result_dialog()

        with allure.step("校验 IDE 问题数未新增"):
            ide.validate_results(initial_issue_count, "应用主流程（导入权限 + DEV/PROD 发布）")
