#!/usr/bin/env bash
# 构建私有化交付镜像，并导出离线包（镜像 tar.gz + 校验和 + 客户侧运行脚本 + 配置模板）
#
# 用法：
#   scripts/build_image.sh [版本号]
#
# 可选环境变量：
#   IMAGE=ui-test-core      镜像名
#   PLATFORM=linux/amd64    目标平台（按客户机器架构选；Apple Silicon 上构建 amd64 可跨架构）
#   OUT_DIR=dist            离线包输出目录
#   SKIP_SELFCHECK=1        跳过「--network none 断网自检」
#   SKIP_SAVE=1             只构建 + 自检，不导出 tar.gz
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE="${IMAGE:-ui-test-core}"
VERSION="${1:-$(git describe --tags --always --dirty 2>/dev/null || date +%Y%m%d%H%M)}"
PLATFORM="${PLATFORM:-linux/amd64}"
OUT_DIR="${OUT_DIR:-dist}"

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1"
    else
        shasum -a 256 "$1"
    fi
}

echo "==> [1/4] 构建镜像 ${IMAGE}:${VERSION}（platform=${PLATFORM}）"
docker build \
    --platform "${PLATFORM}" \
    --build-arg UIAUTOTEST_VERSION="${VERSION}" \
    -t "${IMAGE}:${VERSION}" \
    -t "${IMAGE}:latest" \
    .

if [ "${SKIP_SELFCHECK:-0}" != "1" ]; then
    echo "==> [2/4] 断网自检：docker run --rm --network none ${IMAGE}:${VERSION} pytest --env=mock"
    docker run --rm --network none "${IMAGE}:${VERSION}" pytest --env=mock
else
    echo "==> [2/4] SKIP_SELFCHECK=1，跳过断网自检"
fi

if [ "${SKIP_SAVE:-0}" = "1" ]; then
    echo "==> [3/4][4/4] SKIP_SAVE=1，跳过导出"
    exit 0
fi

echo "==> [3/4] 导出离线包到 ${OUT_DIR}/"
mkdir -p "${OUT_DIR}"
TAR="${OUT_DIR}/${IMAGE}-${VERSION}.tar.gz"
docker save "${IMAGE}:${VERSION}" | gzip > "${TAR}"

# 校验和：客户现场拷贝介质后先校验，避免 tar 包损坏导致 load 失败
( cd "${OUT_DIR}" && sha256_of "$(basename "${TAR}")" > "$(basename "${TAR}").sha256" )

# 客户侧只需要三样东西：镜像包 + 运行脚本 + 配置模板
cp scripts/run_private.sh "${OUT_DIR}/run_private.sh"
cp config/example.yaml "${OUT_DIR}/config.example.yaml"
chmod +x "${OUT_DIR}/run_private.sh"

echo "==> [4/4] 完成"
echo "    镜像包：${TAR}（$(du -h "${TAR}" | cut -f1)）"
echo "    校验和：${TAR}.sha256"
echo "    交付物：${OUT_DIR}/（镜像包 + run_private.sh + config.example.yaml）"
