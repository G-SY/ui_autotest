"""
离线 mock 平台：mock 模式下全部共享状态（登录态 / 应用 / 发布 / 制品 / 权限模板 / IDE 问题数）

设计目标：
- 不发起任何真实网络请求、不启动浏览器
- 内存状态按进程隔离（xdist 多 worker 各自一份，互不影响）
- 行为对上层透明：mocks/services.py 提供的类与 testservices 中的真实实现接口一致，
  用例层不感知 mock 与真实环境的差异
"""

import threading
from typing import Optional

from config.domain import EndType
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

STATUS_ACTIVE = "ACTIVE"
STATUS_DELETING = "DELETING"
STATUS_DELETE_FAILED = "DELETEFAILED"


class MockPlatform:
    """内存版被测平台"""

    def __init__(self):
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.authenticated = False
            self.login_count = 0
            self.apps: dict = {}  # appId -> {"appId", "name", "status", "ideVersion"}
            self.deployments: list = []  # 发布记录
            self.artifacts: dict = {}  # 制品地址 -> True（被发布过即可达）
            self.auth_templates: set = set()
            self.issue_count = 0
            self.current_app: Optional[dict] = None
            self._seq = 0

    # ---------- 登录 ----------

    def ensure_authenticated(self, username: str = "") -> None:
        with self._lock:
            self.authenticated = True
            self.login_count += 1
        logger.info(f"[MOCK] 登录成功：{username or 'mock_user'}（第 {self.login_count} 次）")

    # ---------- 应用 ----------

    def create_app(self, app) -> str:
        with self._lock:
            self._seq += 1
            app_id = f"00000000-0000-4000-8000-{self._seq:012d}"
            self.apps[app_id] = {
                "appId": app_id,
                "name": app.app_name,
                "identification": app.app_identification,
                "ends": EndType.for_app(app.app_type),
                "status": STATUS_ACTIVE,
                "ideVersion": "",
            }
            self.current_app = self.apps[app_id]
        logger.info(f"[MOCK] 应用创建成功：{app.app_name} app_id={app_id}")
        return app_id

    def list_apps(self, keyword: str = "", size: int = 100) -> list:
        rows = [dict(row) for row in self.apps.values() if keyword in row["name"]]
        return rows[:size]

    def find_app(self, name: str) -> Optional[dict]:
        return next((dict(row) for row in self.apps.values() if row["name"] == name), None)

    def mark_deleting(self, app_id: str, name: str = "") -> None:
        with self._lock:
            if app_id in self.apps:
                self.apps[app_id]["status"] = STATUS_DELETING
            else:
                row = self.find_app(name) if name else None
                if row:
                    self.apps[row["appId"]]["status"] = STATUS_DELETING
        logger.info(f"[MOCK] 删除请求已受理：{name or app_id}（status={STATUS_DELETING}）")

    def remove_app(self, app_id: str = "", name: str = "") -> None:
        """服务端清理完成：应用从列表消失"""
        with self._lock:
            target = app_id or next((r["appId"] for r in self.apps.values() if r["name"] == name), "")
            self.apps.pop(target, None)
        logger.info(f"[MOCK] 应用已删除：{name or app_id}")

    # ---------- IDE / 权限 ----------

    def import_auth_template(self, template_name: str) -> None:
        self.auth_templates.add(template_name)
        logger.info(f"[MOCK] 已导入权限模板：{template_name}")

    # ---------- 发布 / 制品 ----------

    def deploy(self, app, stage: str, env: str = "", selected=(EndType.PC,)) -> dict:
        identification = getattr(app, "app_identification", None) or "mock-app"
        url = f"http://mock-artifact.local/{env or 'mock'}/{stage}/{identification}"
        info = {
            "product_pc_url": url if EndType.PC in selected else None,
            "product_h5_url": url + "/m" if EndType.H5 in selected else None,
            "user_account": f"MOCKACC-{identification}",
            "user_password": "mock_password",
        }
        with self._lock:
            for end in selected:
                self.artifacts[info[f"product_{end.value}_url"]] = True
            self.deployments.append(
                {"app_id": getattr(app, "app_id", None), "stage": stage, "ends": selected, "url": url}
            )
        logger.info(f"[MOCK] {stage} 发布完成：{url}")
        return info

    def probe_artifact(self, url: str) -> tuple:
        if url and self.artifacts.get(url):
            return True, f"HTTP 200，最终地址 {url}/"
        return False, "HTTP 404"


_platform = MockPlatform()


def get_platform() -> MockPlatform:
    return _platform


def reset_platform() -> None:
    _platform.reset()
