# A window with a shopping list: a field, a button, the list and the number of items.
from nicegui import ui

items = []


@ui.refreshable
def shown():
    with ui.list():
        for item in items:
            ui.item(item)
    ui.label(f"{len(items)} items")


def add():
    if entry.value:
        items.append(entry.value)
        entry.value = ""
        shown.refresh()


ui.label("Shopping").classes("text-h4")
entry = ui.input("New item").on("keydown.enter", add)
ui.button("Add", on_click=add)
shown()

ui.run(title="Shopping", reload=False)
