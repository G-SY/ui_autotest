"""
应用中心后端接口封装（不走 UI）

用途：
- 查询应用列表 / 状态：GET /api/v1/lcpapp/listApp 带上浏览器上下文的 cookie 即可调用
- 发起删除：POST /api/v1/lcpapp/delete 由服务端同步清理资源（已发布应用要先停止 DEV/PROD 环境），
  实测 5~14 分钟才返回；但请求一旦到达服务端就会一直删完，应用在列表中的 status 会立刻变为 DELETING。
  因此用例清理采用「异步发起 + 秒级确认受理」，不阻塞用例；真正需要确认删干净时用 wait_until_gone()。
"""

import threading
import time
from typing import Callable, Optional

import requests
from playwright.sync_api import BrowserContext

from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

STATUS_DELETING = "DELETING"
STATUS_DELETE_FAILED = "DELETEFAILED"
STATUS_GONE = "GONE"
# 页面把登录态放在 localStorage，请求时由前端拦截器放进请求头；删除流程需要这两个头（只带 cookie 的删除实测会进入 DELETEFAILED）
AUTH_HEADER_KEYS = ("Authorization", "refreshtoken")


class AppApi:
    def __init__(self, context: BrowserContext, base_url: str):
        self.context = context
        self.base_url = base_url.rstrip("/")
        self._threads: list = []

    # ---------- 内部 ----------

    def _cookies(self) -> dict:
        return {c["name"]: c["value"] for c in self.context.cookies()}

    def _auth_headers(self) -> dict:
        """从 context 的 localStorage 取出与页面一致的鉴权头（Authorization / refreshtoken）"""
        headers = {}
        try:
            for origin in self.context.storage_state().get("origins", []):
                for item in origin.get("localStorage", []):
                    if item.get("name") in AUTH_HEADER_KEYS:
                        headers[item["name"]] = item.get("value", "")
        except Exception as e:
            logger.debug(f"读取 localStorage 鉴权头失败，仅使用 cookie: {e}")
        return headers

    def _request_kwargs(self) -> dict:
        return {"cookies": self._cookies(), "headers": self._auth_headers()}

    def _get(self, path: str, params: dict) -> dict:
        resp = requests.get(f"{self.base_url}{path}", params=params, timeout=30, **self._request_kwargs())
        resp.raise_for_status()
        return resp.json()

    # ---------- 查询 ----------

    def list_apps(self, keyword: str = "", size: int = 100) -> list:
        """按关键字查询应用列表，返回 rows（含 name / appId / status / ideVersion 等字段）"""
        body = self._get(
            "/api/v1/lcpapp/listApp", {"page": 0, "size": size, "keyword": keyword, "sort": "updatedTime,desc"}
        )
        result = body.get("result") or {}
        if body.get("success") is False or not isinstance(result, dict):
            raise RuntimeError("查询应用列表失败：接口返回异常")
        rows = result.get("rows")
        if rows is None and result.get("count") == 0:
            return []
        if not isinstance(rows, list):
            raise RuntimeError("查询应用列表失败：未返回有效的 result.rows，无法判断应用是否存在")
        return rows

    def find_app(self, name: str) -> Optional[dict]:
        return next((row for row in self.list_apps(name) if row.get("name") == name), None)

    def app_status(self, name: str) -> str:
        """应用状态；已从列表消失返回 GONE"""
        row = self.find_app(name)
        return STATUS_GONE if row is None else str(row.get("status") or "")

    def wait_until(
        self, name: str, predicate: Callable[[str], bool], timeout: float = 30, interval: float = 3
    ) -> Optional[str]:
        """轮询应用状态直到满足条件，返回状态；超时返回 None"""
        deadline = time.time() + timeout
        while True:
            status = self.app_status(name)
            if predicate(status):
                return status
            if time.time() >= deadline:
                return None
            time.sleep(interval)  # lint: allow time-sleep —— 轮询接口状态，不是等待页面

    # ---------- 删除 ----------

    def delete_app_async(self, app_id: str, app_name: str = "") -> None:
        """异步发起删除：在守护线程里发送请求，不阻塞用例

        请求会一直挂到服务端清理完成（或进程退出），服务端不依赖客户端保持连接。
        """
        url = f"{self.base_url}/api/v1/lcpapp/delete"
        kwargs = self._request_kwargs()  # context 只能在主线程访问，先在这里取好
        label = app_name or app_id

        def _post():
            try:
                resp = requests.post(url, params={"lcpAppId": app_id}, timeout=1800, **kwargs)
                logger.info(f"删除接口返回：{label} HTTP {resp.status_code}")
            except Exception as e:  # 进程退出时请求会被中断，服务端仍会继续删除
                logger.debug(f"删除请求结束：{label}: {type(e).__name__}: {e}")

        thread = threading.Thread(target=_post, name=f"delete-{label}", daemon=True)
        thread.start()
        self._threads.append(thread)

    def delete_app(self, app_id: str, app_name: str = "", timeout: float = 900) -> Optional[requests.Response]:
        """同步删除（阻塞直到服务端返回），用于必须确认删除结果的场景"""
        try:
            resp = requests.post(
                f"{self.base_url}/api/v1/lcpapp/delete",
                params={"lcpAppId": app_id},
                timeout=timeout,
                **self._request_kwargs(),
            )
            logger.info(f"删除接口返回：{app_name or app_id} HTTP {resp.status_code}")
            return resp
        except requests.RequestException as e:
            logger.warning(f"删除接口请求异常：{app_name or app_id}: {e}")
            return None

    def join_delete_threads(self, timeout: float = 0) -> None:
        """可选：退出前给异步删除线程最多 timeout 秒等接口返回（默认不等待）"""
        deadline = time.time() + timeout
        for thread in self._threads:
            remaining = max(0.0, deadline - time.time())
            thread.join(remaining)
