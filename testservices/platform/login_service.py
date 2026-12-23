"""
登录服务 - 负责登录流程编排
使用 LoginPage PO 进行元素操作
"""
from playwright.sync_api import expect, Page, Error as PlaywrightError

from pageobjects.platform.login_page import LoginPage
from utils.common_request_utils import wait_for_api_response
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

# 登录 API 匹配路径
_LOGIN_API_MATCHER = "/proxy/nuims/gateway/nuims/nuims"


class LoginError(RuntimeError):
    """登录被拒绝（账号密码错误等），重试没有意义，不应触发重试"""


class LoginPageService:
    """登录页面服务 - 负责登录流程编排"""

    MAX_LOGIN_RETRIES = 2

    def __init__(self, page: Page, login_url: str, username: str, password: str):
        self.page = page
        self.logger = logger
        self.login_url = login_url
        self.username = username
        self.password = password
        self.login_page = LoginPage(page)

    def _navigate_to_login(self):
        """导航到登录页（commit 后等待页面渲染）"""
        try:
            self.page.goto(self.login_url, timeout=60000, wait_until="domcontentloaded")
        except Exception:
            # 慢资源阻塞时降级为 commit
            self.page.goto(self.login_url, timeout=60000, wait_until="commit")
        self.page.wait_for_load_state("domcontentloaded", timeout=30000)
        expect(self.page).to_have_title("登录", timeout=30000)

    def _do_login(self):
        """执行单次登录操作"""
        self.login_page.wait_for_login_form()
        self.login_page.fill_account(self.username)
        self.login_page.fill_password(self.password)

        response = wait_for_api_response(
            self.page,
            trigger_action=lambda: self.login_page.click_login(),
            url_matcher=_LOGIN_API_MATCHER,
            timeout=90000,
        )
        self.logger.info(f"登录结果: status={response.status}")

        if response.status == 200:
            self.logger.info("登录成功")
            return True
        else:
            # 仅在失败时读取 body 获取错误信息；
            # 登录成功后页面会导航跳转，此时 response body 可能已被浏览器释放
            try:
                resp_data = response.json()
                reason = resp_data.get("Message", "未知原因")
            except Exception:
                reason = f"HTTP {response.status}"
            self.logger.error(f"登录失败，失败原因为{reason}")
            raise LoginError(f"登录失败，失败原因为{reason}")

    def load_and_authenticate(self):
        """登录流程（含重试）

        只对环境类问题（页面超时、Playwright 异常）重试；
        账号密码错误抛 LoginError 直接失败，避免多打一次错误密码触发风控。
        """
        last_error = None
        for attempt in range(1, self.MAX_LOGIN_RETRIES + 1):
            try:
                self._navigate_to_login()
                self._do_login()
                return
            except (TimeoutError, PlaywrightError) as e:
                last_error = e
                if attempt < self.MAX_LOGIN_RETRIES:
                    self.logger.warning(
                        f"登录尝试 {attempt}/{self.MAX_LOGIN_RETRIES} 失败: {e}，重试中..."
                    )
                else:
                    self.logger.error(
                        f"登录尝试 {attempt}/{self.MAX_LOGIN_RETRIES} 失败: {e}"
                    )

        raise RuntimeError(
            f"登录在 {self.MAX_LOGIN_RETRIES} 次重试后仍然失败"
        ) from last_error

    @staticmethod
    def close_announcement(page: Page):
        """关闭登录后可能出现的公告弹窗（兜底处理，不影响主流程）"""
        try:
            login_page = LoginPage(page)
            if page.get_by_text("公告").count() > 0:
                know_btn = page.get_by_text("知道了", exact=True)
                if know_btn.count() > 0:
                    know_btn.click()
                    logger.debug("已关闭公告弹窗")
                    return True
            return login_page.close_dialog_if_present("text=知道了")
        except Exception:
            logger.debug("关闭公告弹窗时出现异常，忽略")
            return False
