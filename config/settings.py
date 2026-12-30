"""
环境配置加载器（config/<env>.yaml）

设计要点：
- 加载时建立 key → section 索引；跨 section 同名 key 直接报错，而不是静默取第一个
- mock 模式由 mock: true（或 --env=mock）开启，见 config/mock.yaml 与 mocks/
- username / password / base_url / ide_version 支持环境变量覆盖（私有化交付常用：
  配置目录只读挂载 + 环境变量传参，见 UI_TEST_CONFIG_DIR）：
    TEST_USERNAME / TEST_PASSWORD / TEST_BASE_URL / TEST_IDE_VERSION
- 文件缺失、YAML 错误、关键字段缺失统一抛 ConfigError，由 framework_precheck 转成友好提示
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from utils.paths import CONFIG_DIR

_MISSING = object()


class ConfigError(Exception):
    """配置错误：文件缺失 / 格式错误 / 字段缺失 / 字段歧义"""


class EnvironmentConfig:
    """单个环境的只读配置对象，支持 cfg.base_url / cfg.get("db_host") / cfg.section("db_config")"""

    _ENV_OVERRIDES = {
        "username": ("TEST_USERNAME", "credentials"),
        "password": ("TEST_PASSWORD", "credentials"),
        "base_url": ("TEST_BASE_URL", ""),
        "ide_version": ("TEST_IDE_VERSION", "platform_url"),
    }
    REQUIRED_KEYS = ("base_url", "login_url", "app_list_url", "ide_version")

    def __init__(self, env: str, config_dir: Path = CONFIG_DIR):
        self.env = env
        self.config_path = Path(config_dir) / f"{env}.yaml"
        self.config: dict = self._load(self.config_path)
        self._index: dict = self._build_index(self.config)

    # ---------- 加载 ----------

    @staticmethod
    def _load(path: Path) -> dict:
        if not path.exists():
            raise ConfigError(f"环境配置文件不存在: {path}（可复制 config/example.yaml 为 {path.name} 后填写）")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ConfigError(f"环境配置 YAML 格式错误: {path} -> {e}") from e
        if not isinstance(data, dict):
            raise ConfigError(f"环境配置顶层必须是 key: value 映射: {path}")
        return data

    @staticmethod
    def _build_index(config: dict) -> dict:
        index: dict = {}
        for key, value in config.items():
            if isinstance(value, dict):
                for sub_key, sub_value in value.items():
                    index.setdefault(sub_key, []).append((key, sub_value))
            else:
                index.setdefault(key, []).append(("", value))
        return index

    # ---------- 读取 ----------

    def get(self, name: str, default: Any = _MISSING, required: bool = False) -> Any:
        override = self._ENV_OVERRIDES.get(name)
        if override:
            env_value = os.environ.get(override[0])
            if env_value:
                return env_value

        entries = self._index.get(name, [])
        if not entries:
            if required:
                raise ConfigError(f"环境 [{self.env}] 缺少配置项 '{name}'（{self.config_path}）")
            if default is _MISSING:
                raise ConfigError(f"配置项 '{name}' 在 {self.config_path.name} 中未找到")
            return default
        if len(entries) > 1:
            sections = ", ".join(section or "<顶层>" for section, _ in entries)
            raise ConfigError(f"配置项 '{name}' 在 {self.config_path.name} 中重复出现于: {sections}，请改名消除歧义")
        return entries[0][1]

    def section(self, name: str) -> dict:
        value = self.config.get(name)
        return value if isinstance(value, dict) else {}

    def report_module(self, module_path: str) -> str:
        defaults = {"testcases/main_flow": "应用主流程"}
        return self.section("report_modules").get(module_path, defaults.get(module_path, module_path))

    def missing_required(self) -> list:
        missing = []
        for key in self.REQUIRED_KEYS:
            try:
                if self.get(key) in (None, ""):
                    missing.append(key)
            except ConfigError:
                missing.append(key)
        return missing

    # ---------- 常用派生属性 ----------

    def url(self, relative_path: str) -> str:
        return self.base_url.rstrip("/") + "/" + str(relative_path).lstrip("/")

    @property
    def is_mock(self) -> bool:
        """mock 模式：不连真实环境、不启动浏览器，走 mocks/ 下的内存模拟"""
        return bool(self.get("mock", False)) or self.env == "mock"

    @property
    def base_url(self) -> str:
        return str(self.get("base_url"))

    @property
    def login_url(self) -> str:
        return str(self.get("login_url"))

    @property
    def app_list_url(self) -> str:
        return str(self.get("app_list_url"))

    @property
    def login_full_url(self) -> str:
        return self.url(self.login_url)

    @property
    def app_list_full_url(self) -> str:
        return self.url(self.app_list_url)

    @property
    def ide_version(self) -> str:
        """归一化为 x.y.z，便于 Version 比较（yaml 里可能写 3.14 或 V4.1.0）"""
        raw = str(self.get("ide_version")).strip().lstrip("Vv")
        parts = raw.split(".")
        while len(parts) < 3:
            parts.append("0")
        return ".".join(parts)

    # ---------- 兼容属性访问 ----------

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        try:
            return self.get(name)
        except ConfigError as e:
            raise AttributeError(str(e)) from None

    def __repr__(self) -> str:
        return f"<EnvironmentConfig env={self.env!r} path={self.config_path}>"
