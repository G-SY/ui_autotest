"""用例/用例类装饰器：一次声明同时落到 Allure 报告和 pytest marker

    @class_decorator(parent_suite="CodeWave 主流程", suite="应用生命周期")
    class TestAppLifecycle:
        @case_decorator(title="创建 → 导入权限 → 发布", owner="demo_owner", mark=["test", "smoke", "p0"], reruns=1)
        def test_xxx(self): ...
"""
import functools

import allure
import pytest

from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

_SEVERITY = {
    "blocker": allure.severity_level.BLOCKER,
    "critical": allure.severity_level.CRITICAL,
    "normal": allure.severity_level.NORMAL,
    "minor": allure.severity_level.MINOR,
    "trivial": allure.severity_level.TRIVIAL,
}
# 装饰器允许直接透传的 allure 标签
_ALLURE_LABELS = ("epic", "feature", "tag", "issue", "link", "testcase")


def _apply_marks(item, marks):
    for m in marks or []:
        item = getattr(pytest.mark, m)(item)
    return item


def case_decorator(
        title: str,
        *,
        story: str | None = None,
        description: str | None = None,
        severity: str = "normal",
        owner: str | None = None,
        mark: str | list | None = None,
        reruns: int | None = None,
        reruns_delay: int = 1,
        allure_step: bool = True,
        **allure_labels,
):
    """测试方法装饰器。

    - title/description/severity → Allure + pytest marker（owner、description 供报告统计使用）
    - mark → pytest marker 列表，如 ["test", "smoke", "p0", "core_cases"]
    - reruns → 等价于 @pytest.mark.flaky(reruns=..., reruns_delay=...)；
      受 pytest.ini 的 --rerun-except 约束，AssertionError（业务断言失败）不会被重试
    - 其余关键字（epic/feature/tag/issue/link/testcase）透传给 allure
    """
    marks = [mark] if isinstance(mark, str) else list(mark or [])
    if reruns:
        marks.append(pytest.mark.flaky(reruns=reruns, reruns_delay=reruns_delay))

    def decorator(func):
        @allure.title(title)
        @allure.story(story or title)
        @allure.description(description or title)
        @allure.severity(_SEVERITY.get(severity, severity))
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            if allure_step:
                with allure.step(title):
                    return func(*args, **kwargs)
            return func(*args, **kwargs)

        item = pytest.mark.owner(owner)(wrapper) if owner else wrapper
        item = pytest.mark.description(description or title)(item)
        for name, value in allure_labels.items():
            if name in _ALLURE_LABELS and value is not None:
                item = getattr(allure, name)(value)(item)
        return _apply_marks(item, marks)

    return decorator


def class_decorator(
        *,
        parent_suite: str | None = None,
        suite: str | None = None,
        sub_suite: str | None = None,
        owner: str | None = None,
        mark: str | list | None = None,
        usefixtures: str | list | None = None,
):
    """测试类装饰器：Allure 的 suite 层级 + 类级 marker"""

    def decorator(cls):
        if parent_suite:
            cls = allure.parent_suite(parent_suite)(cls)
        if suite:
            cls = allure.suite(suite)(cls)
        if sub_suite:
            cls = allure.sub_suite(sub_suite)(cls)
        if owner:
            cls = pytest.mark.owner(owner)(cls)
        if usefixtures:
            fixtures = [usefixtures] if isinstance(usefixtures, str) else list(usefixtures)
            cls = pytest.mark.usefixtures(*fixtures)(cls)
        return _apply_marks(cls, [mark] if isinstance(mark, str) else list(mark or []))

    return decorator
