# ui_test_core — CodeWave UI 自动化最小核心框架

以 pytest + Playwright 为底座的三层 UI 自动化框架，默认执行实体管理回归和完整主流程，另提供显式运行的快速冒烟：

> 登录态复用 → 创建空白应用 → 进入 IDE → 导入权限模块 → 发布到开发环境 → 发布到生产环境 → 校验 IDE 问题数未增加 → 自动删除应用

## 目录结构

```
ui_test_core/
├── conftest.py                 # 根配置：命令行参数、环境预检、浏览器上下文、结果钩子
├── pytest.ini / pyproject.toml
├── requirements.txt            # 全部依赖固定版本
├── Dockerfile                  # Playwright 官方镜像，可直接 CI 运行
├── config/
│   ├── domain.py               # 应用、端、发布等业务枚举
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
│   ├── browser_manager.py      # 上下文初始化、网络拦截与资源回收
│   ├── auth_manager.py         # 登录态复用（storage_state + 跨进程文件锁）
│   ├── failure_handler.py      # 失败现场：截图 / trace / 诊断 JSON / Allure 附件
│   ├── pytest_hooks.py         # 结果统计（rerun 感知）、按负责人汇总
│   ├── framework_precheck.py   # 启动前校验配置/凭证/上报参数
│   ├── decorator_utils.py      # case_decorator / class_decorator（Allure + marker 一次声明）
│   ├── retry_utils.py / random_utils.py / version_utils.py / enum_utils.py
│   └── result_reporter.py / notification_utils.py   # 公司内部集成（lctp 上报 / popo），默认关闭
├── pageobjects/                # 只做定位与基础操作（base_page / platform / ide）
├── testservices/               # 业务编排：login / app / ide_common / auth / deployment
└── testcases/
    ├── conftest.py             # _ensure_auth / authenticated_page / app_fixture（自动创建与删除）
    ├── ide/test_entity.py         # 创建实体、默认主键、按名称删除
    └── main_flow/
        ├── conftest.py             # 发布计划与增端准备，仅主流程加载
        ├── test_app_lifecycle.py  # 默认完整链路，含两次发布
        └── quick_smoke.py         # 指定路径运行，不发布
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
pytest --env=test testcases/main_flow/quick_smoke.py  # 创建应用、导入权限、校验问题数并清理，不发布
pytest --env=test testcases/ide/test_entity.py  # 只跑实体管理，不发布
pytest --env=test -m e2e --deploy-target=dev   # 仅开发环境预览
pytest --env=test -m e2e --deploy-target=prod  # 仅生产环境发布（需单独授权）
pytest --env=test -m e2e --deploy-target=both  # 先 DEV 再 PROD，默认行为，仅在获准的隔离环境运行
pytest --env=test --headed        # 有头模式观察
pytest --env=test -n 2 --dist=loadscope   # 多进程（登录态复用 + 跨进程文件锁）
pytest --env=test --owner=demo_owner      # 只跑某负责人
pytest --env=test --strict-cleanup  # 用例结束后等应用真正删完（删除接口需 5~14 分钟），默认异步删除不阻塞
python scripts/lint_locators.py    # 定位器 / 等待规范检查（有 ERROR 时退出码 1，可直接接 CI）
allure serve report/run_日期_时间_批次号/allure-results  # 替换成控制台打印的本次目录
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

## 发布验证

`--env` 选择登录的平台。**只跑开发环境必须显式指定 `--deploy-target=dev`**；不指定时沿用原流程，依次发布 DEV、PROD。真实发布前请确认授权。

| 参数 | 可选值 | 默认行为 |
| --- | --- | --- |
| `--app-type` | `pc` / `h5` / `both` | 创建 PC 应用 |
| `--add-end` | `pc` / `h5` | 不增端；指定时在 IDE 页面树添加缺少的端 |
| `--deploy-ends` | `pc` / `h5` / `both` | 发布增端后的全部前端，服务端保持平台默认 |
| `--deploy-target` | `dev` / `prod` / `both` | 先 DEV 再 PROD |

```bash
# 双端应用，仅预览 H5
pytest --env=test -m e2e --app-type=both --deploy-ends=h5 --deploy-target=dev
# PC 单端创建，IDE 添加 H5，预览双端
pytest --env=test -m e2e --app-type=pc --add-end=h5 --deploy-target=dev
# 纯 H5，跳过权限模板导入
pytest --env=test -m e2e --app-type=h5 --deploy-target=dev
```

权限模块要求应用有 PC 端，与本次选中哪些发布端无关。发布前按 IDE 端节点校验选择；发布后从同一访问信息弹窗按端提取地址，只检查所选端的 HTTP 可达性与页面渲染。H5 用 390×844 视口，不模拟真机。

发布主流程除 HTTP 和 HTML 校验外，还逐端等待并检查以下业务内容（默认空白应用）：

| 端 | 最终路径 | 页面标题 | 唯一可见文本 |
| --- | --- | --- | --- |
| PC | `/dashboard` | `总览页-{app_name}` | 顶部导航一 |
| H5 | `/m/index` | `首页-{app_name}` | 智能开发平台 |

`{app_name}` 使用本次创建的应用名称。其他模板可在环境 YAML 顶层设置 `artifact_pc_expected_path`、`artifact_pc_expected_title`、`artifact_pc_expected_text`（H5 对应 `artifact_h5_*`），见 [示例配置](config/example.yaml)。文本优先使用端级配置、通用 `artifact_expected_text`、默认业务文案，空配置不会退化为非空白检查。Mock 不启动浏览器。

创建应用只提交一次。框架按应用名称匹配 `POST /api/v1/lcpapp/add`，取得 appId 后匹配 `POST /api/v1/lcpAppConfig/add`，两次响应均须成功。IDE 由 `opened_ide` 独立打开并等待就绪，不要求创建页自动弹窗。这是应用准备步骤，不验证产品自动弹窗功能。创建结果未知时不要盲目重试或按名称删除。

## 用例怎么写

发布用例按业务步骤写，应用类型、增端、发布目标从命令行传入。`publish_ide` 和 `deployment_plan` 配套使用，不再手动参数化 `app_fixture`。例如：

```python
from testcases.checks import (
    assert_artifact_reachable,
    assert_artifact_rendered,
    assert_no_issue_increase,
    assert_permissions_imported,
)
from config.domain import EndType


