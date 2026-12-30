"""IDE 数据页：默认数据源下的实体树和编辑器。"""

import re

from playwright.sync_api import Locator, expect

from pageobjects.ide.ide_page import IDEPage


class EntityPage(IDEPage):
    @property
    def datasource(self) -> Locator:
        return self.page.locator("#app").get_by_text("defaultDS", exact=True)

    def node(self, name: str) -> Locator:
        return self.page.locator("#app .tree-container").get_by_text(name, exact=True)

    def node_visible(self, name: str) -> bool:
        return self.wait_for_state(self.node(name), "visible")

    def node_detached(self, name: str) -> bool:
        return self.wait_for_state(self.node(name), "detached")

    def field_text(self, field: str) -> str:
        row = self.field_row(field)
        row.wait_for(state="visible", timeout=15000)
        return row.inner_text()

    def open_data(self) -> None:
        self.switch_to_tab("数据")
        expect(self.datasource).to_be_visible(timeout=15000)

    def add_entity(self, name: str) -> None:
        self.datasource.click(button="right")
        self.page.get_by_role("menuitem", name="添加实体", exact=True).click()
        editor = self.page.get_by_role("textbox", name="请输入实体名称", exact=True)
        editor.fill(name)
        editor.press("Enter")
        expect(editor).to_be_hidden()

    def open_entity(self, name: str) -> None:
        self.node(name).click()

    def delete_entity(self, name: str) -> None:
        self.node(name).click(button="right")
        self.page.get_by_role("menuitem", name="删除", exact=True).click()
        dialog = self.page.get_by_role("dialog").filter(has_text=f"确定删除实体“{name}”吗？")
        dialog.get_by_role("button", name=re.compile(r"^删\s*除$")).click()
        expect(dialog).to_be_hidden()

    def field_row(self, field: str) -> Locator:
        return self.page.get_by_role("row").filter(has=self.page.get_by_text(field, exact=True))
