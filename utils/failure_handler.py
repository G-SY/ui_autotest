"""
失败处理器（挂在 BrowserContext 级别）

一个 context 内无论开多少 page / popup，失败时都能统一：
截图 → 导出 trace → 生成诊断 JSON → 附加到 Allure。

用法见 conftest.py：
    handler = get_or_create_handler(context, config)
    handler.start_tracing()
    handler.start_chunk(test_name)          # 每条用例开始
    handler.handle_failure(test_name, call) # 失败时
    handler.stop_chunk()                    # 用例通过时丢弃 chunk
    handler.stop_tracing()                  # context 关闭前
"""

import hashlib
import json
import re
from datetime import datetime
from typing import Optional

import allure
from playwright.sync_api import BrowserContext, ConsoleMessage, Page

from utils.logger_util import WorkerLogger
from utils.paths import relpath

logger = WorkerLogger.get_logger()

_zip_type = getattr(allure.attachment_type, "ZIP", allure.attachment_type.JSON)

# context → handler（强引用；context 关闭时由 remove_handler 清理）
_handlers: dict = {}
# 最近创建的 handler：setup 阶段失败时 item.funcargs 里可能还没有 context，用它兜底
_last_handler: Optional["FailureHandler"] = None


def resolve_worker_id(config) -> str:
    """xdist worker 返回 gw0/gw1...，单进程或 master 返回 master"""
    worker_id = (getattr(config, "workerinput", {}) or {}).get("workerid")
    return worker_id or "master"


