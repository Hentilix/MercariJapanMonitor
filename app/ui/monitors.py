import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime

from nicegui import ui

from app.database import Database, Monitor, split_keywords
from app.monitor_fields import (
    INTERVAL_OPTIONS, monitor_fields_from_form, parse_price, validate_monitor_form,
)
from app.scheduler import MonitorScheduler, ScanStatus

from .confirmation import Confirmation

log = logging.getLogger("gui")

class MonitorFormFields:
    def populate_fields(self, fields: dict) -> None:
        self.name_input.value = fields.get("name", "")
        self.query_input.value = fields.get("keywords", "")
        self.min_input.value = fields.get("min_price")
        self.max_input.value = fields.get("max_price")
        self.exclude_input.value = fields.get("filter_words") or ""
        self.mode_select.value = fields.get("keyword_mode", "AND")
        self.requirement_input.value = fields.get("ai_requirement") or ""
        self.interval_select.value = fields.get("interval_minutes", 30)
        self.email_input.value = fields.get("notification_email") or ""
        self.enabled_switch.value = fields.get("enabled", True)

    def form_fields(self) -> dict:
        return dict(
            name=self.name_input.value or "",
            keywords=self.query_input.value or "",
            min_price=self.min_input.value,
            max_price=self.max_input.value,
            keyword_mode=self.mode_select.value,
            filter_words=self.exclude_input.value or "",
            ai_requirement=self.requirement_input.value or "",
            interval_minutes=self.interval_select.value,
            notification_email=self.email_input.value or "",
            enabled=self.enabled_switch.value,
        )

    def _build_fields(self) -> None:
        with ui.column().classes("form-section"):
            ui.html("搜索条件", tag="h2")
            self.name_input = ui.input("任务名称（必填，必须唯一）").props("outlined dense")
            self.query_input = ui.input(
                "搜索关键词（必填）",
                placeholder="John Coltrane，A Love Supreme，CD",
            ).props('outlined dense stack-label hint="多个关键词用逗号分隔"')
            self.mode_select = ui.select(
                {
                    "AND": "AND（全部关键词都要命中）",
                    "OR": "OR（任一关键词命中即可）",
                },
                label="关键词匹配模式",
                value="AND",
            ).props("outlined dense")
            with ui.element("div").classes("form-grid"):
                self.min_input = ui.number(
                    "最低价格 JPY（可选）", value=None, min=0, precision=0
                ).props("outlined dense")
                self.max_input = ui.number(
                    "最高价格 JPY（可选）", value=None, min=0, precision=0
                ).props("outlined dense")
            self.exclude_input = ui.input(
                "排除关键词",
                placeholder="LP，DVD，Blu-ray",
            ).props('outlined dense stack-label hint="多个关键词用逗号分隔，任一命中即排除"')
            self.requirement_input = ui.textarea(
                "AI 语义要求（可选）",
                placeholder="只保留 CD 格式的正式发行，不要黑胶、DVD、盗版或数字版本。",
            ).props('outlined dense stack-label rows="3" hint="留空时只使用本地规则"')
        with ui.column().classes("form-section"):
            ui.html("扫描与通知", tag="h2")
            self.interval_select = ui.select(
                INTERVAL_OPTIONS, label="扫描间隔", value=30
            ).props("outlined dense")
            self.email_input = ui.input(
                "通知邮箱（可选）",
                placeholder="留空则使用默认收件人",
            ).props('outlined dense stack-label hint="留空时使用默认收件人 SMTP_TO"')
            self.enabled_switch = ui.switch("启用（保存后立即扫描一次）", value=True)


