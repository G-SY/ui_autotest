"""
IDE 部署服务：预览（开发环境）/ 发布（生产环境）的业务编排

主流程（PC / H5 / 双端应用，AUTO 数据源）：
    切到「数据」tab → 右键 defaultDS 配置数据源并保存 →（有问题则开「错误是否可生成源码、发布」）
    → 切回「页面」tab → 点「预览」/「发布」 → 等待「访问信息」→ 读取制品 URL
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Optional

import allure
from playwright.sync_api import Page

from config.domain import AppType, DbType, DeploymentSpec, DeploymentType, EndType, SwitchType
from config.settings import EnvironmentConfig
from pageobjects.ide.deployment_page import ArtifactPage, DeploymentPage
from testservices.ide.ide_common_service import IDECommonService
from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()


def _validate_ends(selected: tuple[EndType, ...], available: tuple[EndType, ...]) -> None:
    if not selected or len(set(selected)) != len(selected) or not set(selected).issubset(available):
        raise ValueError(f"无效发布端：{selected}，应用当前端：{available}")


@dataclass(frozen=True)
class DeploymentPlan:
    """创建前校验发布参数；实际提交时仍要核对 IDE 当前端。"""

    app_type: AppType
    extra_end: EndType | None
    selected: tuple[EndType, ...] | None
    targets: tuple[DeploymentType, ...]

    @property
    def expected_ends(self) -> tuple[EndType, ...]:
        original = EndType.for_app(self.app_type)
        return original + (self.extra_end,) if self.extra_end else original

    @property
    def ends(self) -> tuple[EndType, ...]:
        # 未指定时以预期的全部端为准，避免运行中丢失某端后静默缩小验证范围。
        return self.expected_ends if self.selected is None else self.selected

    def __post_init__(self):
        if self.extra_end and self.extra_end in EndType.for_app(self.app_type):
            raise ValueError(f"{self.app_type.value} 应用已包含 {self.extra_end.value}，无需重复添加")
        _validate_ends(self.ends, self.expected_ends)
        if not self.targets:
            raise ValueError("发布环境不能为空")


@dataclass(frozen=True)
class ArtifactSnapshot:
    status: int | None
    content_type: str
    visible: bool
    path: str
    title: str


class DeploymentService:
    browser_enabled = True

    def __init__(
        self, page: Page, env_config: Optional[EnvironmentConfig] = None, *, ide: IDECommonService | None = None
    ):
        self.env_config = env_config
        self.page = page
        self.ide = ide or IDECommonService(page)
        self.ide_page = self.ide.ide_page
        self.deploy_page = DeploymentPage(page)

    # ---------- 公共入口 ----------

    def available_ends(self) -> tuple[EndType, ...]:
        return self.ide.available_ends()

    def publish(
        self,
        target: DeploymentType,
        initial_issue_count: Optional[int] = None,
        *,
        ends: tuple[EndType, ...] | None = None,
    ) -> dict:
        """默认发布 IDE 中的全部前端；显式选端必须是当前应用的非空子集。"""
        if not isinstance(target, DeploymentType):
            raise ValueError("发布目标必须明确指定为 DeploymentType.DEV 或 PROD")
        if self.env_config is None:
            raise ValueError("请使用 deployment_service fixture 或传入 env_config")
        available = self.available_ends()
        selected = available if ends is None else tuple(EndType(end) for end in ends)
        _validate_ends(selected, available)
        if initial_issue_count is None:
            initial_issue_count = self.ide.initial_issue_count
        labels = "+".join(end.value.upper() for end in selected)
        with allure.step(f"发布 {labels} 到 {target.value.upper()}"):
            info = self.signal_app_deploy(
                self.env_config.env,
                db_type=DbType.AUTO,
                issue_count=initial_issue_count,
                deployment_type=target,
                selected=selected,
                multi=len(available) > 1,
            )
            logger.info(f"{target.value.upper()} 发布完成，选中端：{labels}")
            info["published_ends"] = selected
            self.close_result_dialog()
            return info

    @property
    def probe_timeout(self) -> int:
        seconds = self.env_config.get("artifact_probe_timeout", 30) if self.env_config else 30
        return int(seconds) * 1000

    @contextmanager
    def inspect_artifact(
        self, info: dict, end: EndType, text: str, path: str, title: str
    ) -> Iterator[ArtifactSnapshot]:
        """在用例断言结束后关闭制品页，失败时仍有机会采集现场。"""
        with ArtifactPage.new_tab(self.page, mobile=end == EndType.H5) as artifact:
            response = artifact.open(info[f"product_{end.value}_url"], self.probe_timeout)
            status = response.status if response else None
            content_type = response.headers.get("content-type", "") if response else ""
            media_type = content_type.split(";", 1)[0].lower().strip()
            visible, actual_path, actual_title = False, "", ""
            if response and response.ok and media_type == "text/html":
                visible, actual_path, actual_title = artifact.read_business_page(text, path, title, self.probe_timeout)
            yield ArtifactSnapshot(status, media_type, visible, actual_path, actual_title)

    def signal_app_deploy(
        self,
        env: str,
        db_type: Optional[DbType] = None,
        issue_count: Optional[int] = None,
        deployment_type: DeploymentType = DeploymentType.DEV,
        db_name: Optional[str] = None,
        deployment_spec: Optional[DeploymentSpec] = None,
        duplicate_num: Optional[str] = None,
        *,
        selected: tuple[EndType, ...] = (EndType.PC,),
        multi: bool = False,
    ) -> dict:
        """兼容原单端入口，返回 {"product_pc_url", "product_h5_url", "user_account", "user_password"}"""
        deployment_type = DeploymentType(deployment_type)
        self._prepare(db_type, db_name, issue_count)
        if deployment_type == DeploymentType.DEV:
            return self._deploy_dev(env, issue_count, selected, multi)
        return self._deploy_prod(issue_count, deployment_spec, duplicate_num, selected, multi)

    # ---------- 部署前置 ----------

    def _prepare(self, db_type: Optional[DbType], db_name: Optional[str], issue_count: Optional[int]):
        logger.info("进入发布流程，切换到「数据」tab")
        self.ide_page.switch_to_tab("数据")
        self.deploy_page.prepare_datasource()
        if db_type is not None:
            self.deploy_page.configure_datasource(db_name if db_type != DbType.AUTO else None)

        if issue_count:
            logger.info(f"当前应用存在 {issue_count} 个问题，开启「错误是否可生成源码、发布」")
            self.ide_page.toggle_preference(" 错误是否可生成源码、发布 ", SwitchType.ON)

        self.ide_page.switch_to_tab("页面")
        self.ide_page.wait_for_preview()

    # ---------- DEV / PROD ----------

    def _deploy_dev(self, env: str, issue_count: Optional[int], selected, multi: bool) -> dict:
        logger.info("开始预览（发布到开发环境）")
        if multi or issue_count:
            self.deploy_page.start_preview()
        if multi:
            self.deploy_page.select_ends(selected)
        self.deploy_page.submit_preview(confirmation=multi or env == "external", warning=bool(issue_count))
        return self.deploy_page.get_deployment_info(selected)

    def _deploy_prod(
        self,
        issue_count: Optional[int],
        deployment_spec: Optional[DeploymentSpec],
        duplicate_num: Optional[str],
        selected,
        multi: bool,
    ) -> dict:
        logger.info("开始发布（发布到生产环境）")
        self.deploy_page.open_release()
        if issue_count:
            self.deploy_page.handle_exception_dialog()
        if multi:
            self.deploy_page.select_ends(selected)
        if deployment_spec is not None:
            self.deploy_page.configure_deployment_spec(deployment_spec)
        if duplicate_num is not None:
            self.deploy_page.fill_duplicate_num(duplicate_num)
        self.deploy_page.confirm_release()
        return self.deploy_page.get_deployment_info(selected)

    # ---------- 发布后校验 ----------

    def check_artifact_reachable(
        self,
        info: dict,
        attempts: int = 6,
        interval: int = 10,
        timeout: int | None = None,
        *,
        end: EndType = EndType.PC,
    ) -> tuple[bool, str]:
        """探测指定端的访问地址是否可访问（HTTP 2xx）

        刚发布时实例可能还在启动，按 interval 秒重试 attempts 次；返回 (是否可达, 详情)，详情用于断言信息和报告附件。
        page.request 与浏览器上下文共享 cookie，无需额外处理登录态。
        """
        url = (info or {}).get(f"product_{end.value}_url")
        if not url:
            return False, f"未生成 {end.value.upper()} 端访问地址"
        if timeout is None:
            timeout = self.probe_timeout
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

    def close_result_dialog(self) -> "DeploymentService":
        """关闭发布结果弹窗，并折叠底部发布面板，便于后续操作"""
        self.deploy_page.close_result()
        return self
