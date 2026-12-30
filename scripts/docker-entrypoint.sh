#!/bin/sh
# 容器入口：把「镜像自检」「客户现场运行」两种用法统一起来
#
# 1) 不带参数：按环境变量执行 pytest --env ${TEST_ENV} ${PYTEST_ARGS}
#      docker run --rm ui-test-core:1.0.0
#      docker run --rm -e TEST_ENV=test -e TEST_BASE_URL=... ui-test-core:1.0.0
# 2) 第一个参数是选项：自动补 pytest，等价于把 pytest 参数直接传给容器
#      docker run --rm ui-test-core:1.0.0 --env=test -k smoke
# 3) 其他可执行命令原样执行
#      docker run --rm -it ui-test-core:1.0.0 sh
set -eu

if [ "${1:-}" = "" ]; then
    set -- pytest --env "${TEST_ENV:-mock}"
    if [ -n "${PYTEST_ARGS:-}" ]; then
        # shellcheck disable=SC2086  # PYTEST_ARGS 允许是多个参数（如 "-n 2 --dist=loadscope"）
        set -- "$@" ${PYTEST_ARGS}
    fi
elif [ "${1#-}" != "$1" ]; then
    set -- pytest "$@"
fi

# 启动信息：交付现场排查用（不打印密码等敏感值）
echo "[entrypoint] version=${UIAUTOTEST_VERSION:-dev} env=${TEST_ENV:-mock} config_dir=${UI_TEST_CONFIG_DIR:-/app/config}" >&2
echo "[entrypoint] user=$(id -un) tz=$(date +%Z) browsers=${PLAYWRIGHT_BROWSERS_PATH:-unset} cmd=$*" >&2

exec "$@"
