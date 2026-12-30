"""共享一个空白应用，各场景使用不同实体，可单独运行。"""

import pytest

from testservices.ide.entity_service import EntityService
from utils.decorator_utils import case_decorator, class_decorator


@class_decorator(parent_suite="CodeWave IDE", suite="数据", sub_suite="实体管理")
@pytest.mark.parametrize("app_fixture", [{"prefix": "uient"}], indirect=True)
class TestEntity:
    @case_decorator(title="新建实体默认包含自动生成的 id 主键", owner="demo_owner", mark=["test", "p0", "regression"])
    def test_create_entity(self, entity_service: EntityService) -> None:
        entity_service.create("Employee")
        assert entity_service.exists("Employee"), "实体树未显示 Employee"

        field = entity_service.get_field_text("Employee", "id")
        assert "主键" in field, f"Employee.id 应为主键，实际：{field}"
        assert "自动生成" in field, f"Employee.id 应自动生成，实际：{field}"

    @case_decorator(title="删除指定实体不影响其他实体", owner="demo_owner", mark=["test", "p0", "regression"])
    def test_delete_entity(self, entity_service: EntityService) -> None:
        entity_service.create("Department")
        assert entity_service.exists("Department"), "未创建保留实体 Department"
        entity_service.create("Position")
        assert entity_service.exists("Position"), "未创建待删除实体 Position"

        entity_service.delete("Position")
        assert entity_service.is_removed("Position"), "已删除实体 Position 仍在树中"
        assert entity_service.exists("Department"), "保留实体 Department 未显示"
