"""T8 and step d: F80, the undo journal on disk (restart, then undo); F81,
Oculiz's trash (Settings size and Empty, the 30-day card with Empty / Not
now and its 7-day wait, never emptied by itself); the picker expires.
Temp trees; the fake clock moves the days."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys

import pytest

from backend.companion import act, profiles, session
from backend.companion.tasks import Store
from backend.companion.terminal import engine, journal, trash
from files_harness import Cards, Host, Turn, approve, make_tree, quiet, reset, script_model, tree_of

from terminal_guard import never_run  # noqa: F401

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

DAY = 86400


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


@pytest.fixture
def clock(monkeypatch):
    """The fake clock: days(n) moves Oculiz's clock n days on (the test switch, with the fake brain)."""
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    monkeypatch.setenv("OCULIZ_TEST_CLOCK", "0")

    def days(n):
        monkeypatch.setenv("OCULIZ_TEST_CLOCK", str(n * DAY))
    return days


def turn_for(text, home, folder):
    t = Turn(text, str(folder))
    t.files_home, t.files_dialect = str(home), "bash"
    return t


def go(t):
    asyncio.run(engine.run(profiles.FILES, t, Host()))
    return t.done()


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    make_tree(h, {"Downloads/a.png": "1", "Downloads/b.png": "2", "Downloads/old.dmg": "3"})
    approve(h / "Downloads")
    return h


