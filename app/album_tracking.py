"""NetEase album templates and the loopback bridge for the desktop plugin."""

import json
import secrets
import sqlite3
from dataclasses import dataclass
from string import Formatter
from time import monotonic
from typing import Annotated

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from nicegui import app
from pydantic import BaseModel, Field, StringConstraints

from app.monitor_fields import INTERVAL_OPTIONS, monitor_fields_from_form, validate_monitor_form

PREFIX = "/api/album-tracking"
TEXT_FIELDS = ("name", "keywords", "filter_words", "ai_requirement")
PLACEHOLDERS = ("album", "artist", "artists")
DEFAULT_FIELDS = dict(
    name="{album}", keywords="{album}，{artist}，CD", keyword_mode="AND",
    min_price=None, max_price=None, filter_words="", ai_requirement="",
    interval_minutes=30, notification_email="", enabled=True,
)


class Album(BaseModel):
    id: str = Field(pattern=r"^[0-9]{1,24}$")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    artists: list[Annotated[str, StringConstraints(max_length=300)]] = Field(
        default_factory=list, max_length=50,
    )


class TrackRequest(BaseModel):
    album: Album
    template_id: int | None = Field(default=None, gt=0)
    edit: bool = False


@dataclass(frozen=True)
class Template:
    id: int
    label: str
    fields: dict
    is_default: bool


def expand(fields: dict, album: Album) -> tuple[dict, bool]:
    artists = [name.strip() for name in album.artists if name.strip()]
    values = {
        "album": album.title,
        "artist": artists[0] if artists else "",
        "artists": " / ".join(artists),
    }
    expanded = fields.copy()
    missing = False
    formatter = Formatter()
    for field in TEXT_FIELDS:
        parts = []
        for literal, key, spec, conversion in formatter.parse(fields[field]):
            parts.append(literal)
            if key is not None:
                if key not in values or spec or conversion:
                    raise ValueError("只支持 {album}、{artist} 和 {artists} 占位符。")
                missing |= not values[key]
                parts.append(values[key])
        expanded[field] = "".join(parts)
    return expanded, missing


def validated_fields(fields: dict) -> dict:
    error = validate_monitor_form(*(fields[key] for key in (
        "name", "keywords", "min_price", "max_price", "keyword_mode",
    )))
    if error:
        raise ValueError(error)
    if fields["interval_minutes"] not in INTERVAL_OPTIONS:
        raise ValueError("请选择扫描间隔。")
    return monitor_fields_from_form(**fields)


class AlbumTracking:
    def __init__(self, db, scheduler):
        self.db = db
        self.scheduler = scheduler
        self.drafts: dict[str, tuple[float, tuple[str, int], dict, bool]] = {}
        if not db.album_templates():
            db.save_album_template(None, "普通 CD", DEFAULT_FIELDS, True)

    def templates(self) -> list[Template]:
        return [Template(i, label, json.loads(fields), bool(default))
                for i, label, fields, default in self.db.album_templates()]

    def _draft(self, source: tuple[str, int], fields: dict, missing: bool) -> str:
        self._prune_drafts()
        if len(self.drafts) >= 200:
            del self.drafts[next(iter(self.drafts))]
        key = secrets.token_urlsafe(24)
        self.drafts[key] = (monotonic() + 900, source, fields, missing)
        return f"/?album_draft={key}"

    def _prune_drafts(self) -> None:
        now = monotonic()
        self.drafts = {key: draft for key, draft in self.drafts.items() if draft[0] > now}

    def get_draft(self, key: str):
        self._prune_drafts()
        draft = self.drafts.get(key)
        return draft[1:] if draft else None

    def track(self, request: TrackRequest) -> dict:
        template = next((t for t in self.templates()
                         if (t.is_default if request.template_id is None else t.id == request.template_id)), None)
        if template is None:
            raise ValueError("模板已删除，请重新选择。")
        source = (request.album.id, template.id)
        fields, missing = expand(template.fields, request.album)
        suggested_name = fields["name"].strip()
        if self.db.get_monitor_by_name(suggested_name) is not None:
            fields["name"] = f"{suggested_name}（{template.label}）"
        existing = self.db.album_monitor_id(*source)
        if request.edit or existing is not None or missing:
            return {"status": "edit", "path": self._draft(source, fields, missing)}
        try:
            monitor_id = self.db.create_monitor(**validated_fields(fields), album_source=source)
        except (ValueError, sqlite3.IntegrityError):
            return {"status": "edit", "path": self._draft(source, fields, missing)}
        monitor = self.db.get_monitor(monitor_id)
        self.scheduler.schedule(monitor)
        if monitor.enabled:
            self.scheduler.request_scan(monitor_id)
        return {"status": "created", "name": monitor.name, "id": monitor_id}


def register_album_api(tracking: AlbumTracking) -> None:
    def cors(request: Request) -> dict[str, str]:
        origin = request.headers.get("origin")
        if origin not in {"null", "orpheus://orpheus"}:
            return {}
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
            "Access-Control-Allow-Private-Network": "true",
            "Vary": "Origin",
        }

    def authorized(request: Request) -> bool:
        token = tracking.db.album_token()
        return bool(
            token and request.url.hostname == "127.0.0.1"
            and secrets.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {token}".encode())
        )

    @app.options(f"{PREFIX}/{{operation}}")
    async def preflight(request: Request, operation: str):
        return Response(status_code=204, headers=cors(request))

    @app.get(f"{PREFIX}/templates")
    async def templates(request: Request):
        if not authorized(request):
            return JSONResponse({"detail": "请检查插件配对凭据。"}, status_code=401, headers=cors(request))
        return JSONResponse([
            {"id": t.id, "label": t.label, "is_default": t.is_default}
            for t in tracking.templates()
        ], headers=cors(request))

    @app.post(f"{PREFIX}/track")
    async def track(request: Request):
        headers = cors(request)
        if not authorized(request):
            return JSONResponse({"detail": "请检查插件配对凭据。"}, status_code=401, headers=headers)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 32_768:
                return JSONResponse({"detail": "专辑信息过长。"}, status_code=413, headers=headers)
            body.extend(chunk)
        try:
            payload = TrackRequest.model_validate_json(body)
        except ValueError:
            return JSONResponse({"detail": "专辑信息无效。"}, status_code=422, headers=headers)
        try:
            result = tracking.track(payload)
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400, headers=headers)
        return JSONResponse(result, headers=headers)
