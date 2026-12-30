#!/usr/bin/env bash
# 可选：导出离线 wheel 包
#
# 适用场景：客户环境既不能拉取 PyPI，也不接受交付镜像，只能自己 pip install。
# 在有网的构建机上运行；下载时用的平台与 Dockerfile 基础镜像一致（Linux x86_64 / CPython 3.12）。
#
# 用法：scripts/build_wheels.sh [输出目录，默认 dist/wheels]
# 客户侧安装：pip install --no-index --find-links <wheels 目录> -r requirements.txt
set -euo pipefail
cd "$(dirname "$0")/.."

OUT_DIR="${1:-dist/wheels}"
mkdir -p "${OUT_DIR}"
OUT_ABS="$(cd "${OUT_DIR}" && pwd)"
REQ_ABS="$(pwd)/requirements.txt"

docker run --rm \
    -v "${REQ_ABS}:/tmp/requirements.txt:ro" \
    -v "${OUT_ABS}:/wheels" \
    mcr.microsoft.com/playwright/python:v1.54.0-noble \
    bash -c "python -m pip download -r /tmp/requirements.txt -d /wheels --only-binary=:all: \
        || python -m pip download -r /tmp/requirements.txt -d /wheels"

echo "==> wheel 包已导出：${OUT_ABS}（$(ls -1 "${OUT_ABS}" | wc -l | tr -d ' ') 个文件）"
echo "    客户侧安装：pip install --no-index --find-links <wheels 目录> -r requirements.txt"
