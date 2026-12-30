# syntax=docker/dockerfile:1
#
# 私有化 / 离线交付镜像
#
# 设计目标：镜像自带全部运行依赖（Python 包 + Chromium 浏览器 + 中文字体 + 时区），
# 客户环境只需「导入镜像 + 挂载配置 + 运行」，容器内不再下载任何东西。
#
# 构建（有网构建机）：
#   scripts/build_image.sh 1.0.0
# 手动构建：
#   docker build -t ui-test-core:1.0.0 --build-arg UIAUTOTEST_VERSION=1.0.0 .
# 断网自检（模拟客户无外网环境）：
#   docker run --rm --network none ui-test-core:1.0.0 pytest --env=mock
# 客户侧运行：
#   scripts/run_private.sh ui-test-core:1.0.0 ./deploy-config --env=test

# Playwright 官方镜像：Python 3.12 + Chromium 已预装在 /ms-playwright，
# 镜像 tag 必须与 requirements.txt 的 playwright 版本一致，否则浏览器与驱动协议不兼容
FROM mcr.microsoft.com/playwright/python:v1.54.0-noble

ARG UIAUTOTEST_VERSION=dev
ENV UIAUTOTEST_VERSION=${UIAUTOTEST_VERSION} \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    LANG=C.UTF-8 \
    TZ=Asia/Shanghai \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

LABEL org.opencontainers.image.title="ui-test-core" \
      org.opencontainers.image.version="${UIAUTOTEST_VERSION}" \
      org.opencontainers.image.description="CodeWave UI 自动化：内置 Python 依赖与 Chromium，可离线运行"

WORKDIR /app

# 中文字体（失败截图/页面渲染需要）+ 时区 + CA 证书：只在构建期联网安装，运行期零外部依赖
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk tzdata ca-certificates \
    && ln -snf /usr/share/zoneinfo/${TZ} /etc/localtime && echo ${TZ} > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

# Python 依赖单独一层：只改业务代码时不会触发重装
COPY requirements.txt ./
RUN pip install -r requirements.txt

# 浏览器：官方镜像已预装 Chromium（已存在则跳过下载），这里再断言一次可执行文件存在，
# 把「浏览器没打进镜像」的问题拦在构建期，而不是客户现场
RUN python -m playwright install chromium \
    && python -c "import os; from playwright.sync_api import sync_playwright; p = sync_playwright().start(); exe = p.chromium.executable_path; p.stop(); print('chromium:', exe, os.path.exists(exe)); assert os.path.exists(exe)"

# 工程代码（.dockerignore 已排除 .venv / .git / 真实配置 / 运行产物）
COPY . .

# 非 root 运行；报告 / 日志 / 登录态目录提前建好并授权
RUN useradd --create-home --uid 10000 tester \
    && chmod +x /app/scripts/docker-entrypoint.sh \
    && mkdir -p /app/report /app/logs /app/output /app/screenshots /app/traces /app/diagnostics /app/certification \
    && chown -R tester:tester /app
USER tester

# 默认 mock 环境（无凭证、无网络即可自检）；真实环境用 -e TEST_ENV=test 或命令行覆盖
ENV TEST_ENV=mock \
    PYTEST_ARGS=""

VOLUME ["/app/report", "/app/logs", "/app/certification"]

ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]
