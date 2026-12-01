import sqlite3
from unittest.mock import Mock

import pytest

from app.album_tracking import Album, AlbumTracking, DEFAULT_FIELDS, TrackRequest, expand
from app.database import Database


@pytest.fixture
def tracking(tmp_path):
    db = Database(tmp_path / "monitor.db")
    try:
        yield AlbumTracking(db, Mock())
    finally:
        db.close()


def album(artists=None):
    return Album(id="123", title="《青い夜》", artists=artists or [])


def test_default_and_second_template_are_independent(tracking):
    db = tracking.db
    db.save_album_template(None, "限定盘", {
        **DEFAULT_FIELDS, "ai_requirement": "{artists} 的《{album}》限定盘",
    }, False)
    second = tracking.templates()[1]
    payload = TrackRequest(album=album(["第一艺人", "第二艺人"]))

    first_result = tracking.track(payload)
    second_result = tracking.track(payload.model_copy(update={"template_id": second.id}))
    repeated = tracking.track(payload)

    assert db.get_monitor(first_result["id"]).keywords == "《青い夜》，第一艺人，CD"
    monitor = db.get_monitor(second_result["id"])
    assert monitor.name == "《青い夜》（限定盘）"
    assert monitor.ai_requirement == "第一艺人 / 第二艺人 的《《青い夜》》限定盘"
    assert tracking.get_draft(repeated["path"].split("=")[1])[0] == ("123", tracking.templates()[0].id)
    assert tracking.scheduler.request_scan.call_count == 2


def test_edit_and_missing_artist_leave_unsaved_drafts(tracking):
    for payload in (TrackRequest(album=album()), TrackRequest(album=album(["艺人"]), edit=True)):
        result = tracking.track(payload)
        assert result["status"] == "edit"
        assert tracking.get_draft(result["path"].split("=")[1])[2] == (not payload.album.artists)
    assert tracking.db.list_monitors() == []
    tracking.scheduler.request_scan.assert_not_called()


def test_duplicate_source_rolls_back_insert_and_deleting_monitor_frees_source(tracking):
    db = tracking.db
    source = ("123", tracking.templates()[0].id)
    monitor = db.create_monitor(name="原任务", keywords="CD", album_source=source)
    with pytest.raises(sqlite3.IntegrityError):
        db.create_monitor(name="竞争任务", keywords="CD", album_source=source)
    assert [item.name for item in db.list_monitors()] == ["原任务"]
    db.delete_monitor(monitor)
    assert db.album_monitor_id(*source) is None
    assert tracking.track(TrackRequest(album=album(["乐队"])))["status"] == "created"


def test_templates_and_token_persist_on_legacy_database(tmp_path):
    path = tmp_path / "monitor.db"
    db = Database(path)
    old_id = db.create_monitor(name="已有任务", keywords="CD")
    db.close()
    with sqlite3.connect(path) as old:
        for table in ("album_templates", "album_monitors", "album_integration"):
            old.execute(f"DROP TABLE {table}")

    db = Database(path)
    tracking = AlbumTracking(db, Mock())
    db.save_album_template(None, "另一个模板", DEFAULT_FIELDS, True)
    tracking.db.album_token("test-token")
    db.close()

    db = Database(path)
    try:
        assert db.get_monitor(old_id).name == "已有任务"
        assert db.album_token() == "test-token"
        assert [t.label for t in AlbumTracking(db, Mock()).templates() if t.is_default] == ["另一个模板"]
    finally:
        db.close()


def test_placeholder_values_are_substituted_once():
    fields, missing = expand({**DEFAULT_FIELDS, "ai_requirement": "{{CD}} {album}"}, album(["{artists}"]))
    assert fields["keywords"] == "《青い夜》，{artists}，CD"
    assert fields["ai_requirement"] == "{CD} 《青い夜》"
    assert not missing
    with pytest.raises(ValueError):
        expand({**DEFAULT_FIELDS, "name": "{album.title}"}, album())