def test_publish(publish_ide, auth_service, deployment_service, deployment_plan, app_fixture):
    message = auth_service.prepare_default_permissions()
    if EndType.PC in deployment_plan.expected_ends:
        assert_permissions_imported(auth_service, message)
    else:
        assert message is None, "纯 H5 应用应跳过权限导入"

    for target in deployment_plan.targets:
        result = deployment_service.publish(target, ends=deployment_plan.ends)
        for end in deployment_plan.ends:
            assert_artifact_reachable(deployment_service, result, end)
            assert_artifact_rendered(deployment_service, result, end)
    assert_no_issue_increase(publish_ide)
```

`prepare_default_permissions()` 返回实际导入提示，纯 H5 返回 `None`。`import_auth_template()` 要求存在 PC 端，不再链式调用。按发布计划的预期端逐个检查制品，不从实际返回的地址反推应验证的端。参数组合错误在收集阶段报错，不创建应用。

实体回归见 [实体管理](testcases/ide/test_entity.py)：同一类共享应用，每条用例独立进入 IDE，使用不同实体名，类结束统一回收应用。默认主键断言针对当前 QA 的默认配置（id、主键、自动生成）。

从 [快速冒烟](testcases/main_flow/quick_smoke.py) 复制单功能用例，跨模块流程参考 [应用生命周期](testcases/main_flow/test_app_lifecycle.py)。快速冒烟文件有意不以 `test_` 开头，需显式指定路径，避免常规回归重复创建应用。**不要用 `-m smoke` 代替指定路径**：旧任务仍会选中完整发布流程。

- **前置与清理**：`opened_ide` 通过 `app_fixture` 准备 Vue3 PC 应用，进入 IDE 并记录问题数。仅需登录页面时用 `authenticated_page`，不创建应用。每条用例独立页面，同一类共享应用和登录上下文，不依赖其他用例执行顺序。需要空白应用时使用独立类或独立测试函数。
- **数据隔离**：可用 `@pytest.mark.parametrize("app_fixture", [{"prefix": "专用前缀"}], indirect=True)` 自定义应用参数。创建前检查重名，清理前核对本次应用名称与 ID，不批量删除同前缀应用。清理异常会使 pytest 报错。
- **用例层**：只写业务步骤和预期，不写定位器、固定等待、环境地址或重试。新用例用 `smoke` 标记快速冒烟，`e2e` 标记完整链路。现有主流程兼容原有 `smoke` 筛选，仍包含 DEV 和 PROD 发布。
- **业务校验**：简单预期直接在用例中 `assert`，跨场景复用的预期放在 [testcases/checks.py](testcases/checks.py)，以 `assert_` 开头。实体使用 `exists()`、`get_field_text()`、`is_removed()` 读取状态。`assert_no_issue_increase` 比较总数，不能发现等量替换的问题。
- **服务层**：负责编排操作、校验前置参数和读取实际结果，不隐式断言业务通过。`check_artifact_reachable()` 返回可达性和探测详情，`inspect_artifact()` 在独立标签页读取响应和页面状态；在 `with` 内完成断言，失败时可保留制品截图。
- **页面层**：定位和交互写在 `pageobjects/`，优先稳定测试标识或语义定位；页面异步状态用 Playwright `expect` 等待。页面变动后只改对应页面对象，不放宽业务预期。

```bash
pytest --env=mock -m e2e          # 离线验证业务编排，不验证真实 UI
pytest tests --env=mock           # 框架自测，含本地 Chromium 静态页面，不连接业务环境
python scripts/lint_locators.py  # 定位和等待规则检查
ruff check pageobjects testservices testcases
ruff format --check pageobjects testservices testcases
```

## 运行产物和 CI 接入

每次执行在 `report/run_<日期>_<时间>_<批次号>/` 下创建独立目录，启动日志会打印路径。同次 xdist 的所有 worker 共享批次号。默认不清理历史批次，按团队保留策略归档或清理已结束的批次。不要将包含业务数据的报告、截图或登录态提交到仓库。

| 批次内相对路径 | 内容 |
| --- | --- |
| `allure-results/` | 默认 Allure 原始结果；显式 `--alluredir` 仍有效 |
| `summary/summary_master.json` | 当前批次的最终汇总；`cases` 按完整 pytest nodeid 索引，包含尝试次数及耗时 |
| `summary/summary_gw*.json` | xdist 的 worker 分片，已计入 master，不要二次累加 |
| `logs/autotest_<worker>.log` | 独立日志 |
| `screenshots/`、`traces/`、`diagnostics/` | 失败现场，按 nodeid、尝试次数、阶段和 worker 区分 |

旧 CI 如果固定读取 `report/allure_report`，可暂时显式传 `--alluredir=report/allure_report`，并由 CI 隔离任务工作区。自定义汇总请改为读取**该批次**的 `summary/summary_master.json`，不要把多个历史批次或 master 和分片相加。旧的空开关 `--stability_check` 已移除。

## 框架层关键设计

- **登录态复用**：`ensure_authenticated` 先带 state 打开应用中心校验，失败再登录；`filelock` 保证多 worker 只登录一次；`certification/` 下的状态文件和锁按环境、平台地址、账号、租户（`tenant_id` / `tenant`，如配置）隔离。旧的按环境命名的状态文件不再使用；登录验证成功后才原子写入新状态。平台的 `Authorization` / `refreshtoken` 存在 localStorage，context 创建晚了、只能事后注入 state 时会同时写入 cookie + localStorage。登录只对环境类异常（超时、Playwright 异常）重试，账号密码错误直接失败（`LoginError`）
- **异常处理原则**：pageobjects 只把「超时」当成条件分支（捕获 `PlaywrightTimeoutError`），其他异常抛出；`get_issue_count` 这类参与断言的读取不允许吞异常返回默认值；用例主体通过但 teardown 失败在汇总里记为「清理异常」，不计入通过
- **失败现场**：`FailureHandler` 挂在 BrowserContext 上，popup/多页面都能覆盖；trace 按用例分 chunk，通过的用例自动丢弃
- **rerun 感知**：等待 pytest 的全部尝试和清理结束后只结算一次。`AssertionError` 默认不重试，仍记录为失败；重试通过记为 `flaky_passed`，主体通过但清理失败记为 `error`。跳过单独统计，不上报。开启 `--is_record` 时只上报最终结果。环境 YAML 的 `report_modules` 可按目录覆盖模块名
- **重试分层**：用例级用 `pytest-rerunfailures`（整条重跑，代价高）；步骤级用 `utils/retry_utils.retry_until_success`（只重试单个动作、失败后刷新页面），`BasePage.goto` 的加载重试也复用它，两处共用同一套「只重试超时/加载异常」的判定
- **配置预检**：配置文件缺失、字段缺失、账号为空、`--is_record` 缺 AK/SK 都在启动阶段给出明确提示并退出
- **显式等待**：页面层等待访问信息、导入提示等 UI 状态；列表刷新等待匹配关键字的接口响应和实际列表渲染，接口异常不视为列表为空
- **内部集成可选**：lctp 结果上报（`--is_record` + 环境变量）、popo 通知（`utils/notification_utils.py`）默认关闭，不影响主流程
- **应用清理不阻塞用例**：删除接口由服务端同步清理、5~14 分钟才返回。默认 teardown 通过 `AppApi` 异步发起删除并确认服务端已受理（status=DELETING，约 10 秒）后即返回；服务端在后台删完。删除状态不明时报告清理异常，不再切换 UI 重复删除。`--strict-cleanup` 对未删除的应用走 UI 并等待真正删完，已在清理中的应用只轮询
- **残留处理**：异常中断的历史应用由负责人核实后手动处理，后续任务不会自动删除。
- **第三方请求屏蔽**：`config/<env>.yaml` 的 `blocked_hosts` 配置的域名（如七鱼客服长轮询）在 context 级直接 abort，减少网络抖动、加快 networkidle
- **发布后制品可达性**：`DeploymentService.check_artifact_reachable` 在 DEV / PROD 发布后用 `page.request` 探测访问地址（共享登录态、带重试），不可达即用例失败，探测详情作为附件
- **IDE 版本自检**：`goto_design_url(..., expected_version=env_config.ide_version)` 会读取「关于 IDE」并与配置比对（只比 major.minor），不一致只告警，提示维护配置
- **等待时长配置化**：删除等待 / 受理确认 / 制品探测等超时集中在 `config/<env>.yaml` 的 `timeouts:`，见 `config/example.yaml`

## 环境适配说明（测试环境实测）

主流程已在示例测试环境真实跑通（单次约 10~15 分钟，其中 DEV / PROD 发布各约 3 分钟）。适配过程中发现的环境特点，框架已做兼容：

| 环境现象 | 框架处理 |
| --- | --- |
| 测试环境 IDE 实际为 4.5（配置里写的是 4.1.0），「创建应用」多了一层「创建可视化应用」菜单 | `DashboardPage.click_create_app` 自动识别新旧菜单 |
| IDE 4.5 没有「权限」tab | `AuthService.has_permission_entry()` 读取页面树中的 permissionCenter / 权限中心，断言在用例层 |
| 应用中心搜索框是 u-input 组件（无 placeholder，且不与「创建应用」同 div） | 按 `div[prefix='search'] input` 定位，旧版回退到首个 textbox |
| 创建 / 删除弹窗里的输入框没有 placeholder、aria-label、label[for]，无法按角色或标签定位 | `DashboardPage._form_item` 按标签文本（「应用名称」等）找到包含输入框的最近祖先，再在容器内取 textbox；删除确认框按「请输入应用标识」提示定位 |
| 页面刚出现「我的应用」时列表组件可能尚未挂载，此时回车搜索会被丢弃 | 搜索前先等列表首屏渲染，并以 `listApp?keyword=<name>` 接口响应为刷新信号 |
| 删除接口 `POST /api/v1/lcpapp/delete` 在服务端同步清理资源（已发布应用需先停止 DEV/PROD 环境），实测 5~14 分钟才返回，期间弹窗一直 loading、没有 toast；客户端断开也会继续删完 | 默认 teardown 用 `AppApi.delete_app_async` 异步发起、只确认受理（status=DELETING）；`--strict-cleanup` 时 `AppService.delete_app` 只点一次确定，先等接口返回（默认 10 分钟），超时只轮询应用列表、不重复点击，以应用从列表消失为准 |
| 删除过程中 status 会先变 DELETING，约 5 分钟后可能短暂变为 DELETEFAILED，但最终（约 11 分钟）仍会删除完成；UI 删除与接口删除都观察到了这一现象 | 以应用从列表消失为准，不自动重删历史应用 |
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

## 私有化 / 离线交付（Docker 镜像）

镜像自带全部运行依赖：Python 包 + Chromium 浏览器（`/ms-playwright`）+ 中文字体 + 时区。
客户环境只需要「导入镜像 → 挂载配置 → 运行」，**容器内不下载任何东西**，可完全断网执行。

### 交付物（构建机产出）

```bash
scripts/build_image.sh 1.0.0
```

产出 `dist/`：

| 文件 | 说明 |
| --- | --- |
| `ui-test-core-1.0.0.tar.gz` | 离线镜像包（`docker save` + gzip），客户侧 `docker load` 即可 |
| `ui-test-core-1.0.0.tar.gz.sha256` | 校验和，拷贝介质后先校验再导入 |
| `run_private.sh` | 客户侧运行脚本（挂载配置/产物 + 参数注入） |
| `config.example.yaml` | 客户环境配置模板（填 base_url / 账号密码 / ide_version） |

脚本构建完会自动做一次**断网自检**：`docker run --rm --network none <镜像> pytest --env=mock`，
能通过就说明镜像里没有任何“运行时才去下载”的隐患。

### 客户侧执行步骤

```bash
# 1) 导入镜像（无需联网、无需 PyPI / Docker Hub）
sha256sum -c ui-test-core-1.0.0.tar.gz.sha256   # 可选校验
docker load -i ui-test-core-1.0.0.tar.gz