def test_journal_on_disk_user_only(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nrm ~/Downloads/old.dmg\n```\ndone"])
    t = turn_for("delete the dmg in downloads", home, home / "Downloads")
    go(t)
    rec = journal.load(t.task.id)
    assert rec and rec["entries"][0]["op"] == "trash"
    p = journal._file(t.task.id)
    if sys.platform != "win32":  # F80; Windows has no owner-only mode bits: the profile's ACL keeps the data dir private
        assert stat.S_IMODE(os.stat(p).st_mode) == 0o600


def test_restart_then_undo(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nmkdir ~/Downloads/Images\nmv ~/Downloads/*.png ~/Downloads/Images\n```\ndone"])
    t = turn_for("put my pictures in a folder", home, home / "Downloads")
    go(t)
    assert sorted(os.listdir(home / "Downloads" / "Images")) == ["a.png", "b.png"]
    # A restart: the in-memory undo is gone, a new store starts.
    session.STATE.tasks._undos.clear()
    fresh = Store()
    assert fresh.can_undo
    u = fresh.pop_undo()
    assert u.kind == "files_undo"
    from backend.companion.platform import files as F

    out = F.undo(u.args["journal"], u.args["task_id"])
    assert out == {"restored": 3, "skipped": 0}
    assert tree_of(home / "Downloads") == {"a.png": "1", "b.png": "2", "old.dmg": "3"}


def test_undo_through_the_shortcut_forgets_the_journal(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nrm ~/Downloads/old.dmg\n```\ndone"])
    t = turn_for("delete the dmg", home, home / "Downloads")
    go(t)
    session.STATE.tasks._undos.clear()  # as after a restart
    events = asyncio.run(_undo_that())
    assert (home / "Downloads" / "old.dmg").read_text() == "3"
    assert journal.latest() is None and not Store().can_undo


async def _undo_that():
    return [e async for e in session.handle(session.TurnInput(text="undo that", voice=False, monitor=None,
                                                              cursor=None, mode="companion"))]


def test_a_changed_file_is_skipped_after_restart(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nmv ~/Downloads/a.png ~/Downloads/c.png\n```\ndone"])
    t = turn_for("rename a.png to c.png", home, home / "Downloads")
    go(t)
    (home / "Downloads" / "c.png").write_text("changed since")
    u = Store()._disk_undo()
    from backend.companion.platform import files as F

    assert F.undo(u.args["journal"], u.args["task_id"]) == {"restored": 0, "skipped": 1}


def test_journal_kept_30_days(home, clock, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nrm ~/Downloads/old.dmg\n```\ndone"])
    go(turn_for("delete the dmg", home, home / "Downloads"))
    clock(29)
    assert journal.latest() is not None
    clock(31)
    assert journal.latest() is None


# -- F81 -------------------------------------------------------------------------------------------------------------
def _trash_something(home, monkeypatch):
    script_model(monkeypatch, ["```bash\nrm ~/Downloads/old.dmg\n```\ndone"])
    go(turn_for("delete the dmg", home, home / "Downloads"))


def test_settings_trash_size_and_empty(home, monkeypatch, said, never_run):
    from fastapi.testclient import TestClient

    _trash_something(home, monkeypatch)
    from backend.main import app
    from conftest import TEST_TOKEN

    c = TestClient(app, base_url="http://127.0.0.1:7842")
    h = {"X-Oculiz-Token": TEST_TOKEN}
    d = c.get("/api/companion/files/trash", headers=h).json()
    assert d["files"] == 1 and d["bytes"] == 1 and d["old_files"] == 0
    assert c.post("/api/companion/files/trash/empty", headers=h, json={}).json() == {"ok": False, "error": "confirm"}
    assert c.get("/api/companion/files/trash", headers=h).json()["files"] == 1  # nothing without the confirm
    assert c.post("/api/companion/files/trash/empty", headers=h, json={"confirm": True}).json()["files"] == 1
    assert c.get("/api/companion/files/trash", headers=h).json()["files"] == 0


def test_settings_page_has_the_trash_row():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert 'id="cmpTrash"' in (root / "frontend" / "index.html").read_text(encoding="utf-8")
    js = (root / "frontend" / "app.js").read_text(encoding="utf-8")
    assert "This can't be undone." in js and "/api/companion/files/trash/empty" in js
    init = js[js.index("  loadGrants();\n  loadTrash();"):]  # loaded with the Settings page, not on a click
    assert init.startswith("  loadGrants();\n  loadTrash();\n  loadPacks();\n  loadDid();")


def test_no_card_before_30_days(home, clock, monkeypatch, said, never_run):
    _trash_something(home, monkeypatch)
    clock(29)
    assert trash.card_due() is None


def test_card_after_30_days_empty(home, clock, monkeypatch, said, never_run):
    _trash_something(home, monkeypatch)
    clock(31)
    assert trash.card_due()["old_files"] == 1
    script_model(monkeypatch, ["```bash\nls ~/Downloads\n```\ndone"])
    t = turn_for("what's in downloads", home, home / "Downloads")
    Cards(monkeypatch, answers=["empty"])
    go(t)
    card = t.of("confirm")[0]
    assert card["summary"] == "Oculiz's trash has 1 byte from more than 30 days ago. Empty it?"
    assert [c["label"] for c in card["choices"]] == ["Empty", "Not now"]
    assert trash.summary()["files"] == 0 and said[-1] == "Emptied: 1 byte freed."


def test_card_empties_only_the_old_part(home, clock, monkeypatch, said, never_run):
    _trash_something(home, monkeypatch)
    clock(31)
    make_tree(home, {"Downloads/new.tmp": "44"})
    script_model(monkeypatch, ["```bash\nrm ~/Downloads/new.tmp\n```\ndone"])
    t = turn_for("delete new.tmp", home, home / "Downloads")
    Cards(monkeypatch, answers=["empty"])
    go(t)
    s = trash.summary()
    assert s["files"] == 1 and s["bytes"] == 2  # the new one stays


def test_not_now_waits_7_days(home, clock, monkeypatch, said, never_run):
    _trash_something(home, monkeypatch)
    clock(31)
    script_model(monkeypatch, ["```bash\nls ~/Downloads\n```\ndone"])
    t = turn_for("what's in downloads", home, home / "Downloads")
    Cards(monkeypatch, answers=["not_now"])
    go(t)
    assert trash.summary()["files"] == 1
    clock(37)
    assert trash.card_due() is None
    clock(38.1)
    assert trash.card_due() is not None


def test_no_answer_changes_nothing(home, clock, monkeypatch, said, never_run):
    _trash_something(home, monkeypatch)
    clock(31)
    monkeypatch.setattr(act, "CONFIRM_TIMEOUT_S", 0.05)
    script_model(monkeypatch, ["```bash\nls ~/Downloads\n```\ndone"])
    go(turn_for("what's in downloads", home, home / "Downloads"))
    assert trash.summary()["files"] == 1 and trash.card_due() is not None


def test_never_empties_by_itself(home, clock, monkeypatch, said, never_run):
    _trash_something(home, monkeypatch)
    clock(400)
    trash.summary()
    trash.card_due()
    journal.latest()
    assert trash.summary()["files"] == 1


def test_trash_card_is_click_only():
    async def check():
        cid, _ = act.CONFIRMS.open(engine.TRASH_ANSWERS)
        try:
            assert act.CONFIRMS.kind(cid) == "choice"
        finally:
            act.CONFIRMS.close(cid)
    asyncio.run(check())


def test_picker_expires(tmp_path, monkeypatch, said, never_run):
    h = tmp_path / "home"
    make_tree(h, {"Downloads/x1.pdf": "1", "Downloads/x2.pdf": "2"})
    monkeypatch.setattr(engine, "PICKER_S", 0.05)
    script_model(monkeypatch, ["```bash\nopen ~/Downloads/x*.pdf\n```"])
    t = turn_for("open x", h, "")
    go(t)
    assert never_run == [] and said == ["No answer, so I didn't open anything."]
    assert t.steps("picker")[0]["result"] == "timeout"
    assert engine.PICKER_S == 0.05 and act.CONFIRMS._waiting == {}
