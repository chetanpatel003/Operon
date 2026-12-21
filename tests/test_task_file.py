"""Phase 3, step (e): the trace records each turn's task and task events;
the active task and the last 3 summaries are saved to
<data dir>/companion-task.json (debounced, 0600, atomic, scrubbed) and come
back after a restart within 15 minutes. Offline; every test has its own
data folder (tests/conftest.py)."""

from __future__ import annotations

import json
import os
import stat
import sys
import time

import pytest

from backend.companion import session, task_file, tasks
from backend.companion import guide_find
from backend.companion.tasks import Approval, Entry, TaskRecord
from companion_replay import Replay

GOAL = "walk me through switching to dark mode"
PLAN = "\n".join(['plan(["Open Appearance", "Pick Dark"])', "step(1, 2)", 'say("Open Appearance.")'])


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def _saved() -> dict:
    task_file.flush()
    return json.loads(task_file.path().read_text(encoding="utf-8"))


def _store_with(rec: TaskRecord) -> tasks.Store:
    task_file._reset_for_tests()
    store = tasks.Store()
    task_file._saver = task_file.Saver(store)
    store.adopt(rec)
    return store


# -- the trace -------------------------------------------------------------------------------
def test_the_trace_has_the_task_id_and_its_events(replay, monkeypatch):
    # The model, not the plan-step name match (phase 6 b), answers the next turn here.
    monkeypatch.setattr(guide_find, "PLAN_STEP_MATCH", False)
    snap = replay.fixture("system-settings")
    first = replay.run(snap, GOAL, PLAN)
    rec = session.STATE.guide.rec
    assert first.trace["task_id"] == rec.id and first.trace["task"]["lead"] == "guide"
    events = first.trace["task"]["events"]
    assert {"event": "started", "task_id": rec.id, "lead": "guide"} in events
    assert {"event": "step", "task_id": rec.id, "lead": "guide", "n": 1, "total": 2} in events
    done = replay.run(snap, None, 'say("That was the last step.")\ndone()', continue_guide=True)
    assert done.trace["task_id"] == rec.id and done.trace["task"]["state"] == "done"
    assert {"event": "ended", "task_id": rec.id, "lead": "guide", "state": "done",
            "reason": "guide_done"} in done.trace["task"]["events"]
    assert done.trace["task"]["recent"] == 1
    assert GOAL not in json.dumps(first.trace) and GOAL not in json.dumps(done.trace)  # no user text


@pytest.mark.usefixtures("skills_on")
def test_a_shortcut_without_a_task_has_task_id_null(replay):
    r = replay.run(None, "watch me do this", 'say("never asked")')
    assert r.trace["task_id"] is None


# -- the file --------------------------------------------------------------------------------
def test_a_change_is_saved_debounced_user_only_and_atomic():
    store = _store_with(TaskRecord("what plans does this page offer", "look"))
    p = task_file.path()
    assert not p.exists()  # debounced: nothing yet
    deadline = time.time() + 5
    while not p.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert p.exists() and json.loads(p.read_text())["active"]["goal"] == "what plans does this page offer"
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert not [f for f in p.parent.iterdir() if f.name.endswith(".tmp")]
    store.end(store.active, "done", "answered")
    assert _saved()["active"] is None and _saved()["recent"][-1].endswith("(done: answered)")


def test_a_failed_write_leaves_the_old_file():
    _store_with(TaskRecord("first", "query"))
    _saved()
    before = task_file.path().read_text()
    with pytest.raises(TypeError):
        task_file.write_atomic(task_file.path(), {"bad": object()})
    assert task_file.path().read_text() == before
    assert not [f for f in task_file.path().parent.iterdir() if f.name.endswith(".tmp")]


def test_look_s_web_finding_and_an_approval_round_trip_through_the_file():
    rec = TaskRecord("what plans does this page offer", "look")
    rec.add(Entry("finding", "The page lists three plans", "web", "look"))
    rec.approve(Approval("open_url", "example.com", "web", at=123.0))
    _store_with(rec)
    back = TaskRecord.from_dict(_saved()["active"])
    e = back.entries[0]
    assert (e.by, e.source, e.text) == ("look", "web", "The page lists three plans")
    assert back.approvals == (Approval("open_url", "example.com", "web", 123.0),)
    assert back.scope == tasks.Scope()


def test_a_password_value_never_reaches_the_file(monkeypatch):
    monkeypatch.setenv("OCULIZ_API_TOKEN", "launch-token-1234567890")
    rec = TaskRecord("log in to the staff portal", "guide")
    rec.add(tasks.step_entry({"action": "type", "value": "hunter2-secret",
                              "target": {"name": "Password", "kind": "edit", "password": True,
                                         "value": "hunter2-secret"},
                              "window": {"title": "Staff portal", "process": "safari"}}))
    rec.add(Entry("note", "my password: hunter2-secret", "user", "guide"))
    rec.add(Entry("note", "key sk-abcdefghijklmnopqrstuv and launch-token-1234567890", "user", "guide"))
    _store_with(rec)
    task_file.flush()
    text = task_file.path().read_text(encoding="utf-8")
    assert "hunter2" not in text and "sk-abcdef" not in text and "launch-token-1234567890" not in text
    assert "Password" in text  # the control's name stays; its value never does


def test_the_shutdown_path_flushes_the_pending_save():
    _store_with(TaskRecord("a task saved at shutdown", "query"))
    from backend import main

    main._flush_companion_task()  # uvicorn's shutdown handler
    assert json.loads(task_file.path().read_text())["active"]["goal"] == "a task saved at shutdown"


# -- restore ---------------------------------------------------------------------------------
def test_a_crash_and_restore_within_15_minutes_resumes_the_walkthrough(replay, monkeypatch):
    snap = replay.fixture("system-settings")
    replay.run(snap, GOAL, PLAN)
    rec = session.STATE.guide.rec
    task_file.flush()
    # A new process: a fresh state, nothing restored yet.
    fresh = session.CompanionState()
    monkeypatch.setattr(session, "STATE", fresh)
    task_file._reset_for_tests()
    task_file.start(fresh)
    g = fresh.guide
    assert g is not None and g.rec.id == rec.id and fresh.tasks.active is g.rec
    assert g.plan == ["Open Appearance", "Pick Dark"] and g.current == 1 and g.target is None
    assert g.task == GOAL


def test_an_older_saved_task_becomes_a_summary(monkeypatch):
    rec = TaskRecord(GOAL, "guide", app="System Settings")
    rec.set_steps(["Open Appearance", "Pick Dark"], by="guide")
    rec.active_at = time.time() - tasks.IDLE_EXPIRE_S - 60
    task_file.write_atomic(task_file.path(), {"v": 1, "saved_at": rec.active_at, "active": rec.to_dict(),
                                              "recent": ['Query: "earlier" (done: answered)']})
    fresh = session.CompanionState()
    task_file._reset_for_tests()
    task_file.start(fresh)
    assert fresh.guide is None and fresh.tasks.active is None
    assert fresh.tasks.recent == ['Query: "earlier" (done: answered)',
                                  f'Guide: "{GOAL}" in System Settings, 0/2 steps (expired: idle)']


def test_a_missing_or_broken_file_restores_nothing():
    task_file.path().parent.mkdir(parents=True, exist_ok=True)
    task_file.path().write_text("{not json")
    fresh = session.CompanionState()
    task_file._reset_for_tests()
    task_file.start(fresh)
    assert fresh.tasks.active is None and fresh.tasks.recent == []
