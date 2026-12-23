# ui_test_core — CodeWave UI 自动化最小核心框架

以 pytest + Playwright 为底座的三层 UI 自动化框架，用例层只保留一条主流程：

> 登录态复用 → 创建空白应用 → 进入 IDE → 导入权限模块 → 发布到开发环境 → 发布到生产环境 → 校验 IDE 无新增问题 → 自动删除应用

## 目录结构

```
ui_test_core/
├── conftest.py                 # 根配置：命令行参数、环境预检、浏览器上下文、结果钩子
├── pytest.ini / pyproject.toml
├── requirements.txt            # 全部依赖固定版本
├── Dockerfile                  # Playwright 官方镜像，可直接 CI 运行
├── config/
│   ├── settings.py             # EnvironmentConfig：读 config/<env>.yaml，环境变量可覆盖账号密码
│   ├── example.yaml            # 真实环境配置模板（占位值，无任何真实凭证）
│   ├── mock.yaml               # 离线 mock 环境配置（默认环境，无需任何凭证）
│   └── <env>.yaml              # 各环境配置（含真实凭证，已被 .gitignore 忽略）
├── mocks/                      # 离线 mock 层：mock 模式下替代真实环境与浏览器
│   ├── platform.py             # 内存版被测平台（登录 / 应用 / 发布 / 制品 / 权限模板）
│   ├── context.py              # MockBrowserContext / MockPage 等浏览器替身
│   └── services.py             # 与 testservices 接口一致的 mock 服务
├── utils/
│   ├── paths.py                # 所有路径的唯一来源
│   ├── logger_util.py          # 按 xdist worker 分文件的日志
│   ├── auth_manager.py         # 登录态复用（storage_state + 跨进程文件锁）
│   ├── failure_handler.py      # 失败现场：截图 / trace / 诊断 JSON / Allure 附件
│   ├── pytest_hooks.py         # 结果统计（rerun 感知）、按负责人汇总
│   ├── framework_precheck.py   # 启动前校验配置/凭证/上报参数，清理产物
│   ├── decorator_utils.py      # case_decorator / class_decorator（Allure + marker 一次声明）
│   ├── retry_utils.py / random_utils.py / version_utils.py / enum_utils.py
│   └── result_reporter.py / notification_utils.py   # 公司内部集成（lctp 上报 / popo），默认关闭
├── pageobjects/                # 只做定位与基础操作（base_page / platform / ide）
├── testservices/               # 业务编排：login / app / ide_common / auth / deployment
└── testcases/
    ├── conftest.py             # _ensure_auth / authenticated_page / app_fixture（自动创建与删除）
    └── main_flow/test_app_lifecycle.py   # 唯一主流程用例
```

## 快速开始

```bash
python3.10 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium

# 1) 离线 mock 模式：不连真实环境、不启动浏览器、不需要任何凭证
pytest                            # 等价于 pytest --env=mock（默认环境）

# 2) 真实环境：先准备配置（含真实账号密码，不会被提交）
cp config/example.yaml config/test.yaml   # 填写 base_url / 账号密码
pytest --env=test                 # 执行主流程
pytest --env=test --headed        # 有头模式观察
pytest --env=test -n 2 --dist=loadscope   # 多进程（登录态复用 + 文件锁保证只登录一次）
pytest --env=test --owner=demo_owner      # 只跑某负责人
pytest --env=test --strict-cleanup  # 用例结束后等应用真正删完（删除接口需 5~14 分钟），默认异步删除不阻塞
python scripts/lint_locators.py    # 定位器 / 等待规范检查（有 ERROR 时退出码 1，可直接接 CI）
allure serve report/allure_report  # 查看报告
```

账号密码也可以不写进 yaml，改用环境变量 `TEST_USERNAME` / `TEST_PASSWORD`。

## 脱敏与离线 mock 模式

仓库内不包含任何真实环境信息：域名、账号密码、数据库凭证、appId、JWT、内网 IP 全部为占位值，运行产物（登录态 / 日志 / 报告）已被 `.gitignore` 忽略。