# 2) 准备客户环境配置（放 <env>.yaml，如 test.yaml）
mkdir -p deploy-config && cp config.example.yaml deploy-config/test.yaml
vi deploy-config/test.yaml                      # base_url / username / password / ide_version

# 3) 运行（配置目录只读挂载，产物写回 ./uitest-result）
./run_private.sh ui-test-core:1.0.0 ./deploy-config --env=test

# 也可以用环境变量覆盖关键参数，不必改 yaml
TEST_BASE_URL=https://customer.example.test TEST_USERNAME=admin TEST_PASSWORD=*** \
    ./run_private.sh ui-test-core:1.0.0 ./deploy-config --env=test

# 多进程 / 追加 pytest 参数
PYTEST_ARGS="-n 2 --dist=loadscope" ./run_private.sh ui-test-core:1.0.0 ./deploy-config --env=test
```

### 镜像内的约定

| 项 | 位置 / 值 | 说明 |
| --- | --- | --- |
| 工程代码 | `/app` | `.dockerignore` 排除了 `.venv` / `.git` / 运行产物 / 真实配置 |
| 依赖 | 镜像内 site-packages | `pip install -r requirements.txt` 在构建期完成 |
| 浏览器 | `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright` | 来自 `mcr.microsoft.com/playwright/python:v1.54.0-noble`，版本与 `playwright==1.54.0` 对齐 |
| 配置目录 | `UI_TEST_CONFIG_DIR`（默认 `/app/config`） | 交付时挂载到 `/etc/uitest` 只读 |
| 产物 | `/app/report` `/app/logs` `/app/output` `/app/screenshots` `/app/traces` `/app/diagnostics` `/app/certification` | `run_private.sh` 全部挂到宿主机 `OUT_DIR`，容器内用户与宿主机 uid/gid 对齐 |
| 入口 | `scripts/docker-entrypoint.sh` | 无参数 → `pytest --env $TEST_ENV $PYTEST_ARGS`；首参是选项 → 自动补 `pytest`；其他命令原样执行 |
| 默认环境 | `TEST_ENV=mock` | 镜像自检用（无凭证、无网络）；真实环境传 `--env=test` |

为什么不用把配置目录整个挂到 `/app/config`：该目录下同时有 `settings.py` 等代码，整体挂载会被宿主目录覆盖，
所以环境配置走 `UI_TEST_CONFIG_DIR` 单独挂载。

### 手动构建 / 不使用脚本

```bash
docker build -t ui-test-core:1.0.0 --build-arg UIAUTOTEST_VERSION=1.0.0 .
docker run --rm --network none ui-test-core:1.0.0 pytest --env=mock     # 断网自检
docker run --rm -v "$PWD/report:/app/report" ui-test-core:1.0.0 --env=mock
```

### 客户不能使用镜像时（离线 wheel 包）

```bash
scripts/build_wheels.sh                     # 在构建机导出 Linux x86_64 / CPython 3.12 的 wheel 到 dist/wheels
# 客户侧（已装 Python 3.12）：
python3.12 -m venv .venv
.venv/bin/pip install --no-index --find-links <wheels 目录> -r requirements.txt
# 浏览器需另外离线拷贝：在有网 Linux x86_64 上执行
#   PLAYWRIGHT_BROWSERS_PATH=./browsers python -m playwright install chromium
# 然后把 browsers/ 目录拷到客户侧，运行时设置 PLAYWRIGHT_BROWSERS_PATH=<browsers 目录>
```

### 镜像体积与瘦身

基础镜像 `mcr.microsoft.com/playwright/python` 自带 Chromium/Firefox/WebKit，镜像约 1.8~2.5G（`tar.gz` 约 800M~1.2G）。
只想保留 Chromium 时可改用 `python:3.12-slim` + `python -m playwright install --with-deps chromium`，
镜像可降到 800M 左右，但需要自行维护系统依赖；交付场景优先选官方镜像（少踩坑）。

## 环境变量

| 变量 | 说明 |
| --- | --- |
| `TEST_USERNAME` / `TEST_PASSWORD` | 覆盖 yaml 中的账号密码 |
| `TEST_BASE_URL` / `TEST_IDE_VERSION` | 覆盖 yaml 中的 base_url / ide_version（私有化交付常用） |
| `UI_TEST_CONFIG_DIR` | 环境配置目录，默认项目内 `config/`；容器内指向挂载目录 `/etc/uitest` |
| `TEST_ENV` / `PYTEST_ARGS` | 容器入口使用：默认环境名与追加的 pytest 参数 |
| `UI_TEST_LOG_LEVEL` | 控制台日志级别，默认 INFO（文件始终 DEBUG） |
| `RESULT_REPORT_AK` / `RESULT_REPORT_SK` / `LCTP_BASE_URL` | lctp 上报凭证与地址（地址不硬编码），配合 `--is_record` |
| `POPO_WEBHOOK_URL` / `POPO_ROBOT_TOKEN` / `POPO_DUTY_API` | popo 通知 / 值班查询（可选） |