class MonitorsView(MonitorFormFields):
    def __init__(
        self, db: Database, scheduler: MonitorScheduler, on_tasks_changed: Callable[[], None],
    ) -> None:
        self.db = db
        self.scheduler = scheduler
        self.on_tasks_changed = on_tasks_changed
        self.editing_monitor: Monitor | None = None
        self.album_source: tuple[str, int] | None = None
        self.delete_confirmation = Confirmation("删除任务", "确认删除", "negative")
        self._build_form()

    def build(self) -> None:
        with ui.row().classes("page-heading"):
            with ui.column().classes("heading-copy"):
                ui.html("监控任务", tag="h1")
                ui.label("已启用的任务按各自间隔自动扫描").classes("row-meta")
            ui.button("新建任务", icon="add", on_click=lambda: self.open_form()).props("unelevated")
        self.panel = ui.column().classes("results-panel")
        self.refresh()

    def refresh(self) -> None:
        self.panel.clear()
        with self.panel:
            self._render()

    def mail_status_text(self, monitor_id: int) -> str:
        status = self.db.mail_status(monitor_id)
        text = f"待发邮件 {status.pending} 封"
        if status.error and status.next_attempt_at is not None:
            retry_at = datetime.fromtimestamp(status.next_attempt_at).strftime("%Y-%m-%d %H:%M:%S")
            text += f" · 最近失败：{status.error} · 下次重试：{retry_at}"
        return text

    def scan_status_text(self, monitor_id: int) -> str:
        monitor = self.db.get_monitor(monitor_id)
        if monitor is None:
            return ""
        return f"上次扫描 {monitor.last_scan_at or '从未'} · {monitor.last_result or '暂无结果'}"

    def _render(self) -> None:
        monitors = self.db.list_monitors()
        if not monitors:
            with ui.column().classes("empty-state"):
                ui.label("还没有监控任务").classes("empty-title")
                ui.label("新建任务后，就可以按关键词开始监控。")
            return
        for mon in monitors:
            with ui.element("article").classes("task-row"):
                with ui.row().classes("task-heading"):
                    with ui.column().classes("task-copy"):
                        ui.label(mon.name).classes("task-name")
                        interval = INTERVAL_OPTIONS.get(mon.interval_minutes, f"{mon.interval_minutes} 分钟")
                        ui.label(f"{mon.keywords} · {interval}").classes("row-meta")
                    with ui.row().classes("row-actions task-actions"):
                        ui.button("立即扫描", icon="play_arrow", on_click=lambda m=mon: self.scan_now(m.id)) \
                            .props("outline no-caps")
                        ui.switch(
                            "已启用" if mon.enabled else "已停用", value=mon.enabled,
                            on_change=lambda e, m=mon: self.toggle_enabled(m.id, bool(e.value)),
                        ).props('dense aria-label="自动扫描"')
                        ui.button(icon="edit", on_click=lambda m=mon: self.open_form(m.id)) \
                            .props('flat dense aria-label="编辑任务"').tooltip("编辑任务")
                        ui.button(
                            icon="delete", color="negative", on_click=lambda m=mon: self.ask_delete(m),
                        ).props('flat dense aria-label="删除任务"').tooltip("删除任务")
                scan_label = ui.label(self.scan_status_text(mon.id)).classes("row-meta task-status")
                ui.timer(5, lambda label=scan_label, mid=mon.id: label.set_text(self.scan_status_text(mid)))
                status_label = ui.label(self.mail_status_text(mon.id)).classes("row-meta task-status")
                ui.timer(5, lambda label=status_label, mid=mon.id: label.set_text(self.mail_status_text(mid)))
                with ui.expansion("任务详情").classes("task-details"):
                    low = mon.min_price if mon.min_price is not None else "不限"
                    high = mon.max_price if mon.max_price is not None else "不限"
                    ui.label(f"匹配模式 {mon.keyword_mode} · 价格 {low} – {high} JPY")
                    ui.label(f"排除词 {mon.filter_words or '无'}")
                    if mon.ai_requirement:
                        ui.label(f"AI 语义要求 {mon.ai_requirement}")
                    ui.label(f"通知邮箱 {mon.notification_email or '使用默认邮箱（SMTP_TO）'}")

    def _apply_schedule(self, monitor: Monitor) -> None:
        self.scheduler.schedule(monitor)
        if monitor.enabled:
            self.scheduler.request_scan(monitor.id)

    def toggle_enabled(self, monitor_id: int, enabled: bool) -> None:
        self.db.set_monitor_enabled(monitor_id, enabled)
        updated = self.db.get_monitor(monitor_id)
        if updated is not None:
            self._apply_schedule(updated)
            ui.notify(f"任务「{updated.name}」已{'启用' if enabled else '禁用'}")
        else:
            ui.notify("任务已被删除。", type="warning")
        self.refresh()

    async def scan_now(self, monitor_id: int) -> None:
        client = ui.context.client
        if self.db.get_monitor(monitor_id) is None:
            ui.notify("任务已被删除。", type="warning")
            self.refresh()
            return
        if self.scheduler.is_running(monitor_id):
            ui.notify("该任务正在扫描中，请稍候。", type="warning")
            return
        ui.notify("开始扫描…", type="info")
        try:
            outcome = await self.scheduler.run_monitor_now(monitor_id)
        except Exception:
            log.exception("手动扫描失败: Monitor %s", monitor_id)
            if not client.is_deleted:
                with client:
                    ui.notify("扫描失败，请查看日志。", type="negative")
            return
        if client.is_deleted:
            return
        with client:
            if outcome.status is ScanStatus.ALREADY_RUNNING:
                ui.notify("该任务正在扫描中，请稍候。", type="warning")
            elif outcome.status is ScanStatus.STOPPING:
                ui.notify("程序正在停止，无法开始扫描。", type="warning")
            elif outcome.status is ScanStatus.FAILED:
                ui.notify("扫描失败，请查看日志。", type="negative")
            elif outcome.status is ScanStatus.INVALIDATED:
                ui.notify("任务已删除或扫描配置已变更，本次结果已失效。", type="warning")
            elif outcome.status is ScanStatus.COMPLETED:
                ui.notify(
                    f"扫描完成: {outcome.summary}",
                    type="positive", close_button="关闭", multi_line=True,
                )
            self.refresh()
            self.on_tasks_changed()

    def ask_delete(self, monitor: Monitor) -> None:
        self.delete_confirmation.open(
            f"确定删除「{monitor.name}」吗？\n\n"
            "任务配置、商品历史和忽略记录将永久删除。",
            lambda: self._delete(monitor.id),
        )

    def _delete(self, monitor_id: int) -> None:
        if self.db.get_monitor(monitor_id) is None:
            ui.notify("任务已被删除。", type="warning")
        else:
            self.scheduler.remove_monitor(monitor_id)
            self.db.delete_monitor(monitor_id)
            ui.notify("已删除任务。")
        self.refresh()
        self.on_tasks_changed()

    def open_form(self, monitor_id: int | None = None) -> None:
        monitor = self.db.get_monitor(monitor_id) if monitor_id is not None else None
        if monitor_id is not None and monitor is None:
            ui.notify("任务已被删除。", type="warning")
            self.refresh()
            return
        self._show_form(monitor)

    def open_album_form(self, source: tuple[str, int], fields: dict, missing: bool) -> None:
        existing_id = self.db.album_monitor_id(*source)
        if existing_id is not None:
            self.open_form(existing_id)
            return
        self._show_form(None)
        self.album_source = source
        self.populate_fields(fields)
        if missing:
            ui.notify("网易云未提供艺人信息。请补全任务的匹配规则。", type="warning")

    def reload_latest(self) -> None:
        if self.editing_monitor is None:
            return
        monitor = self.db.get_monitor(self.editing_monitor.id)
        if monitor is None:
            self._missing_edit_target()
            return
        self._show_form(monitor)

    def _missing_edit_target(self) -> None:
        self.reload_button.set_visibility(False)
        ui.notify("原任务已删除。草稿已保留，可复制表单内容。", type="warning")

    def _show_form(self, mon: Monitor | None) -> None:
        self.editing_monitor = mon
        self.album_source = None
        self.form_title.set_text("编辑监控任务" if mon else "新建监控任务")
        self.reload_button.set_visibility(False)
        self.populate_fields(vars(mon) if mon else {})
        self.monitor_dialog.open()

    def save(self) -> None:
        raw = self.form_fields()
        error = validate_monitor_form(*(raw[key] for key in (
            "name", "keywords", "min_price", "max_price", "keyword_mode",
        )))
        if error:
            ui.notify(f"保存失败：{error}", type="negative")
            return
        fields = monitor_fields_from_form(**raw)
        snapshot = self.editing_monitor
        try:
            if snapshot is None:
                monitor_id = self.db.create_monitor(**fields, album_source=self.album_source)
                success = "已创建任务"
            else:
                monitor_id = snapshot.id
                if not self.db.update_monitor(monitor_id, **fields, expected=snapshot):
                    if self.db.get_monitor(monitor_id) is None:
                        self._missing_edit_target()
                    else:
                        self.reload_button.set_visibility(True)
                        ui.notify("此任务已在另一页修改。草稿已保留，可载入最新配置。", type="warning")
                    return
                success = "已保存任务"
        except sqlite3.IntegrityError:
            if self.album_source and (existing_id := self.db.album_monitor_id(*self.album_source)) is not None:
                ui.notify("该专辑已使用此模板创建任务，已打开已有任务。", type="warning")
                self.open_form(existing_id)
                return
            log.exception("保存 Monitor 失败（名称冲突）")
            ui.notify("保存失败：已经存在同名任务，请换一个名称。", type="negative")
            return

        self._apply_schedule(self.db.get_monitor(monitor_id))
        self.monitor_dialog.close()
        self.refresh()
        self.on_tasks_changed()
        ui.notify(f"{success}「{fields['name']}」")

    def _build_form(self) -> None:
        with ui.dialog().props('aria-label="监控任务表单"') as self.monitor_dialog, ui.card().classes("form-dialog"):
            self.form_title = ui.label("监控任务").classes("dialog-title")
            with ui.column().classes("form-body"):
                self._build_fields()
                self.reload_button = ui.button(
                    "放弃草稿并载入最新配置", on_click=self.reload_latest,
                ).props("flat")
                self.reload_button.set_visibility(False)
            with ui.row().classes("dialog-actions"):
                ui.button("取消", on_click=self.monitor_dialog.close).props("flat")
                ui.button("保存", on_click=self.save).props("unelevated")