`--env=mock`（默认）走 `mocks/` 的内存实现，整条主流程可在本机离线跑通：

| 环节 | 真实环境 | mock 模式 |
| --- | --- | --- |
| 浏览器上下文 | Playwright 启动 Chromium | `MockBrowserContext` / `MockPage`（不启浏览器、不发请求） |
| 登录 | 页面登录 + storage_state 复用 | `MockPlatform.ensure_authenticated`，不落盘登录态 |
| 应用创建 / 删除 / 列表 | `AppService` + `AppApi`（真实接口） | `MockAppService` / `MockAppApi`（内存状态机） |
| IDE 导航 / 问题数 | `IDECommonService` | `MockIDECommonService` |
| 导入权限模板 | `AuthService` | `MockAuthService` |
| DEV / PROD 发布、制品可达性 | `DeploymentService` | `MockDeploymentService`（制品地址 `http://mock-artifact.local/...`） |

切换点是 `config/<env>.yaml` 的 `mock: true`（或环境名本身就是 `mock`）：fixture 与服务工厂按 `env_config.is_mock` 选择真实实现或 mock 实现，用例层无感知。

## 用例怎么写

```python
@class_decorator(parent_suite="CodeWave 主流程", suite="应用生命周期")
@pytest.mark.parametrize("app_fixture", [{"prefix": "demo", "app_type": AppType.PC}], indirect=True)
class TestDemo:
    @case_decorator(title="用例标题", owner="demo_owner", mark=["test", "smoke", "p0"], reruns=1)
    def test_demo(self, authenticated_page: Page, app_fixture: AppConfig, env_config: EnvironmentConfig,
                  ide_service):
        ide_service.goto_design_url(env_config.base_url, app_fixture.app_id)
        ...
```

- `app_fixture`：class 级，进入时自动创建空白应用（创建前会异步清理上次运行残留的同前缀应用），退出时自动删除；参数见 `AppService.make_app_config`
- `authenticated_page`：function 级页面，共享登录态；同一个 class 内共享一个 BrowserContext（登录只做一次）
- `ide_service` / `auth_service` / `deployment_service`：服务工厂 fixture，mock 与真实环境下自动切换实现
- 断言只写在 testcases 层；pageobjects 不含业务逻辑；testservices 返回 `self` 支持链式调用

## 产物

| 目录 | 内容 |
| --- | --- |
| `logs/autotest_<worker>.log` | 每个 worker 一份日志 |
| `report/allure_report/` | Allure 结果（失败用例自动附带截图、trace、诊断 JSON、异常堆栈） |
| `screenshots/` `traces/` `diagnostics/` | 失败现场原始文件（trace 用 `playwright show-trace <zip>` 打开） |
| `output/summary/summary_<worker>.json` | 结果分片，session 结束时 master 聚合打印 |
| `certification/auth_state_<env>.json` | 登录态（含 cookie / token，禁止入库）；失效时自动重新登录；mock 模式不写该文件 |

每次运行开始会自动清空产物目录。

## 框架层关键设计

