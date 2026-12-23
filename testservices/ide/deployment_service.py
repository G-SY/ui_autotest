"""
IDE 部署服务：预览（开发环境）/ 发布（生产环境）的业务编排

主流程（单端 PC 应用，AUTO 数据源）：
    切到「数据」tab → 右键 defaultDS 配置数据源并保存 →（有问题则开「错误是否可生成源码、发布」）
    → 切回「页面」tab → 点「预览」/「发布」 → 等待「访问信息」→ 读取制品 URL
"""
import time
from typing import Optional

from playwright.sync_api import Page, expect

from pageobjects.ide.deployment_page import DeploymentPage
from pageobjects.ide.ide_page import IDEPage
from utils.enum_utils import DbType, DeploymentSpec, DeploymentType, SwitchType
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


class DeploymentService:
    def __init__(self, page: Page):
        self.page = page
        self.ide_page = IDEPage(page)
        self.deploy_page = DeploymentPage(page)

    # ---------- 公共入口 ----------

    def signal_app_deploy(
            self,
            env: str,
            db_type: Optional[DbType] = None,
            issue_count: Optional[int] = None,
            deployment_type: DeploymentType = DeploymentType.DEV,
            db_name: Optional[str] = None,
            deployment_spec: Optional[DeploymentSpec] = None,
            duplicate_num: Optional[str] = None,
    ) -> dict:
        """单端应用部署，返回 {"product_pc_url", "product_h5_url", "user_account", "user_password"}"""
        self._prepare(db_type, db_name, issue_count)
        if deployment_type == DeploymentType.DEV:
            return self._deploy_dev(env, issue_count)
        return self._deploy_prod(issue_count, deployment_spec, duplicate_num)

    # ---------- 部署前置 ----------

    def _prepare(self, db_type: Optional[DbType], db_name: Optional[str], issue_count: Optional[int]):
        logger.info("进入发布流程，切换到「数据」tab")
        self.ide_page.switch_to_tab("数据")
        default_ds = self.page.locator("#app").get_by_text("defaultDS", exact=True)
        expect(default_ds).to_be_visible(timeout=15000)

        clear_btn = self.page.locator('i[class*="el-input__clear"]')
        if clear_btn.count() > 0:
            clear_btn.first.click()

        self._configure_datasource(db_type, db_name)

        if issue_count:
            logger.info(f"当前应用存在 {issue_count} 个问题，开启「错误是否可生成源码、发布」")
            self.ide_page.toggle_preference(" 错误是否可生成源码、发布 ", SwitchType.ON)

        self.ide_page.switch_to_tab("页面")
        expect(self.ide_page.preview_button).to_be_visible(timeout=15000)

    def _configure_datasource(self, db_type: Optional[DbType], db_name: Optional[str]):
        """右键 defaultDS → 配置数据源 → 保存（AUTO 模式也要走一遍初始化数据源）"""
        if db_type is None:
            return
        default_ds = self.page.locator("#app").get_by_text("defaultDS", exact=True)
        default_ds.click(button="right")
        expect(self.page.get_by_role("menuitem", name="配置数据源")).to_be_visible(timeout=10000)
        self.page.get_by_role("menuitem", name="配置数据源").click()

        save_button = self.page.get_by_role("button", name="保 存", exact=True)
        expect(save_button).to_be_visible(timeout=10000)

        if db_type != DbType.AUTO and db_name:
            logger.info(f"选择手动配置开发环境数据库：{db_name}")
            self.page.get_by_label("开发环境数据库").locator("label").filter(has_text="手动配置").locator("span").nth(1).click()
            choice = self.page.get_by_label("开发环境数据库连接").locator("..").locator(
                "//div[contains(@class,'el-select__selected-item')]"
            ).inner_text()
            if choice == "请选择":
                self.page.get_by_role("group", name="开发环境数据库连接与名称").get_by_role("img").click()
            else:
                self.page.get_by_label("配置数据源").get_by_text(choice).click()
            self.page.get_by_role("option", name=db_name).click()

        save_button.click()
        logger.info("数据源配置完成")

    # ---------- DEV / PROD ----------

    def _deploy_dev(self, env: str, issue_count: Optional[int]) -> dict:
        logger.info("开始预览（发布到开发环境）")
        if issue_count:
            self.page.get_by_role("button", name="预览").click()
            if env == "external":
                self.page.get_by_role("button", name="预 览").click()
            self.deploy_page.handle_exception_dialog()
            self.deploy_page.wait_for_deployment("确定")
        else:
            self.deploy_page.wait_for_deployment("预览" if env != "external" else "预 览")
        info = self.deploy_page.get_deployment_info()
        logger.info(f"开发环境发布完成：{info.get('product_pc_url')}")
        return info

    def _deploy_prod(self, issue_count: Optional[int], deployment_spec: Optional[DeploymentSpec],
                     duplicate_num: Optional[str]) -> dict:
        logger.info("开始发布（发布到生产环境）")
        self.page.get_by_role("button", name="发布").click()
        if issue_count:
            self.deploy_page.handle_exception_dialog()
        if deployment_spec is not None:
            self.deploy_page.configure_deployment_spec(deployment_spec)
        if duplicate_num is not None:
            self.deploy_page.fill_duplicate_num(duplicate_num)
        self.deploy_page.wait_for_deployment("发 布")
        info = self.deploy_page.get_deployment_info()
        logger.info(f"生产环境发布完成：{info.get('product_pc_url')}")
        return info

    # ---------- 发布后校验 ----------

    def check_artifact_reachable(self, info: dict, attempts: int = 6, interval: int = 10, timeout: int = 30000) -> tuple:
        """探测发布后的 PC 端访问地址是否可访问（HTTP 2xx）

        刚发布时实例可能还在启动，按 interval 秒重试 attempts 次；返回 (是否可达, 详情)，详情用于断言信息和报告附件。
        page.request 与浏览器上下文共享 cookie，无需额外处理登录态。
        """
        url = (info or {}).get("product_pc_url")
        if not url:
            return False, "未生成 PC 端访问地址"
        detail = ""
        for attempt in range(1, attempts + 1):
            try:
                resp = self.page.request.get(url, timeout=timeout, max_redirects=5)
                if resp.ok:
                    detail = f"HTTP {resp.status}，最终地址 {resp.url}"
                    logger.info(f"制品访问地址可达：{url}（{detail}，第 {attempt} 次探测）")
                    return True, detail
                detail = f"HTTP {resp.status}"
            except Exception as e:
                detail = f"{type(e).__name__}: {str(e).splitlines()[0][:80]}"
            logger.info(f"制品访问地址暂不可达（第 {attempt}/{attempts} 次）：{url} {detail}")
            if attempt < attempts:
                time.sleep(interval)  # lint: allow time-sleep —— HTTP 探测重试间隔，不是等待页面
        logger.error(f"制品访问地址不可达：{url}（{detail}）")
        return False, detail

    # ---------- 弹窗处理 ----------

    def close_result_dialog(self):
        """关闭发布结果弹窗，并折叠底部发布面板，便于后续操作"""
        try:
            if self.deploy_page.access_info_heading.is_visible():
                self.deploy_page.close_popup()
                expect(self.deploy_page.access_info_heading).not_to_be_visible(timeout=5000)
                logger.info("已关闭访问信息弹窗")
        except Exception as e:
            logger.debug(f"关闭访问信息弹窗：{e}")
        try:
            self.deploy_page.fold_public_popup()
        except Exception as e:
            logger.debug(f"折叠底部发布面板：{e}")
        return self
