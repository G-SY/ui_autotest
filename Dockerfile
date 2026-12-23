# Playwright 官方 Python 镜像，版本与 requirements.txt 中的 playwright 保持一致
FROM mcr.microsoft.com/playwright/python:v1.54.0-noble

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# 先装依赖，利用 Docker 层缓存；只安装 Chromium
COPY requirements.txt .
RUN pip install -r requirements.txt \
    && python -m playwright install chromium --with-deps

COPY . /app

# 默认跑离线 mock 环境（无需真实凭证）；CI 跑真实环境时用 -e TEST_ENV=test 覆盖
ENV TEST_ENV=mock
ENV PYTEST_ARGS=""

VOLUME ["/app/config", "/app/report", "/app/logs", "/app/screenshots", "/app/traces"]

CMD pytest --env $TEST_ENV $PYTEST_ARGS