- **登录态复用**：`ensure_authenticated` 先带 state 打开应用中心校验，失败再登录；`filelock` 保证多 worker 只登录一次；登录态按环境分文件。平台的 `Authorization` / `refreshtoken` 存在 localStorage，context 创建晚了、只能事后注入 state 时会同时写入 cookie + localStorage。登录只对环境类异常（超时、Playwright 异常）重试，账号密码错误直接失败（`LoginError`）
- **异常处理原则**：pageobjects 只把「超时」当成条件分支（捕获 `PlaywrightTimeoutError`），其他异常抛出；`get_issue_count` 这类参与断言的读取不允许吞异常返回默认值；用例主体通过但 teardown 失败在汇总里记为「清理异常」，不计入通过
- **失败现场**：`FailureHandler` 挂在 BrowserContext 上，popup/多页面都能覆盖；trace 按用例分 chunk，通过的用例自动丢弃
- **rerun 感知**：`pytest-rerunfailures` 的中间失败不计入统计、不上报，只保留现场；重试后通过记为 `flaky_passed`。用例级重试只针对环境类失败（`pytest.ini` 的 `--rerun-except AssertionError`），业务断言失败不重试，避免真实缺陷被重试成通过
- **重试分层**：用例级用 `pytest-rerunfailures`（整条重跑，代价高）；步骤级用 `utils/retry_utils.retry_until_success`（只重试单个动作、失败后刷新页面），`BasePage.goto` 的加载重试也复用它，两处共用同一套「只重试超时/加载异常」的判定
- **配置预检**：配置文件缺失、字段缺失、账号为空、`--is_record` 缺 AK/SK 都在启动阶段给出明确提示并退出
- **显式等待**：发布/导入等后台任务全部用 `expect` 等待业务标志（如「访问信息」「导入成功」），列表刷新等以接口响应为信号，不用固定 sleep 猜时间
- **内部集成可选**：lctp 结果上报（`--is_record` + 环境变量）、popo 通知（`utils/notification_utils.py`）默认关闭，不影响主流程
- **应用清理不阻塞用例**：删除接口由服务端同步清理、5~14 分钟才返回。默认 teardown 通过 `AppApi` 异步发起删除并确认服务端已受理（status=DELETING，约 10 秒）后即返回；服务端在后台删完。需要零残留时加 `--strict-cleanup` 走 UI 删除并等待真正删完
- **残留自愈**：下次运行创建应用前查询同前缀应用，ACTIVE / DELETEFAILED 的残留会再次异步发起删除，DELETING 中的跳过
- **第三方请求屏蔽**：`config/<env>.yaml` 的 `blocked_hosts` 配置的域名（如七鱼客服长轮询）在 context 级直接 abort，减少网络抖动、加快 networkidle
- **发布后制品可达性**：`DeploymentService.check_artifact_reachable` 在 DEV / PROD 发布后用 `page.request` 探测访问地址（共享登录态、带重试），不可达即用例失败，探测详情作为附件
- **IDE 版本自检**：`goto_design_url(..., expected_version=env_config.ide_version)` 会读取「关于 IDE」并与配置比对（只比 major.minor），不一致只告警，提示维护配置
- **等待时长配置化**：删除等待 / 受理确认 / 制品探测等超时集中在 `config/<env>.yaml` 的 `timeouts:`，见 `config/example.yaml`

## 环境适配说明（测试环境实测）

主流程已在示例测试环境真实跑通（单次约 10~15 分钟，其中 DEV / PROD 发布各约 3 分钟）。适配过程中发现的环境特点，框架已做兼容：

