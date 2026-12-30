"""框架自测：不用业务环境，页面交互仅在本地 HTML 中执行。"""

from unittest.mock import Mock

import pytest

from config.domain import AppType, DeploymentType, EndType
from mocks.services import MockDeploymentService
from pageobjects.ide.deployment_page import DeploymentPage
from pageobjects.platform.dashboard_page import DashboardPage
from testcases.checks import (
    assert_artifact_reachable,
    assert_artifact_rendered,
    assert_no_issue_increase,
    assert_permissions_imported,
)
from testservices.ide.auth_service import AuthService
from testservices.ide.deployment_service import DeploymentPlan, DeploymentService
from testservices.ide.ide_common_service import IDECommonService
from testservices.platform.app_api import AppApi
from testservices.platform.app_service import AppLifecycle, AppService
from utils.auth_manager import ensure_authenticated
from utils.decorator_utils import case_decorator


def test_cold_start_validates_only_after_login(tmp_path):
    page, context = Mock(), Mock()
    login = Mock()
    reused = ensure_authenticated(
        page,
        context,
        login,
        state_file=tmp_path / "state.json",
        validate_selector="text=ready",
        lock_file=tmp_path / "state.lock",
    )
    assert not reused
    login.assert_called_once()
    page.wait_for_selector.assert_called_once()


@pytest.mark.parametrize(
    "body",
    [
        {"success": False, "result": {"count": 0, "rows": None}},
        {"success": True, "result": {"count": 1, "rows": None}},
        {},
    ],
)
def test_list_error_is_not_app_deletion(monkeypatch, body):
    api = AppApi(None, "https://example.invalid")
    monkeypatch.setattr(api, "_get", lambda *_: body)
    with pytest.raises(RuntimeError, match="查询应用列表失败"):
        api.app_status("sample")


def test_qa_empty_list_can_have_null_rows(monkeypatch):
    api = AppApi(None, "https://example.invalid")
    monkeypatch.setattr(api, "_get", lambda *_: {"success": True, "result": {"count": 0, "rows": None}})
    assert api.list_apps("sample") == []


@pytest.mark.parametrize("url", [None, "http-not-a-url", "https:///missing", "http://app:bad"])
def test_invalid_artifact_url_fails_before_probe(url):
    with pytest.raises(AssertionError, match="未生成|地址无效"):
        assert_artifact_reachable(MockDeploymentService(None), {"product_pc_url": url}, EndType.PC)


def test_unreachable_artifact_fails():
    with pytest.raises(AssertionError, match="不可达"):
        assert_artifact_reachable(
            MockDeploymentService(None), {"product_pc_url": "https://missing.invalid"}, EndType.PC
        )


def test_deployment_reads_only_current_dialog(page):
    page.set_content("""
        <div data-test-id="devPcUrl">https://previous.invalid</div>
        <div role="dialog"><h2>访问信息</h2><p>https://current.invalid</p></div>
    """)
    assert DeploymentPage(page).get_deployment_info()["product_pc_url"] == "https://current.invalid"


def test_issue_count_can_drop_but_not_increase(page):
    page.set_content('<button>预览</button><span class="s-designer-foot_problemsBadge">2</span>')
    ide = IDECommonService(page)
    ide.initial_issue_count = ide.ide_page.get_issue_count()
    page.set_content("<button>预览</button>")
    assert_no_issue_increase(ide)
    page.set_content('<button>预览</button><span class="s-designer-foot_problemsBadge">3</span>')
    with pytest.raises(AssertionError, match="初始 2，当前 3"):
        assert_no_issue_increase(ide)


def test_invalid_issue_badge_is_not_zero(page):
    page.set_content('<button>预览</button><span class="s-designer-foot_problemsBadge">未知</span>')
    with pytest.raises(RuntimeError, match="无法从问题徽章"):
        IDECommonService(page).ide_page.get_issue_count()


@pytest.mark.parametrize(("tab", "entry"), [("权限", "新建角色"), ("页面", "permissionCenter")])
def test_permission_entry_for_both_ide_versions(page, tab, entry):
    page.set_content(f"""
        <nav><span class="theme-left-categories tabItem active">{tab}</span></nav>
        <div id="app"><button>{entry}</button></div>
    """)
    assert_permissions_imported(AuthService(page), "导入成功")


def test_retry_marker_can_be_combined_with_priority():
    @case_decorator(title="重试示例", mark=["p0"], reruns=1)
    def example():
        pass

    marks = {mark.name: mark for mark in example.pytestmark}
    assert "p0" in marks
    assert marks["flaky"].kwargs["reruns"] == 1


