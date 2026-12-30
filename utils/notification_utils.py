"""
popo 通知 / 值班查询（可选，公司内部集成）

默认不在主流程中调用。需要的团队在 pytest_sessionfinish 中按需接入。
配置全部通过环境变量：POPO_WEBHOOK_URL、POPO_ROBOT_TOKEN、POPO_DUTY_API
"""

import os

import requests

from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


class NotificationUtils:
    @staticmethod
    def send_failure_notification(title: str, content: str) -> bool:
        webhook = os.environ.get("POPO_WEBHOOK_URL")
        if not webhook:
            logger.debug("未配置 POPO_WEBHOOK_URL，跳过通知")
            return False
        try:
            resp = requests.post(webhook, json={"title": title, "content": content}, timeout=10)
            ok = resp.status_code == 200
            (logger.info if ok else logger.warning)(f"popo 通知 {'已发送' if ok else '失败'}: {resp.status_code}")
            return ok
        except Exception as e:
            logger.warning(f"popo 通知异常: {e}")
            return False

    @staticmethod
    def get_on_duty(module: str = "codewave") -> str:
        """查询当前值班人，失败返回空串"""
        api = os.environ.get("POPO_DUTY_API")
        token = os.environ.get("POPO_ROBOT_TOKEN")
        if not api or not token:
            return ""
        try:
            resp = requests.get(api, params={"module": module}, headers={"Authorization": token}, timeout=10)
            data = resp.json()
            return str(data.get("data", {}).get("dutyUser", ""))
        except Exception as e:
            logger.warning(f"查询值班人失败: {e}")
            return ""