| 环境现象 | 框架处理 |
| --- | --- |
| 测试环境 IDE 实际为 4.5（配置里写的是 4.1.0），「创建应用」多了一层「创建可视化应用」菜单 | `DashboardPage.click_create_app` 自动识别新旧菜单 |
| IDE 4.5 没有「权限」tab | `AuthService.verify_auth_module_imported` 改为校验页面树出现 permissionCenter / 权限中心 |
| 应用中心搜索框是 u-input 组件（无 placeholder，且不与「创建应用」同 div） | 按 `div[prefix='search'] input` 定位，旧版回退到首个 textbox |
| 创建 / 删除弹窗里的输入框没有 placeholder、aria-label、label[for]，无法按角色或标签定位 | `DashboardPage._form_item` 按标签文本（「应用名称」等）找到包含输入框的最近祖先，再在容器内取 textbox；删除确认框按「请输入应用标识」提示定位 |
| 页面刚出现「我的应用」时列表组件可能尚未挂载，此时回车搜索会被丢弃 | 搜索前先等列表首屏渲染，并以 `listApp?keyword=<name>` 接口响应为刷新信号 |
| 删除接口 `POST /api/v1/lcpapp/delete` 在服务端同步清理资源（已发布应用需先停止 DEV/PROD 环境），实测 5~14 分钟才返回，期间弹窗一直 loading、没有 toast；客户端断开也会继续删完 | 默认 teardown 用 `AppApi.delete_app_async` 异步发起、只确认受理（status=DELETING）；`--strict-cleanup` 时 `AppService.delete_app` 只点一次确定，先等接口返回（默认 10 分钟），超时只轮询应用列表、不重复点击，以应用从列表消失为准 |
| 删除过程中 status 会先变 DELETING，约 5 分钟后可能短暂变为 DELETEFAILED，但最终（约 11 分钟）仍会删除完成；UI 删除与接口删除都观察到了这一现象 | 不把 DELETEFAILED 当失败：残留清理时会对其再次异步发起删除（实测可受理），服务端最终以应用从列表消失为准 |
| 页面发请求时把登录态放在 `Authorization` / `refreshtoken` 请求头（localStorage），接口只带 cookie 也能通过鉴权 | `AppApi` 从 context 的 localStorage 取出这两个头一并带上，与页面行为保持一致 |
| 删除接口受不受理由列表接口秒级可见（`listApp` 返回 `status` 字段） | `AppApi.wait_until` 轮询 status，作为「服务端已受理」的信号，替代长时间等待接口返回 |

## 定位器与等待规范（lint）

`scripts/lint_locators.py` 检查 pageobjects / testservices / testcases，规则与退出码如下：

| 级别 | 规则 | 说明 |
| --- | --- | --- |
| ERROR | hashed-class | 依赖前端构建哈希类名（如 `u-button___PWPB-Zh8`），重新构建即失效；用 `class^='u-input___'` 这种只取前缀的写法不触发 |
| ERROR | time-sleep | pageobjects / testservices 中禁止 `time.sleep`，改用 `expect` / `wait_for` / 以接口响应为信号 |
| ERROR | fixed-wait | `wait_for_timeout` 超过 500ms 属于固定等待 |
| WARNING | nth | 依赖位置索引 `nth(N>0)`，DOM 顺序变化即失效，建议用 `filter(has_text=...)` 收窄 |
| WARNING | hash-like | 疑似哈希后缀类名（如 `xxx_toggle_Utwjx`），需人工确认 |
| WARNING | force-click | `click(force=True)` 跳过可操作性检查，可能掩盖遮挡 / 不可见问题 |
| WARNING | tag-filter | `locator("div").filter(has_text=...)` 这类全页扫描标签再按文本过滤的写法，慢且容易多匹配；优先 `get_by_role` / `get_by_text(exact=True)`，或先锁定容器 |
| WARNING | nth-child | 依赖列 / 位置序号 `:nth-child(N)` |
| WARNING | swallow | pageobjects 中 `except Exception` 后直接 `return 0/False/None`，可能把页面异常当成业务结果 |

确有必要的固定等待在行尾加 `# lint: allow <rule>` 豁免并写明原因，例如 `time.sleep(interval)  # lint: allow time-sleep —— 轮询接口状态`。

## Docker

```bash
docker build -t ui-test-core .
docker run --rm -v $PWD/config:/app/config -v $PWD/report:/app/report -v $PWD/logs:/app/logs ui-test-core
```

## 环境变量

| 变量 | 说明 |
| --- | --- |
| `TEST_USERNAME` / `TEST_PASSWORD` | 覆盖 yaml 中的账号密码 |
| `UI_TEST_LOG_LEVEL` | 控制台日志级别，默认 INFO（文件始终 DEBUG） |
| `RESULT_REPORT_AK` / `RESULT_REPORT_SK` / `LCTP_BASE_URL` | lctp 上报凭证与地址（地址不硬编码），配合 `--is_record` |
| `POPO_WEBHOOK_URL` / `POPO_ROBOT_TOKEN` / `POPO_DUTY_API` | popo 通知 / 值班查询（可选） |
