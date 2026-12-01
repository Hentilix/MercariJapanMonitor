"""NiceGUI pages. Each visit constructs its own controls and view state."""

from pathlib import Path

from nicegui import ui

from app.album_tracking import AlbumTracking, register_album_api
from app.database import Database
from app.scheduler import MonitorScheduler

from .album_templates import AlbumTemplatesView
from .history import HistoryView
from .monitors import MonitorsView
from .settings import build_settings


def register_pages(db: Database, scheduler: MonitorScheduler) -> None:
    stylesheet = Path(__file__).with_name("theme.css").read_text(encoding="utf-8")
    tracking = AlbumTracking(db, scheduler)
    register_album_api(tracking)

    @ui.page("/")
    def index(album_draft: str = "") -> None:
        ui.add_css(stylesheet)
        ui.colors(primary="#a84432", positive="#2f6950", negative="#a32e3b", warning="#855617")
        templates = AlbumTemplatesView(tracking)
        settings = build_settings(templates.open)
        with ui.element("header").classes("site-header"):
            with ui.row().classes("site-header-inner"):
                with ui.row().classes("site-brand"):
                    ui.icon("manage_search").classes("brand-mark").props('aria-hidden="true"')
                    ui.label("Mercari Japan Monitor")
                with ui.tabs().classes("site-tabs").props('aria-label="主导航" no-caps') as tabs:
                    products_tab = ui.tab("products", label="匹配商品")
                    tasks_tab = ui.tab("tasks", label="监控任务")
                ui.button("设置", icon="settings", on_click=settings.open).props("flat no-caps")
        with ui.element("main").classes("workspace"):
            history = HistoryView(db)
            monitors = MonitorsView(db, scheduler, history.refresh)
            with ui.tab_panels(tabs, value=products_tab, animated=False).classes("workspace-panels"):
                with ui.tab_panel(products_tab):
                    history.build(monitors.open_form)
                with ui.tab_panel(tasks_tab):
                    monitors.build()
            tabs.on_value_change(
                lambda e: history.refresh() if e.value == "products" else monitors.refresh()
            )
            if album_draft:
                draft = tracking.get_draft(album_draft)
                if draft:
                    tabs.set_value(tasks_tab)
                    monitors.open_album_form(*draft)
                else:
                    ui.notify("专辑追踪表单已过期，请从网易云重新打开。", type="warning")
