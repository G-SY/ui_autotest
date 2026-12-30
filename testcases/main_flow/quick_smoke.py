"""仅按文件路径显式运行，避免完整回归重复创建应用、导入模板。"""

import pytest

from testcases.checks import assert_no_issue_increase, assert_permissions_imported
from testservices.ide.auth_service import AuthService
from testservices.ide.ide_common_service import IDECommonService
from utils.decorator_utils import case_decorator


@pytest.mark.parametrize("app_fixture", [{"prefix": "uismoke"}], indirect=True)
@case_decorator(title="创建应用并导入默认权限模块（不发布）", owner="demo_owner", mark=["test", "smoke", "p0"])
def test_import_auth(opened_ide: IDECommonService, auth_service: AuthService) -> None:
    message = auth_service.import_auth_template()
    assert_permissions_imported(auth_service, message)
    assert_no_issue_increase(opened_ide)