class FailureHandler:
    def __init__(self, context: BrowserContext, config):
        self.context = context
        self.run_dir = config._run_dir
        self.config = config
        self.worker_id = resolve_worker_id(config)
        self._chunk_active = False
        self._chunk_name = None
        self._console_errors: list = []
        self._failed_requests: list = []
        # 被框架主动屏蔽（context.route abort）的第三方请求不是失败现场，不进诊断
        env_config = getattr(config, "_env_config", None)
        self._blocked_hosts = (
            tuple(str(h) for h in (env_config.get("blocked_hosts", []) or [])) if env_config is not None else ()
        )
        context.on("page", self._attach_page)

    # ---------- 页面事件 ----------

    def _attach_page(self, page: Page) -> None:
        page.on("console", self._on_console)
        page.on("pageerror", lambda exc: self._console_errors.append(f"[pageerror] {exc}"))
        page.on("requestfailed", self._on_request_failed)

    def _on_request_failed(self, req) -> None:
        if self._blocked_hosts and req.failure == "net::ERR_FAILED" and any(h in req.url for h in self._blocked_hosts):
            return
        self._failed_requests.append(f"{req.method} {req.url} -> {req.failure}")

    def _on_console(self, msg: ConsoleMessage) -> None:
        if msg.type == "error":
            text = msg.text
            # 噪音：平台自身的资源/第三方报错不进诊断
            if any(k in text for k in ("favicon", "sentry", "Failed to load resource")):
                return
            self._console_errors.append(text)

    @property
    def pages(self) -> list:
        return [p for p in self.context.pages if not p.is_closed()]

    # ---------- tracing ----------

    def start_tracing(self, **kwargs) -> None:
        kwargs.setdefault("screenshots", True)
        kwargs.setdefault("snapshots", True)
        kwargs.setdefault("sources", False)
        try:
            (self.run_dir / "traces").mkdir(parents=True, exist_ok=True)
            self.context.tracing.start(**kwargs)
        except Exception as e:
            logger.warning(f"启动 tracing 失败: {e}")

    def stop_tracing(self) -> None:
        try:
            if self._chunk_active:
                self.context.tracing.stop_chunk()
                self._chunk_active = False
            self.context.tracing.stop()
        except Exception as e:
            logger.debug(f"停止 tracing: {e}")

    def start_chunk(self, name: str) -> None:
        if self._chunk_active:
            self.stop_chunk()
        self._console_errors.clear()
        self._failed_requests.clear()
        try:
            self.context.tracing.start_chunk(title=name)
            self._chunk_active = True
            self._chunk_name = name
        except Exception as e:
            logger.warning(f"启动 trace chunk 失败: {e}")

    def stop_chunk(self, name: Optional[str] = None) -> None:
        """正常结束丢弃 chunk；传入 name 时导出 trace 文件"""
        if not self._chunk_active:
            return
        self._chunk_active = False
        try:
            if name:
                path = self._artifact_path(self.run_dir / "traces", name, ".zip")
                self.context.tracing.stop_chunk(path=str(path))
                logger.info(f"trace 已导出: {relpath(path)}")
            else:
                self.context.tracing.stop_chunk()
        except Exception as e:
            logger.warning(f"结束 trace chunk 失败: {e}")

    def stop_chunk_on_failure(self, name: str) -> Optional[str]:
        self.stop_chunk(name)
        path = self._artifact_path(self.run_dir / "traces", name, ".zip")
        return str(path) if path.exists() else None

    # ---------- 产物 ----------

    @staticmethod
    def _safe_name(name: str) -> str:
        digest = hashlib.sha256(name.encode()).hexdigest()[:16]
        label = re.sub(r"[^\w\-.]+", "_", name)[-60:]
        return f"{label}_{digest}"

    def _artifact_path(self, folder, name: str, suffix: str):
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{self._safe_name(name)}_{self.worker_id}{suffix}"

    def take_screenshots(self, name: str, max_pages: int = 3) -> list:
        """给所有打开的页面截图（最多 max_pages 个）：IDE 等场景出错的不一定是最后一个页面"""
        pages = self.pages[:max_pages]
        if not pages:
            logger.warning("失败时没有可用页面，跳过截图")
            return []
        paths = []
        for idx, page in enumerate(pages):
            path = self._artifact_path(self.run_dir / "screenshots", name if idx == 0 else f"{name}-page{idx}", ".png")
            try:
                page.screenshot(path=str(path), full_page=True, timeout=15000)
                logger.info(f"失败截图: {relpath(path)}")
                paths.append(str(path))
            except Exception as e:
                logger.warning(f"截图失败（第 {idx} 个页面）: {e}")
        return paths

    def collect_diagnostics(self, name: str) -> Optional[str]:
        pages_info = []
        for idx, page in enumerate(self.context.pages):
            info = {"index": idx, "is_closed": page.is_closed()}
            if not info["is_closed"]:
                try:
                    info["url"] = page.url
                    info["title"] = page.title()
                    info["visible_text"] = page.inner_text("body", timeout=3000)[:1500]
                except Exception as e:
                    info["error"] = str(e)[:200]
            pages_info.append(info)

        data = {
            "worker": self.worker_id,
            "time": datetime.now().isoformat(timespec="seconds"),
            "pages": pages_info,
            "console_errors": self._console_errors[-50:],
            "failed_requests": self._failed_requests[-30:],
        }
        path = self._artifact_path(self.run_dir / "diagnostics", name, ".json")
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return str(path)
        except Exception as e:
            logger.warning(f"写诊断文件失败: {e}")
            return None

    def handle_failure(self, name: str, call=None) -> dict:
        """失败现场采集：trace → 截图 → 异常 → 诊断 JSON，全部附加到 Allure"""
        logger.error(f"[{self.worker_id}] 用例 {name} 失败，采集失败现场")
        artifacts = {}
        artifacts["trace"] = self.stop_chunk_on_failure(name)

        shots = self.take_screenshots(name)
        artifacts["screenshot"] = shots[0] if shots else None
        for idx, shot in enumerate(shots):
            allure.attach.file(
                shot, name="失败截图" if idx == 0 else f"失败截图-页面{idx}", attachment_type=allure.attachment_type.PNG
            )

        if call is not None and getattr(call, "excinfo", None) is not None:
            exc_text = f"{call.excinfo.typename}: {call.excinfo.value}"[:4000]
            allure.attach(exc_text, name="异常信息", attachment_type=allure.attachment_type.TEXT)
            tb = getattr(call.excinfo, "tb", None)
            if tb:
                import traceback

                allure.attach(
                    "".join(traceback.format_tb(tb))[-8000:], name="堆栈", attachment_type=allure.attachment_type.TEXT
                )

        diag = self.collect_diagnostics(name)
        artifacts["diagnostics"] = diag
        if diag:
            allure.attach.file(diag, name="诊断信息", attachment_type=allure.attachment_type.JSON)

        trace_file = artifacts.get("trace")
        if trace_file:
            allure.attach.file(trace_file, name="trace（用 playwright show-trace 查看）", attachment_type=_zip_type)

        if getattr(call, "when", None) != "teardown":
            self.start_chunk(f"{name}-after-failure")
        return artifacts


def get_or_create_handler(context: BrowserContext, config) -> FailureHandler:
    global _last_handler
    handler = _handlers.get(id(context))
    if handler is None:
        handler = FailureHandler(context, config)
        _handlers[id(context)] = handler
        _last_handler = handler
    return handler


def get_handler_for_node(node) -> Optional[FailureHandler]:
    """从用例的 fixture 参数里找到 BrowserContext 对应的 handler（不依赖 fixture 名称）

    setup 阶段失败时 funcargs 里可能还没有 context，此时退回到本进程最近的 handler。
    """
    try:
        for obj in (getattr(node, "funcargs", None) or {}).values():
            if isinstance(obj, BrowserContext):
                handler = _handlers.get(id(obj))
                if handler is not None:
                    return handler
    except Exception as e:  # pragma: no cover - 防御
        logger.debug(f"查找 handler 失败: {e}")
    return _last_handler


def remove_handler(context: BrowserContext) -> None:
    global _last_handler
    handler = _handlers.pop(id(context), None)
    if handler is not None and handler is _last_handler:
        _last_handler = None
