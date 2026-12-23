"""
项目路径的唯一来源。

所有模块（日志、截图、trace、诊断、登录态）都从这里取绝对路径，
不再依赖「从哪个目录启动 pytest」。
"""
from __future__ import annotations

import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"

OUTPUT_DIR = PROJECT_ROOT / "output"
SUMMARY_DIR = OUTPUT_DIR / "summary"
LOGS_DIR = PROJECT_ROOT / "logs"

SCREENSHOTS_DIR = PROJECT_ROOT / "screenshots"
TRACES_DIR = PROJECT_ROOT / "traces"
DIAGNOSTICS_DIR = PROJECT_ROOT / "diagnostics"
AUTH_DIR = PROJECT_ROOT / "certification"

# 每次 session 开始时清空的产物目录
ARTIFACT_DIRS = (OUTPUT_DIR, SCREENSHOTS_DIR, TRACES_DIR, DIAGNOSTICS_DIR)


def auth_state_file(env: str) -> Path:
    """登录态文件按环境隔离，避免切换环境时互相覆盖"""
    return AUTH_DIR / f"auth_state_{env}.json"


def auth_lock_file(env: str) -> Path:
    return AUTH_DIR / f".auth_{env}.lock"


def ensure_dirs(*dirs: Path) -> None:
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)


def clean_artifacts() -> int:
    """清空上一次运行留下的产物目录，返回清理的目录数"""
    removed = 0
    for d in ARTIFACT_DIRS:
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
        d.mkdir(parents=True, exist_ok=True)
    return removed


def relpath(path) -> str:
    """转为相对项目根目录的 posix 路径，用于报告/上报"""
    try:
        return Path(path).resolve().relative_to(PROJECT_ROOT).as_posix()
    except Exception:
        return str(path)
