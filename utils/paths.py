"""项目路径、执行批次和身份隔离。"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config.settings import EnvironmentConfig

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("UI_TEST_CONFIG_DIR") or (PROJECT_ROOT / "config"))
REPORT_DIR = PROJECT_ROOT / "report"
LOGS_DIR = PROJECT_ROOT / "logs"
AUTH_DIR = PROJECT_ROOT / "certification"


def create_run_dir() -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    prefix = datetime.now().strftime("run_%Y%m%d_%H%M%S_")
    return Path(tempfile.mkdtemp(prefix=prefix, dir=REPORT_DIR))


def auth_state_file(cfg: EnvironmentConfig) -> Path:
    identity = [cfg.env, cfg.base_url.rstrip("/"), cfg.username, cfg.get("tenant_id", ""), cfg.get("tenant", "")]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:24]
    return AUTH_DIR / f"auth_state_{key}.json"


def auth_lock_file(cfg: EnvironmentConfig) -> Path:
    return auth_state_file(cfg).with_suffix(".lock")


def relpath(path: str | Path) -> str:
    try:
        return Path(path).resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)
