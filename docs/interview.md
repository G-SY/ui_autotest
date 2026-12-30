# ui_test_core 面试文档

> 用途：面试时讲清「这个 UI 自动化项目的架构与实现」。所有结论都能在仓库里找到对应代码，
> 文末有代码索引表，被追问细节时可直接定位。
>
> 适用岗位：测试开发 / 自动化测试 / QA 工程师。

---

## 目录

1. [项目速览](#1-项目速览)
2. [架构设计](#2-架构设计)
3. [核心实现点](#3-核心实现点)
4. [高频追问题库](#4-高频追问题库)
5. [STAR 故事素材](#5-star-故事素材)
6. [不足与改进](#6-不足与改进)
7. [代码索引](#7-代码索引)
8. [表达检查清单](#8-表达检查清单)

---

## 1. 项目速览

### 1.1 30 秒版本

> 这是一个面向低代码平台的 UI 自动化框架，技术栈是 pytest + Playwright。
> 主流程是一条应用全生命周期：登录态复用 → 创建应用 → 进入 IDE → 导入权限模块 →
> 发布到开发/生产环境 → 校验制品可达 → 校验 IDE 问题数 → 自动删除应用。
> 我做了四层分层、三层重试模型、失败现场自动采集、xdist 多进程下的结果聚合，
> 以及一套离线 mock 和私有化 Docker 交付方案，可以在无网络、无凭证的环境下自检和交付。

### 1.2 2 分钟版本（讲"为什么"，不背功能清单）

> 做这个项目的出发点是：被测平台不是"点几下页面"那么简单。
> 一条主流程要 10 分钟以上，中间有子页面、有异步接口、有服务端 5~14 分钟才返回的删除接口，
> 而且流程本身是破坏性的——会创建并发布应用。
>
> 我的设计原则是四条：
> 1. 用例层只写业务断言；
> 2. 稳定性（等待、重试、隔离）和可观测性（失败现场）是框架要解决的问题，不该让每条用例自己写；
> 3. 环境差异（真实 / mock / 私有化）用配置和依赖注入隔离；
> 4. 失败信息必须一次给全，不用复现。
>
> 所以分了四层：pageobjects 只做定位和操作，testservices 做业务编排，testcases 只做断言和流程，
> utils 提供重试 / 登录态 / 失败现场 / 统计 / 日志。用例层只保留一条主流程，
> 其它能力全部沉到基础设施——这也是它能做成"可离线交付"的原因。

### 1.3 技术栈

| 维度 | 选型 | 一句话理由 |
| --- | --- | --- |
| 运行底座 | Python 3.10+ / pytest 8.4 | hook 机制强，能改造报告与重试行为 |
| 浏览器 | Playwright 1.54（sync API） | 自动等待、trace viewer、`expect_response`、`storage_state` |
| 报告 | Allure（allure-pytest 2.15） | 步骤、附件、severity、按 owner 统计 |
| 并行 | pytest-xdist 3.8 | 多进程；`--dist=loadscope` 让 class 不被拆开 |
| 用例级重试 | pytest-rerunfailures 15.1 | 只重试环境类失败，断言失败不重试 |
| 步骤级重试 | 自研 `retry_until_success` | 只重试单个动作，避免整条用例重跑 |
| 其它 | filelock / PyYAML / pydantic / requests | 登录态串行、配置、数据结构、接口与上报 |
| 工程化 | Docker + `lint_locators.py` | 离线交付、规范静态检查 |

### 1.4 可以直接引用的数字

| 数字 | 含义 |
| --- | --- |
| 4 层架构 | testcases / testservices / pageobjects / utils |
| 3 层重试 | 用例级 / 步骤级 / 信号级 |
| 3 级 fixture 作用域 | session 浏览器 / class context+应用 / function page |
| 约 4200 行 Python | 框架 + 一条主流程（不含依赖） |
| 5~14 分钟 | 服务端删除接口的同步清理耗时（决定了异步删除策略） |
| 0.01s | mock 模式跑通整条主流程（无浏览器、无网络、无凭证） |
| 0 ERROR / 7 WARNING | 定位器规范静态检查结果 |

> 注意：以上只写真实测过或代码里写死的数字，不要编造"效率提升 X%"。

---

## 2. 架构设计

### 2.1 分层与依赖方向

```
testcases/            用例层：只做断言和业务流程编排（不写定位器、不写等待）
   └─ main_flow/test_app_lifecycle.py     唯一主流程用例
testservices/         服务层：业务编排（创建应用 / 导入权限 / 发布 / 探测制品）
   ├─ platform/  login_service, app_service, app_api
   └─ ide/       ide_common_service, auth_service, deployment_service
pageobjects/          页面层：定位器 + 原子操作，只做动作不做断言
   ├─ base_page.py（goto / 等待 / 关闭弹窗）
   ├─ platform/  login_page, dashboard_page
   └─ ide/       ide_page, auth_page, deployment_page
utils/                基础设施：配置、日志、登录态、重试、失败现场、结果统计、上报
mocks/                离线替身：MockBrowserContext / MockPlatform / Mock*Service
config/               settings.py + <env>.yaml（example.yaml / mock.yaml 可提交）
```

依赖方向严格单向：`testcases → testservices → pageobjects → utils`，下层绝不依赖上层。

### 2.2 每层职责与禁止事项

| 层 | 只做 | 不做 |
| --- | --- | --- |
| testcases | 声明流程、写断言、附加关键信息 | 不写定位器、不写等待、不写重试 |
| testservices | 业务步骤编排、调用页面层、接口辅助 | 不写断言（只返回结果给用例判断） |
| pageobjects | 定位器、原子操作、基础等待 | 不做业务判断、不写 assert |
| utils | 稳定性与可观测性能力 | 不含业务语义 |

`pageobjects/base_page.py` 文件头明确写了"断言不放在这一层"——这是团队的硬约定。

### 2.3 为什么是四层，而不是 Page Object + 用例两层

1. **可读性**：用例层只剩断言，读用例就能看懂在验什么；改定位器只动 pageobjects，改业务步骤只动 testservices。
2. **可替换性**：mock 模式替换的是**服务层**（fixture 工厂），用例层零改动。两层结构里替身只能替换 pageobject，会和真实页面动作纠缠。
3. **复用性**：创建应用、发布、探测制品等步骤会被多条用例组合，必须放在服务层。
4. **失败定位清晰**：动作失败（页面层/服务层）和业务不符合预期（断言）分开，不会混在一起。

---

## 3. 核心实现点

> 每个点按「问题 → 方案 → 代码位置 → 面试怎么答」组织。

### 3.1 fixture 三级作用域

**问题**：浏览器、登录态、被测应用、页面，分别该用多大作用域？

**方案**

| 作用域 | fixture | 理由 |
| --- | --- | --- |
| session | `browser`（pytest-playwright） | 一个 session 只启一次浏览器进程 |
| class | `get_context`、`_ensure_auth`、`app_fixture` | 一个 class 一个 context + 一个被测应用；cookie/storage 天然隔离，类内共享登录态 |
| function | `authenticated_page`、`ide_service` 等服务 | 每条用例一个新 page，页面状态不互相污染 |

**加分细节**：浏览器是**延迟解析**的。`get_context` 里用 `request.getfixturevalue("browser")` 而不是直接声明参数，
否则 mock 模式也会触发 pytest-playwright 启动 Chromium。这是 mock 模式能 0.01s 跑完的关键。

**代码**：`conftest.py:67`、`testcases/conftest.py`。

**面试答法**：先讲三级作用域的划分依据（谁贵、谁需要隔离），再讲延迟解析这个坑。

### 3.2 登录态复用与跨进程只登录一次

**问题**：N 个 worker 并行时不能每个都登录（触发风控、浪费 10 秒以上），登录态过期又要能自动重登。

**方案**（`utils/auth_manager.py:98`）

1. **先试后登**：context 若带 `storage_state`，先打开应用中心，用 `validate_selector`（`text=我的应用`）判断是否仍有效。
2. **失效才真登**：执行 `login_fn`，成功后 `context.storage_state(path=...)` 落盘。
3. **并发串行化 + 双检**：首次登录用 `filelock.FileLock`；拿到锁之后**再读一次 state 文件**——可能别的 worker 已经登录好了。
4. **localStorage 注入**：平台把 Authorization / refreshtoken 放在 localStorage 而不是 cookie，
   `storage_state` 不会自动注入，所以先 `page.goto(origin)` 再 `evaluate` 写回（`_seed_local_storage`）。
5. **按环境隔离**：`auth_state_<env>.json`，切环境不互相覆盖。

**面试答法**：强调"双检锁"和"对被测系统鉴权机制的理解"，不要只说"用了 storage_state"。

### 3.3 三层重试模型 + 断言不重试

**问题**：UI 测试天然不稳定，但盲目重试会把真缺陷洗成"飘绿"。

**方案**：代价递增，能用轻的就不上升。

| 层 | 手段 | 适用 | 代码 |
| --- | --- | --- | --- |
| 用例级 | `@case_decorator(reruns=1)` → `pytest.mark.flaky` | 环境级偶发（登录、网络） | `utils/decorator_utils.py` |
| 步骤级 | `retry_until_success(page, func, max_retries=3, on_retry=...)` | 单步加载超时、popup 未就绪 | `utils/retry_utils.py:27` |
| 信号级 | `wait_for_api_response` 包装 `page.expect_response` | 异步接口，等信号而不是 sleep | `utils/common_request_utils.py` |

**三个关键决策**

1. `pytest.ini` 配 `--rerun-except AssertionError`：断言失败说明业务真的不对，重试只会掩盖缺陷；
   只重试环境类异常（超时 / PlaywrightError）。原则是"重试是稳定性工具，不是掩盖缺陷工具"。
2. 步骤级只重试 `DEFAULT_RETRIABLE_EXCEPTIONS`（PlaywrightTimeoutError / PlaywrightError / TimeoutError），
   `AssertionError`、`RuntimeError` 立刻抛出；`on_retry` 默认 `page.reload()`，
   因为 IDE 页面加载超时后停在半成品状态，不刷新直接重试基本必败。
3. 一条主流程 10 分钟，一次 popup 超时若靠用例级重试要整条重跑（还包含创建应用、发布这种昂贵操作），
   所以能步骤级解决的不上升。

**追问预备**：rerunfailures 的中间失败在 `pytest_runtest_makereport` 阶段 `outcome` 仍是 `failed`，
到 `pytest_runtest_protocol` 结束后才改成 `rerun`。因此统计用 `item.execution_count <= reruns`
识别中间失败（`utils/pytest_hooks.py:126`），只采集现场、不计数、不上报，最终通过计为 `flaky_passed`。
这是"读过第三方插件源码"级别的加分点。

### 3.4 失败现场一次采集完整

**问题**：UI 失败往往无法复现，"再跑一次就好了"等于没解决。

**方案**（`utils/failure_handler.py:189`）：handler 挂在 **BrowserContext 级**（context 里开的任何 page/popup 都覆盖），
失败时按顺序采集并全部挂到 Allure：

1. 导出该用例的 **trace chunk**（`start_chunk` 开始，通过则丢弃，失败则导出 zip，可用 `playwright show-trace` 回放 DOM 快照与网络）
2. **对所有打开页面截图**（最多 3 个，full_page）——IDE 场景出错的不一定是最后一个页面
3. attach **异常信息 + 完整堆栈**
4. 写 **诊断 JSON**：每个 page 的 url/title/可见文本 + 最近 50 条 console error + 最近 30 条失败请求

**工程细节（体现判断力）**

- 去噪：`blocked_hosts` 是框架主动 abort 的第三方请求，不算失败现场；console 里 favicon/sentry/"Failed to load resource" 同样过滤。
- 失败后重开 chunk（`start_chunk(f"{name}-after-failure")`），保证 teardown 和后续用例仍可追踪。
- 附件类型兜底：`getattr(allure.attachment_type, "ZIP", JSON)`，避免 allure 版本差异导致失败处理本身崩掉。
- 文件名做 `_safe_name` + 截断 + 带 worker_id，避免多进程重名与非法字符。

### 3.5 xdist 多进程下的统计、日志与共享资源

**问题**：`-n 2` 之后报告、日志、共享资源会不会互相覆盖？

**方案**

- **统计**：master 不执行用例，所以每个 worker 写 `output/summary/summary_<worker>.json` 分片，
  `pytest_sessionfinish` 时 master 读取全部分片聚合（`utils/pytest_hooks.py`）。
- **日志**：`WorkerLogger` 是**代理 logger**，真正写日志时才解析 `PYTEST_XDIST_WORKER`，
  写 `logs/autotest_<worker>.log`，`RotatingFileHandler`(50MB×10)，`propagate=False` 避免被 pytest live-log 重复输出。
  为什么用代理：模块 import 阶段 worker_id 还没确定。
- **共享资源**：登录态用文件锁；`app_fixture` 是 class 级，每个 class 一个独立应用；
  配合 `--dist=loadscope` 让同一 class 落在同一 worker，避免跨进程争用。

### 3.6 破坏性用例的数据清理

**问题**：用例会创建并发布应用，服务端删除接口又要 5~14 分钟，怎么保证环境不被搞脏、用例又不被拖慢？

**方案**（`testcases/conftest.py:129`）

1. **默认异步**：发起删除后只确认服务端受理（status 变为 `DELETING` 或应用消失）就返回，不等真删完。
2. **`--strict-cleanup`**：要求零残留时走 UI 删除并等待服务端真正完成。
3. **残留自愈**：创建新应用前 `_cleanup_leftovers` 查同前缀残留应用，对 `DELETEFAILED` 或未删除的重新发起删除，
   上次异常退出不会越积越多。
4. **降级兜底**：异步删除失败则退化为"UI 删除 + 等待完成"，最终失败只记录 error 提示人工处理。

**面试答法**：这是一套"先确认受理、再异步清理、下次运行自愈"的策略，比"teardown 死等"或"干脆不清理"都更实际。

### 3.7 配置体系与启动预检

- `config/<env>.yaml` + `--env`；`config/example.yaml` 是模板，真实 yaml 被 `.gitignore` 忽略。
- `config/settings.py` 的 `EnvironmentConfig` 做三件事：
  1. 建立 key → section 索引，**跨 section 同名 key 直接报错**而不是静默取第一个；
  2. 环境变量覆盖（`TEST_USERNAME / TEST_PASSWORD / TEST_BASE_URL / TEST_IDE_VERSION`），密码可由 CI 凭据注入；
  3. `is_mock` 统一判断 mock 模式（`mock: true` 或 `--env=mock`），所有切换点只看这一个属性。
- `utils/framework_precheck.py` 在 `pytest_configure` 阶段预检：文件存在、YAML 合法、必填项齐全、
  凭证非空、上报参数成对；同时清理上次产物。失败直接友好退出，不跑到一半才炸。
- `utils/paths.py` 是所有路径的唯一来源，不依赖"从哪个目录启动 pytest"，并支持 `UI_TEST_CONFIG_DIR` 指向挂载目录。

### 3.8 离线 mock 模式

**问题**：没有环境、没有账号时，框架怎么开发和自检？

**方案**

- `mocks/context.py`：`MockBrowserContext / MockPage`，不启 Chromium、不发请求。
- `mocks/platform.py`：内存版被测平台（登录、应用 CRUD、发布、制品、权限模板、问题数），状态机行为对齐真实平台。
- `mocks/services.py`：与 `testservices` 接口一致的 `Mock*Service`，并复用真实实现里的纯逻辑
  （`AppService.make_app_config` / `database_from_env`），减少漂移。
- 切换点在 `testcases/conftest.py` 的服务工厂：`if env_config.is_mock: return MockXxx(...) else return Xxx(...)`，
  **用例层零改动**。

**要主动讲的边界**：替身替换的是**服务层**而不是 pageobject，
这样既能验证用例编排逻辑，又不会把浏览器行为也假掉（真实环境仍是真浏览器）。

### 3.9 规范脚本化：lint_locators

把 code review 规则写成静态检查：扫描 `pageobjects/`，检查 sleep、裸 `wait_for_timeout`、
不推荐的定位器写法；有 ERROR 时退出码 1，可直接接 CI。当前 0 ERROR / 7 WARNING。
体现"规则自动化，而不是靠人记"。

### 3.10 声明式装饰器

`case_decorator` 一次声明 title / description / severity / owner / mark / reruns，
同时注册 Allure 标签与 pytest marker；`class_decorator` 管 suite 层级。
好处是用例元信息只有一处，上报（读 marker）与报告（Allure）不会不一致。

### 3.11 私有化 / 离线交付

- Dockerfile 基于 `mcr.microsoft.com/playwright/python:v1.54.0-noble`（Chromium 预装在 `/ms-playwright`，
  **tag 与 requirements.txt 的 playwright 版本对齐**），`ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`，
  安装 `fonts-noto-cjk` + `tzdata` + `ca-certificates`。
- **分层顺序按变化频率**：基础镜像 → apt → requirements.txt → 浏览器 → `COPY . .`，
  改代码不重装依赖，缓存命中且无需联网。
- 非 root 用户 `tester`（uid 10000），预建产物目录；`.dockerignore` 排除 `.venv`、运行产物与**真实配置**。
- 交付物：`docker save | gzip` 镜像包 + sha256 + `run_private.sh` + `config.example.yaml`；
  构建脚本内置 `docker run --network none` 断网自检。
- 客户侧：`docker load` → 配置挂到 `/etc/uitest`（`UI_TEST_CONFIG_DIR`，解决 config 目录里代码与 yaml 混放、不能整目录挂载）
  → `--user $(id -u):$(id -g)` 对齐权限 → 产物挂宿主目录 → `--shm-size=2g` 防 Chromium 崩。

---

## 4. 高频追问题库

### 4.1 架构与设计

| 问题 | 答题要点 |
| --- | --- |
| 为什么分四层？ | 用例可读、服务可复用、mock 可替换、动作与断言分离；详见 2.3 |
| 断言为什么只在用例层？ | 断言是验收标准，放用例层才能一眼看出意图；避免把"动作失败"和"业务不符"混淆 |
| 为什么选 Playwright 不用 Selenium？ | 自动等待减少显式等待代码；trace viewer 定位失败强；`storage_state` 原生支持登录态；`expect_response` 等接口信号。代价是 sync API 不能同线程并发，用多进程 xdist 解决 |
| 用例之间如何隔离？ | function 级 page + class 级 context；每 class 一个独立应用；`--dist=loadscope` 保证 class 不被拆到多个 worker |
| 为什么 mock 替换服务层而不是页面层？ | 保留用例编排逻辑的验证价值，又不把浏览器行为假掉；真实环境仍走真浏览器 |
| 怎么保证新用例符合规范？ | lint 脚本 + 装饰器强制 owner/description/severity + `--strict-markers` 让 marker 拼错直接报错 |

### 4.2 稳定性与重试

| 问题 | 答题要点 |
| --- | --- |
| flaky 怎么治理？ | 三层重试 + 断言不重试 + `flaky_passed` 单独统计 + `unstable` marker 标记已知不稳定用例 |
| 重试会不会掩盖 bug？ | 不会：`--rerun-except AssertionError`；步骤级只重试环境类异常；重试过的用例单独计数可见 |
| 自动等待和显式等待的关系？ | 自动等待解决"元素可交互"，解决不了"业务异步流程完成"（发布结果、制品启动）；只在业务语义层显式等待，不写固定 sleep |
| 为什么不用 sleep？ | 固定 sleep 要么慢要么偶发超时；用条件等待（selector / wait_for_function / 接口信号 / 状态轮询） |
| 一条用例 10 分钟，CI 怎么接受？ | 分层重试避免整条重跑；异步删除不等 5~14 分钟；`-n 2 --dist=loadscope`；`--strict-cleanup` 只在需要零残留时开 |
| 怎么区分 flaky 和环境问题？ | 看 `flaky_passed`、trace、console error、失败请求；日志按 worker 分文件 |

### 4.3 并发与 pytest 机制

| 问题 | 答题要点 |
| --- | --- |
| xdist 有哪些坑？ | 共享资源要加锁；摘要分片写、master 聚合；日志按 worker 分文件；`loadscope` 保证 class 同 worker；import 阶段不能做依赖 worker_id 的初始化（所以用代理 logger） |
| 为什么用 fixture 注入服务而不是直接 new？ | 作用域由 pytest 管理、mock/真实切换只在工厂里发生、用例不感知实现 |
| pytest 钩子用过哪些？ | `pytest_addoption`（自定义参数）、`pytest_configure`（预检）、`pytest_collection_modifyitems`（按 owner 筛选）、`pytest_runtest_makereport`（结果采集）、`pytest_sessionfinish`（聚合汇总） |
| rerunfailures 的统计坑？ | 中间失败在 makereport 阶段 outcome 仍是 failed，需用 `execution_count <= reruns` 识别 |

### 4.4 工程化与交付

| 问题 | 答题要点 |
| --- | --- |
| 敏感信息怎么防泄漏？ | 真实 yaml gitignore；`.dockerignore` 排除 `config/*.yaml`；仓库内全部占位化；运行产物不入库；密码支持环境变量注入 |
| 镜像交付的关键坑？ | playwright 包版本与基础镜像 tag 对齐；显式 `PLAYWRIGHT_BROWSERS_PATH`；config 不能整目录挂载；`--user` 对齐权限；`--shm-size`；中文字体与时区 |
| 为什么把依赖层放在 COPY . . 之前？ | Docker 按层缓存，代码变更不应触发 pip 重装；断网时也能靠缓存构建 |
| 客户内网自签证书怎么办？ | 目前未支持，需要加 `ignore_https_errors` 配置或把客户 CA 打进镜像（诚实说明） |
| 怎么调试 CI 上的失败？ | Allure 步骤与附件 → trace 回放 → 诊断 JSON 看 console/网络 → 按 worker 看日志 |

### 4.5 反问面试官（可选）

- 团队目前的自动化主要痛点是稳定性、维护成本，还是环境？
- 用例失败后一般由谁定位、定位耗时大概多少？
- 是否有统一的测试平台 / 报告平台，自动化结果怎么接入？
- 这个岗位更偏框架建设还是业务用例产出？

---

## 5. STAR 故事素材

### 故事一：用例偶发失败但无法复现

- **S**：主流程 10 分钟，偶发在进入 IDE 或发布后失败，重跑就过，问题无法定位。
- **T**：让每一次失败都留下完整证据，减少"再跑一次"。
- **A**：把失败处理器挂到 BrowserContext 级；每条用例开 trace chunk，通过丢弃、失败导出；
  失败时对所有页面截图、采集 console error 与失败请求、写诊断 JSON，全部挂到 Allure；
  同时过滤 blocked_hosts 等噪音，失败后重开 chunk 保证后续可追踪。
- **R**：一次失败即可拿到 trace + 多页截图 + 前端报错 + 网络请求，定位从"反复重跑"变成"看一次报告"。

### 故事二：并行执行时重复登录

- **S**：多进程后每个 worker 都登录一次，既慢又可能触发平台风控。
- **T**：无论几个 worker，一次运行只登录一次，且登录态失效能自动恢复。
- **A**：storage_state 先试后登；首次登录用 filelock 串行化，拿到锁后双检 state 文件；
  发现平台 token 在 localStorage 而非 cookie，补充 localStorage 注入。
- **R**：并行只登录一次，登录态失效自动重登，不影响用例结果。

### 故事三：破坏性用例把测试环境搞脏

- **S**：用例会创建并发布应用，删除接口同步清理要 5~14 分钟，同步等待会拖慢用例，不清理又会积累垃圾应用。
- **T**：既要快，又要最终干净。
- **A**：默认异步删除并确认服务端受理；`--strict-cleanup` 提供零残留模式；
  创建前清理同前缀残留，对 DELETEFAILED 重新发起删除；异步失败降级为 UI 删除。
- **R**：用例时间不受删除耗时影响，残留可在下次运行自愈。

---

## 6. 不足与改进

被问"这个项目还有什么问题"时，按这个清单讲，体现判断力：

| 不足 | 改进方向 |
| --- | --- |
| 用例规模小，只有一条主流程 | 用更多用例验证服务层复用与并行策略；补充异常路径用例 |
| mock 与真实实现可能漂移 | 抽 Protocol/ABC 契约，让替身满足同样接口；CI 增加一条真实环境契约校验 |
| UI 定位器对改版脆弱 | 优先 role/text/testid 定位；集中管理；lint 检查；trace 辅助定位 |
| 报告依赖 Allure CLI（Java） | 交付物内嵌 allure CLI，或增加 pytest-html 自包含报告 |
| 镜像断网自检不启动浏览器 | 构建脚本增加 `chromium.launch()` 冒烟 |
| 内网自签 HTTPS 未支持 | yaml 增加 `ignore_https_errors` 开关，或支持 `--build-arg CA_CERT` |
| 缺少稳定性度量 | 按用例统计成功率/耗时趋势，接上报看板 |
| 校验全部走 UI，较慢 | 能用接口验证的（应用状态、制品接口）先走 API，UI 只验 UI 独有部分 |

---

## 7. 代码索引

| 主题 | 位置 |
| --- | --- |
| 浏览器上下文与 mock 切换 | `conftest.py:67`（`get_context`） |
| 登录态复用与文件锁 | `utils/auth_manager.py:98`（`ensure_authenticated`） |
| 步骤级重试 | `utils/retry_utils.py:27`（`retry_until_success`） |
| 页面导航与等待 | `pageobjects/base_page.py:26`（`goto`） |
| 失败现场采集 | `utils/failure_handler.py:189`（`handle_failure`） |
| 中间失败识别 | `utils/pytest_hooks.py:126` |
| 分片汇总 | `utils/pytest_hooks.py`（`write_summary`） |
| 用例/类装饰器 | `utils/decorator_utils.py` |
| 应用创建与清理 | `testcases/conftest.py:129`（`app_fixture`）、`:98`（`_cleanup_leftovers`）、`:119`（`_delete_async`） |
| 配置加载与覆盖 | `config/settings.py`（`_ENV_OVERRIDES`、`is_mock`） |
| 启动预检 | `utils/framework_precheck.py:18` |
| 路径与产物清理 | `utils/paths.py:45`（`clean_artifacts`） |
| 日志代理 | `utils/logger_util.py`（`WorkerLogger`） |
| 接口信号等待 | `utils/common_request_utils.py:11`（`wait_for_api_response`） |
| 制品可达性探测 | `testservices/ide/deployment_service.py:126` |
| IDE 问题数校验 | `testservices/ide/ide_common_service.py:87`、`pageobjects/ide/ide_page.py:84` |
| 用例主流程 | `testcases/main_flow/test_app_lifecycle.py` |
| 重试/报告配置 | `pytest.ini`（`--rerun-except AssertionError`、`--strict-markers`、`timeout=1800`） |
| 定位器规范检查 | `scripts/lint_locators.py` |
| 交付脚本 | `Dockerfile`、`scripts/build_image.sh`、`scripts/run_private.sh` |

---

## 8. 表达检查清单

- [ ] 30 秒版本能脱稿，且包含"四层 + 三层重试 + 失败现场 + 离线交付"四个关键词
- [ ] 讲架构时先给依赖方向，再讲每层"不做什么"
- [ ] 至少准备 3 个"为什么这么设计"的取舍（断言不重试 / 异步删除 / 服务层可替换）
- [ ] 数字只讲真实测过的，不编造效率提升比例
- [ ] 主动讲 2~3 个不足与改进，不回避
- [ ] 被追问源码细节时能落到具体文件（用第 7 节索引）
- [ ] 准备 1~2 个反问，体现对团队场景的兴趣
