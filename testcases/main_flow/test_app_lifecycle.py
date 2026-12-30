"""应用主流程：权限模板导入、DEV/PROD 发布与 IDE 问题数回归。"""

import allure

from config.domain import EndType
from testcases.checks import (
    assert_artifact_reachable,
    assert_artifact_rendered,
    assert_no_issue_increase,
    assert_permissions_imported,
)
from testservices.ide.auth_service import AuthService
from testservices.ide.deployment_service import DeploymentPlan, DeploymentService
from testservices.ide.ide_common_service import IDECommonService
from testservices.platform.app_service import AppConfig
from utils.decorator_utils import case_decorator, class_decorator


@class_decorator(parent_suite="CodeWave 主流程", suite="应用生命周期", sub_suite="应用主流程")
class TestAppLifecycle:
    @case_decorator(
        title="应用主流程：创建应用 → 发布并验证所选端制品",
        description="有 PC 端时导入系统默认权限模板，并发布到指定环境，制品可访问，且 IDE 问题数不增加",
        owner="demo_owner",
        severity="critical",
        mark=["test", "smoke", "p0", "core_cases", "e2e"],
    )
    def test_app_lifecycle(
        self,
        publish_ide: IDECommonService,
        auth_service: AuthService,
        deployment_service: DeploymentService,
        deployment_plan: DeploymentPlan,
        app_fixture: AppConfig,
    ) -> None:
        message = auth_service.prepare_default_permissions()
        if EndType.PC in deployment_plan.expected_ends:
            assert_permissions_imported(auth_service, message)
        else:
            assert message is None, "纯 H5 应用应跳过权限导入"

        for target in deployment_plan.targets:
            with allure.step(f"发布并验证 {target.value.upper()} 制品"):
                info = deployment_service.publish(target, ends=deployment_plan.ends)
                for end in deployment_plan.ends:
                    assert_artifact_reachable(deployment_service, info, end)
                    assert_artifact_rendered(deployment_service, info, end, app_name=app_fixture.app_name)

        assert_no_issue_increase(publish_ide)
