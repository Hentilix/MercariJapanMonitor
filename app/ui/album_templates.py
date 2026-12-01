"""Settings for the NetEase desktop plugin and its monitor presets."""

import secrets
import sqlite3

from nicegui import ui

from app.album_tracking import Album, DEFAULT_FIELDS, expand, validated_fields

from .confirmation import Confirmation
from .monitors import MonitorFormFields

EXAMPLE = Album(id="1", title="A Love Supreme", artists=["John Coltrane"])


class AlbumTemplatesView(MonitorFormFields):
    def __init__(self, tracking):
        self.tracking = tracking
        self.template_id = None
        self.confirmation = Confirmation("删除模板", "确认删除", "negative")
        with ui.dialog().props('aria-label="专辑追踪模板"') as self.dialog, ui.card().classes("form-dialog"):
            ui.label("专辑追踪模板").classes("dialog-title")
            with ui.column().classes("form-body"):
                with ui.column().classes("form-section"):
                    ui.label("将配对凭据粘贴到网易云专辑页的插件设置。").classes("row-meta")
                    self.token = ui.input("配对凭据", password=True, password_toggle_button=True).props("outlined dense readonly")
                    with ui.row():
                        ui.button("生成凭据", on_click=self.generate_token).props("flat")
                        ui.button("复制凭据", on_click=self.copy_token).props("flat")
                with ui.column().classes("form-section"):
                    self.selection = ui.select({}, label="选择模板", on_change=self.load).props("outlined dense")
                    with ui.row():
                        ui.button("新建", on_click=self.new).props("flat")
                        ui.button("复制模板", on_click=self.duplicate).props("flat")
                        ui.button("删除", on_click=self.confirm_delete).props("flat")
                    self.label = ui.input("模板名称").props("outlined dense")
                    self.default = ui.checkbox("设为默认模板")
                    ui.label("可在任务名称、关键词、排除词和 AI 要求中使用 {album}、{artist}、{artists}。").classes("row-meta")
                self._build_fields()
                with ui.column().classes("form-section"):
                    ui.button("预览展开结果", on_click=self.preview).props("outline")
                    self.preview_label = ui.label().classes("row-meta whitespace-pre-wrap")
            with ui.row().classes("dialog-actions"):
                ui.button("关闭", on_click=self.dialog.close).props("flat")
                ui.button("保存模板", on_click=self.save).props("unelevated")

    def open(self):
        self.token.value = self.tracking.db.album_token() or ""
        self.reload()
        self.dialog.open()

    def reload(self, selected=None):
        templates = self.tracking.templates()
        self.selection.set_options(
            {t.id: t.label + ("（默认）" if t.is_default else "") for t in templates},
            value=selected or next(t.id for t in templates if t.is_default),
        )
        self.load()

    def load(self):
        template = next((t for t in self.tracking.templates() if t.id == self.selection.value), None)
        if template:
            self.template_id = template.id
            self.label.value = template.label
            self.default.value = template.is_default
            self.populate_fields(template.fields)
            self.preview_label.set_text("")

    def new(self):
        self.selection.value = None
        self.template_id = None
        self.label.value = ""
        self.default.value = False
        self.populate_fields(DEFAULT_FIELDS)
        self.preview_label.set_text("")

    def duplicate(self):
        self.selection.value = None
        self.template_id = None
        self.label.value = (self.label.value or "") + " 副本"
        self.default.value = False

    def preview(self):
        try:
            fields, _ = expand(self.form_fields(), EXAMPLE)
        except ValueError as exc:
            self.preview_label.set_text(str(exc))
            return
        self.preview_label.set_text(
            f"任务名：{fields['name']}\n关键词：{fields['keywords']}\n"
            f"排除词：{fields['filter_words']}\nAI 要求：{fields['ai_requirement']}"
        )

    def save(self):
        label = (self.label.value or "").strip()
        fields = self.form_fields()
        try:
            if not label or len(label) > 100:
                raise ValueError("请填写 1 至 100 字的模板名称。")
            validated_fields(expand(fields, EXAMPLE)[0])
            self.tracking.db.save_album_template(self.template_id, label, fields, bool(self.default.value))
        except (ValueError, sqlite3.IntegrityError) as exc:
            ui.notify(str(exc) if isinstance(exc, ValueError) else "已存在同名模板。", type="negative")
            return
        self.reload(next(t.id for t in self.tracking.templates() if t.label == label))
        ui.notify("已保存专辑追踪模板。", type="positive")

    def confirm_delete(self):
        if self.template_id is None:
            return
        template_id = self.template_id
        self.confirmation.open(f"确定删除模板「{self.label.value}」吗？", lambda: self.delete(template_id))

    def delete(self, template_id):
        try:
            self.tracking.db.delete_album_template(template_id)
        except ValueError as exc:
            ui.notify(str(exc), type="warning")
            return
        self.reload()

    def generate_token(self):
        if not self.tracking.db.album_token():
            self.tracking.db.album_token(secrets.token_urlsafe(32))
        self.token.value = self.tracking.db.album_token()

    def copy_token(self):
        if self.token.value:
            ui.clipboard.write(self.token.value)
