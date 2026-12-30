#!/usr/bin/env bash
# 客户侧（离线 / 私有化环境）运行 UI 自动化
#
# 用法：
#   ./run_private.sh <镜像:tag> <配置目录> [pytest 参数...]
#
# 例：
#   ./run_private.sh ui-test-core:1.0.0 ./deploy-config --env=test
#   TEST_USERNAME=admin TEST_PASSWORD=xxx TEST_BASE_URL=https://customer.example.test \
#       ./run_private.sh ui-test-core:1.0.0 ./deploy-config --env=test -k smoke
#   PYTEST_ARGS="-n 2 --dist=loadscope" ./run_private.sh ui-test-core:1.0.0 ./deploy-config
#
# 说明：
# - 配置目录里放 <env>.yaml（如 test.yaml），只读挂载到容器 /etc/uitest，通过 UI_TEST_CONFIG_DIR 指定
# - 产物统一写到 OUT_DIR（默认 ./uitest-result），容器内用户与宿主机 uid/gid 对齐，避免挂载目录写不进去
# - 容器内不下载任何东西：Python 依赖 + Chromium 已内置在镜像里
set -euo pipefail

if [ "$#" -lt 2 ]; then
    echo "用法: run_private.sh <镜像:tag> <配置目录> [pytest 参数...]" >&2
    exit 1
fi
IMAGE="$1"
CONFIG_DIR="$2"
shift 2

if [ ! -d "${CONFIG_DIR}" ]; then
    echo "配置目录不存在: ${CONFIG_DIR}" >&2
    exit 1
fi
CONFIG_ABS="$(cd "${CONFIG_DIR}" && pwd)"

OUT_DIR="${OUT_DIR:-$PWD/uitest-result}"
mkdir -p "${OUT_DIR}"/{report,logs,output,screenshots,traces,diagnostics,certification}

# 容器内以宿主机当前用户运行（镜像默认用户是 uid=10000 的 tester，写挂载目录会权限不足）
USER_OPT=(--user "$(id -u):$(id -g)")

ENV_OPTS=(
    -e "UI_TEST_CONFIG_DIR=/etc/uitest"
    -e "TEST_ENV=${TEST_ENV:-test}"
    -e "PLAYWRIGHT_BROWSERS_PATH=/ms-playwright"
    -e "HOME=/tmp"
    -e "PYTHONDONTWRITEBYTECODE=1"
    -e "PYTEST_ADDOPTS=-o cache_dir=/tmp/pytest_cache"
)
# 以下变量有值才透传（空值会被 settings 忽略，但仍避免传出空串）
for name in TEST_USERNAME TEST_PASSWORD TEST_BASE_URL TEST_IDE_VERSION PYTEST_ARGS; do
    value="${!name:-}"
    if [ -n "${value}" ]; then
        ENV_OPTS+=(-e "${name}=${value}")
    fi
done

echo "==> 运行 ${IMAGE}（配置：${CONFIG_ABS}，产物：${OUT_DIR}）"
exec docker run --rm \
    --shm-size=2g \
    "${USER_OPT[@]}" \
    -v "${CONFIG_ABS}:/etc/uitest:ro" \
    -v "${OUT_DIR}/report:/app/report" \
    -v "${OUT_DIR}/logs:/app/logs" \
    -v "${OUT_DIR}/output:/app/output" \
    -v "${OUT_DIR}/screenshots:/app/screenshots" \
    -v "${OUT_DIR}/traces:/app/traces" \
    -v "${OUT_DIR}/diagnostics:/app/diagnostics" \
    -v "${OUT_DIR}/certification:/app/certification" \
    "${ENV_OPTS[@]}" \
    "${IMAGE}" "$@"