@pytest.mark.parametrize("target", [DeploymentType.DEV, DeploymentType.PROD])
def test_publish_uses_requested_button_and_closes_result(page, monkeypatch, env_config, target):
    page.set_content("""
        <nav><span class="theme-left-categories tabItem active">页面</span></nav>
        <div data-test-id="frontendType-pc">PC端</div>
        <button onclick="showResult('dev')">预览</button>
        <button onclick="document.querySelector('#confirm').hidden=false">发布</button>
        <button id="confirm" hidden onclick="showResult('prod')">发 布</button>
        <div role="dialog" hidden><h2>访问信息</h2><p></p>
          <button aria-label="el.dialog.close" onclick="this.parentElement.hidden=true">关闭</button>
        </div>
        <script>
          function showResult(stage) {
            document.querySelector('p').textContent = 'https://' + stage + '.invalid';
            document.querySelector('[role=dialog]').hidden = false;
          }
        </script>
    """)
    deploy = DeploymentService(page, env_config)
    monkeypatch.setattr(deploy, "_prepare", lambda *_: None)
    monkeypatch.setattr(deploy.deploy_page, "fold_public_popup", lambda: None)
    info = deploy.publish(target)
    assert info["product_pc_url"] == f"https://{target.value}.invalid"
    assert not deploy.deploy_page.access_info_heading.is_visible()


@pytest.mark.parametrize("selected", [(EndType.H5,), (EndType.PC,), tuple(EndType)])
def test_end_selection_preserves_server(page, selected):
    page.set_content("""
        <div class="el-checkbox-group">
          <label><input type="checkbox" checked><span>PC端</span></label>
          <label><input type="checkbox"><span>H5端</span></label>
        </div>
        <label><input type="checkbox" checked disabled>服务端</label>
    """)
    DeploymentPage(page).select_ends(selected)
    assert page.get_by_label("PC端").is_checked() == (EndType.PC in selected)
    assert page.get_by_label("H5端").is_checked() == (EndType.H5 in selected)
    assert page.get_by_label("服务端").is_checked()


def test_both_urls_follow_labels_not_order(page):
    page.set_content("""
        <div role="dialog"><h2>访问信息</h2>
          <div>H5端最新发布</div><div>https://app.invalid/mobile</div>
          <div>PC端最新发布</div><div>https://app.invalid</div>
        </div>
    """)
    info = DeploymentPage(page).get_deployment_info(tuple(EndType))
    assert info["product_pc_url"] == "https://app.invalid"
    assert info["product_h5_url"] == "https://app.invalid/mobile"


def test_missing_h5_url_cannot_pass_using_pc_url():
    info = {"published_ends": (EndType.H5,), "product_pc_url": "https://app.invalid"}
    with pytest.raises(AssertionError, match="未生成 H5"):
        assert_artifact_reachable(MockDeploymentService(None), info, EndType.H5)


@pytest.mark.parametrize("ends", [(), (EndType.PC,), (EndType.H5, EndType.H5)])
def test_reject_invalid_ends_before_publish(page, env_config, ends):
    page.set_content("""
        <nav><span class="theme-left-categories tabItem active">页面</span></nav>
        <div data-test-id="frontendType-h5">H5端</div>
    """)
    with pytest.raises(ValueError, match="无效发布端"):
        DeploymentService(page, env_config).publish(DeploymentType.DEV, ends=ends)


def test_h5_only_cannot_import_permissions(page):
    page.set_content("""
        <nav><span class="theme-left-categories tabItem active">页面</span></nav>
        <div data-test-id="frontendType-h5">H5端</div>
    """)
    with pytest.raises(ValueError, match="需要 PC 端"):
        AuthService(page).import_auth_template()


@pytest.mark.parametrize("app_type", [AppType.H5, AppType.PC_H5])
def test_permissions_depend_on_app_not_selected_end(app_type, monkeypatch):
    plan = DeploymentPlan(app_type, None, (EndType.H5,), (DeploymentType.DEV,))
    auth = AuthService(None)
    monkeypatch.setattr(auth.ide_page, "frontend_ends", lambda: plan.expected_ends)
    import_template = Mock(return_value="导入成功")
    monkeypatch.setattr(auth, "import_auth_template", import_template)

    message = auth.prepare_default_permissions()

    expected_calls = 1 if app_type == AppType.PC_H5 else 0
    assert import_template.call_count == expected_calls
    assert message == ("导入成功" if expected_calls else None)


