"""默认数据源中的实体操作和状态查询。"""

import allure
from playwright.sync_api import Page

from pageobjects.ide.entity_page import EntityPage


class EntityService:
    def __init__(self, page: Page):
        self.entities = EntityPage(page)

    @allure.step("创建实体：{name}")
    def create(self, name: str) -> None:
        self.entities.open_data()
        self.entities.add_entity(name)

    def exists(self, name: str) -> bool:
        return self.entities.node_visible(name)

    @allure.step("读取 {name} 的字段 {field}")
    def get_field_text(self, name: str, field: str) -> str:
        self.entities.open_entity(name)
        return self.entities.field_text(field)

    @allure.step("删除实体：{name}")
    def delete(self, name: str) -> None:
        self.entities.delete_entity(name)

    def is_removed(self, name: str) -> bool:
        return self.entities.node_detached(name)
