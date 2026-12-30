"""用例层共享业务预期。服务只返回操作结果，不替用例决定是否通过。"""

from urllib.parse import urlsplit

import allure

from config.domain import EndType
from testservices.ide.auth_service import AuthService
from testservices.ide.deployment_service import DeploymentService
from testservices.ide.ide_common_service import IDECommonService


@allure.step("验证权限模板导入结果与权限入口")
def assert_permissions_imported(auth: AuthService, message: str | None) -> None:
    assert message == "导入成功", f"权限模板应导入成功，实际提示：{message!r}"
    assert auth.has_permission_entry(), "导入后未找到权限中心或角色管理入口"


@allure.step("验证 IDE 问题数未增加")
def assert_no_issue_increase(ide: IDECommonService) -> None:
    initial = ide.initial_issue_count
    assert initial is not None, "未记录 IDE 问题基线"
    current = ide.get_issue_count()
    assert current <= initial, f"IDE 问题数增加：初始 {initial}，当前 {current}"


def assert_artifact_reachable(deploy: DeploymentService, info: dict, end: EndType) -> None:
    label = end.value.upper()
    with allure.step(f"检查 {label} 制品地址及 HTTP 可达性"):
        url = info.get(f"product_{end.value}_url")
        assert isinstance(url, str) and url, f"未生成 {label} 制品访问地址"
        try:
            parsed = urlsplit(url)
            valid = (
                parsed.scheme in ("http", "https")
                and parsed.hostname
                and parsed.port != 0
                and not any(c.isspace() for c in url)
            )
        except ValueError:
            valid = False
        assert valid, f"{label} 制品地址无效：应为带主机名的 HTTP(S) URL"
        ok, detail = deploy.check_artifact_reachable(info, end=end)
        allure.attach(detail or "-", name=f"{label} 制品可达性", attachment_type=allure.attachment_type.TEXT)
        assert ok, f"{label} 制品地址不可达：{detail}"


# 默认空白应用的首屏约定，预期不取自本次发布返回值。
_ARTIFACT_HOME = {
    EndType.PC: ("/dashboard", "总览页-{app_name}", "顶部导航一"),
    EndType.H5: ("/m/index", "首页-{app_name}", "智能开发平台"),
}


def assert_artifact_rendered(deploy: DeploymentService, info: dict, end: EndType, *, app_name: str = "") -> None:
    label = end.value.upper()
    if not deploy.browser_enabled:
        with allure.step(f"Mock 不启动浏览器，未检查 {label} 页面渲染"):
            return
    path, title, text = _ARTIFACT_HOME[end]
    cfg = deploy.env_config or {}
    key = f"artifact_{end.value}_expected_"
    text = cfg.get(key + "text", "") or cfg.get("artifact_expected_text", "") or text
    path = cfg.get(key + "path", "") or (path if app_name else "")
    title = (cfg.get(key + "title", "") or (title if app_name else "")).replace("{app_name}", app_name)
    with (
        allure.step(f"验证 {label} 制品：{path}、{title}、{text}"),
        deploy.inspect_artifact(info, end, text, path, title) as result,
    ):
        assert result.status is not None and 200 <= result.status < 300, f"{label} 页面导航失败：HTTP {result.status}"
        assert result.content_type == "text/html", f"{label} 制品未返回 HTML：{result.content_type}"
        if path:
            assert result.path == path, f"{label} 首屏路径错误：预期 {path}，实际 {result.path}"
        if title:
            assert result.title == title, f"{label} 制品标题错误：预期 {title}，实际 {result.title}"
        assert result.visible, f"{label} 未显示预期的制品页面内容：{text}"