def test_default_all_cannot_silently_drop_added_end(env_config, monkeypatch):
    plan = DeploymentPlan(AppType.PC, EndType.H5, None, (DeploymentType.DEV,))
    deploy = DeploymentService(None, env_config)
    monkeypatch.setattr(deploy, "available_ends", lambda: (EndType.PC,))
    with pytest.raises(ValueError, match="无效发布端"):
        deploy.publish(DeploymentType.DEV, ends=plan.ends)


def test_publish_reuses_issue_baseline_and_actual_ends(env_config, monkeypatch):
    ide = IDECommonService(None)
    deploy = DeploymentService(None, env_config, ide=ide)
    ide.initial_issue_count = 2
    monkeypatch.setattr(ide.ide_page, "frontend_ends", lambda: (EndType.PC, EndType.H5))
    submit = Mock(return_value={"product_h5_url": "https://example.invalid/m"})
    monkeypatch.setattr(deploy, "signal_app_deploy", submit)
    monkeypatch.setattr(deploy, "close_result_dialog", Mock())

    result = deploy.publish(DeploymentType.DEV, ends=(EndType.H5,))

    assert submit.call_args.kwargs["issue_count"] == 2
    assert submit.call_args.kwargs["multi"] is True
    assert result["published_ends"] == (EndType.H5,)


def test_invalid_target_never_defaults_to_prod(page):
    with pytest.raises(ValueError):
        DeploymentService(page).signal_app_deploy("test", deployment_type="typo")


def test_artifact_opens_in_separate_tab(page):
    url = "https://artifact.invalid/"
    page.context.route(
        url, lambda route: route.fulfill(content_type="text/html; charset=utf-8", body="<main>业务首页</main>")
    )
    deploy = DeploymentService(page, {"artifact_expected_text": "业务首页"})
    assert_artifact_rendered(deploy, {"product_pc_url": url}, EndType.PC)
    assert page.context.pages == [page]
    assert page.url == "about:blank"


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<main></main>", ""),
        ("<main>统一错误页</main>", "业务首页"),
    ],
)
def test_http_200_alone_does_not_prove_rendering(page, html, expected):
    url = "https://artifact.invalid/"
    page.context.route(url, lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=html))
    deploy = DeploymentService(page, {"artifact_expected_text": expected, "artifact_probe_timeout": 1})
    with pytest.raises(AssertionError, match="未渲染|未显示"):
        assert_artifact_rendered(deploy, {"product_pc_url": url}, EndType.PC)
    assert page.context.pages == [page]


@pytest.mark.parametrize(
    ("status", "mime", "failure"), [(503, "text/html", "导航失败"), (200, "application/json", "未返回 HTML")]
)
def test_artifact_rejects_invalid_navigation(page, status, mime, failure):
    url = "https://artifact.invalid/"
    page.context.route(url, lambda route: route.fulfill(status=status, content_type=mime, body="{}"))
    with pytest.raises(AssertionError, match=failure):
        assert_artifact_rendered(DeploymentService(page), {"product_h5_url": url}, EndType.H5)
    assert page.context.pages == [page]


def test_permission_import_failure_is_not_hidden():
    auth = Mock()
    with pytest.raises(AssertionError, match="导入失败"):
        assert_permissions_imported(auth, "导入失败")
    auth.has_permission_entry.assert_not_called()
    auth.has_permission_entry.return_value = False
    with pytest.raises(AssertionError, match="未找到权限中心"):
        assert_permissions_imported(auth, "导入成功")


@pytest.mark.parametrize("outcome", ["success", "rejected", "missing_id", "config_failed"])
def test_creation_without_popup_submits_once_and_checks_configuration(page, env_config, outcome):
    url = "https://app.invalid/"
    calls = []
    page.route(
        url,
        lambda route: route.fulfill(
            content_type="text/html; charset=utf-8",
            body="""
        <a class="u-button__create" onclick="create()">创 建</a>
        <script>
          async function post(path, data) {
            const response = await fetch('/api/v1/' + path + '/add', {
              method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
            });
            return response.json();
          }
          async function create() {
            const app = await post('lcpapp', {name:'demo'});
            if (app.success && app.result) {
              await post('lcpAppConfig', {appId:'unrelated'});
              await post('lcpAppConfig', {appId:app.result});
            }
          }
        </script>
    """,
        ),
    )

    def respond(route):
        if route.request.url.endswith("/lcpapp/add"):
            calls.append("create")
            route.fulfill(
                json={
                    "success": outcome != "rejected",
                    "msg": "名称重复",
                    "result": None if outcome == "missing_id" else "id-demo",
                }
            )
        else:
            app_id = route.request.post_data_json["appId"]
            calls.append(app_id)
            route.fulfill(json={"success": app_id == "id-demo" and outcome != "config_failed", "msg": "端配置失败"})

    page.route("**/api/v1/*/add", respond)
    page.goto(url)
    service = AppService(page, env_config)
    app = service.make_app_config()
    app.app_name = "demo"
    if outcome == "success":
        assert service._submit_creation(app) == "id-demo"
        assert calls == ["create", "unrelated", "id-demo"]
        assert page.context.pages == [page]
    else:
        failure = {"rejected": "名称重复", "missing_id": "缺少有效 appId", "config_failed": "端配置失败"}[outcome]
        with pytest.raises(RuntimeError, match=failure):
            service._submit_creation(app)
        assert app.app_id == ("id-demo" if outcome == "config_failed" else None)
    assert calls.count("create") == 1


