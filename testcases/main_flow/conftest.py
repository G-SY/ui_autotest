"""仅主流程使用的发布选项、参数化与应用端准备。"""

import pytest
from playwright.sync_api import Page

from config.domain import AppType, DeploymentType, EndType
from config.settings import EnvironmentConfig
from mocks.services import MockDeploymentService
from testservices.ide.deployment_service import DeploymentPlan, DeploymentService
from testservices.ide.ide_common_service import IDECommonService


def _deploy_targets(config) -> tuple[DeploymentType, ...]:
    target = config.getoption("--deploy-target")
    return (DeploymentType.DEV, DeploymentType.PROD) if target == "both" else (DeploymentType(target),)


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """仅发布场景读取发布选项，非法组合在创建应用前拒绝。"""
    if "publish_ide" not in metafunc.fixturenames:
        return
    option = metafunc.config.getoption
    app_type = {"pc": AppType.PC, "h5": AppType.H5, "both": AppType.PC_H5}[option("--app-type")]
    extra = option("--add-end")
    requested = option("--deploy-ends")
    ends = None
    if requested:
        ends = tuple(EndType) if requested == "both" else (EndType(requested),)
    try:
        plan = DeploymentPlan(
            app_type=app_type,
            extra_end=EndType(extra) if extra else None,
            selected=ends,
            targets=_deploy_targets(metafunc.config),
        )
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from exc
    path = f"{app_type.value}+add-{extra}" if extra else app_type.value
    metafunc.parametrize(
        "app_fixture,deployment_plan",
        [({"prefix": "uicore", "app_type": app_type}, plan)],
        indirect=["app_fixture"],
        ids=[f"{path}-{requested or 'all'}"],
    )


@pytest.fixture
def publish_ide(opened_ide: IDECommonService, deployment_plan: DeploymentPlan) -> IDECommonService:
    if deployment_plan.extra_end:
        original = EndType.for_app(deployment_plan.app_type)
        assert set(opened_ide.available_ends()) == set(original), "新增端前应用类型与创建参数不一致"
        opened_ide.add_end(deployment_plan.extra_end)
    actual = opened_ide.available_ends()
    assert set(actual) == set(deployment_plan.expected_ends), (
        f"发布前应用端不一致：预期 {deployment_plan.expected_ends}，实际 {actual}"
    )
    return opened_ide


@pytest.fixture
def deployment_service(authenticated_page: Page, env_config: EnvironmentConfig, ide_service) -> DeploymentService:
    service = MockDeploymentService if env_config.is_mock else DeploymentService
    return service(authenticated_page, env_config, ide=ide_service)