def test_partial_creation_only_cleans_the_confirmed_id():
    service, api = Mock(), Mock()
    app = AppService.make_app_config()
    service.make_app_config.return_value = app
    api.find_app.side_effect = [None, {"appId": "id-demo", "status": "ACTIVE"}]
    api.wait_until.return_value = "GONE"

    def fail_configuration(created):
        created.app_id = "id-demo"
        raise RuntimeError("端配置失败")

    service.create_app.side_effect = fail_configuration
    with pytest.raises(RuntimeError, match="端配置失败"):
        AppLifecycle(service, api, {}).create({})
    api.delete_app_async.assert_called_once_with("id-demo", app.app_name)


@pytest.mark.parametrize(
    ("end", "path", "title", "text", "failure"),
    [
        (EndType.PC, "/dashboard", "总览页-demo", "顶部导航一", None),
        (EndType.H5, "/m/index", "首页-demo", "智能开发平台", None),
        (EndType.PC, "/login", "总览页-demo", "顶部导航一", "路径错误"),
        (EndType.H5, "/m/index", "首页-other", "智能开发平台", "标题错误"),
        (EndType.PC, "/dashboard", "总览页-demo", "系统错误", "未显示"),
    ],
)
def test_artifact_landing_contract(page, end, path, title, text, failure):
    url = "https://artifact.invalid" + path
    page.context.route(
        url,
        lambda route: route.fulfill(
            content_type="text/html; charset=utf-8", body=f"<title>{title}</title><main>{text}</main>"
        ),
    )
    service = DeploymentService(page, {"artifact_probe_timeout": 1})
    info = {f"product_{end.value}_url": url}
    if failure:
        with pytest.raises(AssertionError, match=failure):
            assert_artifact_rendered(service, info, end, app_name="demo")
    else:
        assert_artifact_rendered(service, info, end, app_name="demo")
    assert page.context.pages == [page]


def test_create_form_sets_state_instead_of_toggling(page):
    page.set_content("""<div class="u-form___test">
        <label><input type="checkbox">PC端</label>
        <label><input type="checkbox" checked>H5端</label>
    </div>""")
    dashboard = DashboardPage(page)
    for _ in range(2):
        dashboard.set_frontend_checked(EndType.PC, True)
        dashboard.set_frontend_checked(EndType.H5, False)
    assert page.get_by_label("PC端").is_checked()
    assert not page.get_by_label("H5端").is_checked()


def test_delete_confirmation_fills_only_prompted_input(page):
    page.set_content("""
        <input aria-label="应用搜索" value="保留搜索内容">
        <div role="dialog">
            <div><span>请输入应用标识：demo</span><div><input></div></div>
            <button>确 定</button>
        </div>
    """)
    DashboardPage(page).fill_delete_confirmation("demo")
    assert page.get_by_role("dialog").get_by_role("textbox").input_value() == "demo"
    assert page.get_by_label("应用搜索").input_value() == "保留搜索内容"


def test_search_waits_for_new_empty_state(page):
    url = "https://app.invalid/"
    page.route(
        url,
        lambda route: route.fulfill(
            content_type="text/html; charset=utf-8",
            body="""
        <span class="u-pagination_total__test">共 3 条</span>
        <input onkeydown="if(event.key==='Enter') fetch('/lcpapp/listApp?keyword='+this.value)
            .then(r=>r.json()).then(()=>setTimeout(()=>document.body.innerHTML='<div>没有任何应用~</div>', 650))">
    """,
        ),
    )
    page.route(
        "**/lcpapp/listApp?keyword=gone", lambda route: route.fulfill(json={"result": {"rows": None, "count": 0}})
    )
    page.goto(url)
    dashboard = DashboardPage(page)
    dashboard.search_app("gone")
    assert dashboard.get_app_count() == 0
