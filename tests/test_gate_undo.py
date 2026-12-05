"""Phase 4, step (e): undo. A reversible action with an undo (set_value: the
field's old value; copy: the old clipboard) keeps it in memory; "undo
that" (or the overlay's Undo line, which says the same) runs it through
act() as a reversible action. open_url has no undo, and says so. The undo
store and the old clipboard never reach the trace, a log or the task
file. Offline, on the fake platform."""

from __future__ import annotations

import asyncio
import json
import logging
import threading

import pytest

from backend.companion import act, router, session, task_file, trace
from backend.companion.tasks import Store
from companion_replay import Replay

SECRET = "hunter2-OLD-CLIPBOARD-SECRET"
OLD = "old@example.com"

# A made-up screen with one field (a non-Mac snapshot runs on FakePlatform).
SNAP = {"platform": "test", "monitor": {"x": 0, "y": 0, "w": 1280, "h": 800, "scale": 1.0},
        "cursor": [300, 115],
        "window": {"hwnd": 1, "title": "Demo form", "process": "Demo", "rect": [0, 0, 1280, 800]},
        "under": {"hwnd": 1, "title": "Demo form", "process": "Demo", "rect": [0, 0, 1280, 800]},
        "app_windows": [{"hwnd": 1, "title": "Demo form", "process": "Demo", "rect": [0, 0, 1280, 800]}],
        "popup_windows": [],
        "elements": {"1": [[{"kind": "edit", "name": "Email", "rect": [100, 100, 400, 30], "enabled": True,
                             "value": OLD}]]}}
CENTRE = (300, 115)


@pytest.fixture
def replay(monkeypatch, tmp_path):
    from backend.companion.platform.fake import FakePlatform

    real = FakePlatform.input

    def input_(self, kind, **args):  # the clipboard works here; clicks still need a shell
        if kind == "clipboard":
            self.inputs.append({"kind": kind, **args})
            return True
        return real(self, kind, **args)

    monkeypatch.setattr(FakePlatform, "input", input_)
    return Replay(monkeypatch, tmp_path)


class _Turn:
    """Just enough of a turn for act()."""

    def __init__(self, task=None, profile="guide"):
        self.events: list[dict] = []
        self.tr = trace.Trace("t", "companion", False)
        self.cancel = threading.Event()
        self.task, self.profile, self.controls, self.prep, self.sg = task, profile, [], None, None

    def emit(self, ev):
        self.events.append(ev)


def _act(turn, action, profile="guide"):
    return asyncio.run(act.act(turn, session.HOST, action, profile=profile))


def test_open_url_has_no_undo_and_says_so():
    assert act.TOOLS["open_url"].undo.startswith("none")
    assert act.TOOLS["set_value"].undo and act.TOOLS["copy"].undo


def test_set_value_then_undo_restores_the_old_value(replay):
    replay._install(SNAP)
    plat = replay.platform
    assert plat.value_of({"rect": [*CENTRE, 0, 0]}) == OLD
    t = _Turn()
    res = _act(t, act.Action("set_value", {"x": CENTRE[0], "y": CENTRE[1], "value": "new@example.com"},
                             label="Email", user_asked=True))
    assert res.ok and plat.values[CENTRE] == "new@example.com"
    assert session.STATE.tasks.can_undo and t.events[-1] == {"type": "undo_ready", "what": "typing in “Email”"}

    r = replay.run(SNAP, "undo that", 'say("never asked")')
    assert r.trace["path"] == "shortcut:undo" and r.trace["router"]["rule"] == "shortcut:undo"
    assert not r.calls  # no model
    assert replay.platform.values[CENTRE] == OLD
    step = next(s for s in r.trace["steps"] if s["cmd"] == "set_value")
    assert step["result"] == "undone" and step["args"] == {} and step["undo"] is True
    assert step["tier"] == "reversible" and step["gate"]["row"] == "in_scope"
    assert r.first("line")["text"] == "Undone: typing in “Email”."
    assert not session.STATE.tasks.can_undo


def test_copy_then_undo_restores_the_old_clipboard(replay):
    replay._install(SNAP)
    replay.platform.clipboard_before = SECRET
    _act(_Turn(), act.Action("copy", {"text": "new text"}, user_asked=True))
    assert replay.platform.read_clipboard() == "new text"
    r = replay.run(SNAP, "undo that", 'say("never")')
    copied = [i["text"] for i in replay.platform.inputs if i.get("kind") == "clipboard"]
    assert copied == [SECRET]
    assert r.first("line")["text"] == "Undone: the copy."


def test_undo_that_with_nothing_to_undo_routes_as_usual():
    assert router.shortcut(router.Request(text="undo that", can_undo=False)) is None
    assert router.shortcut(router.Request(text="undo that", can_undo=True)).name == "undo"
    assert router.shortcut(router.Request(text="undo the formatting in this doc", can_undo=True)) is None


def test_an_undo_is_never_undone_again_and_open_url_keeps_none(replay):
    replay._install(SNAP)
    _act(_Turn(), act.Action("open_url", {"url": "https://example.com"}, user_asked=True),
         profile="shortcut:open_site")
    assert not session.STATE.tasks.can_undo
    _act(_Turn(), act.Action("set_value", {"x": CENTRE[0], "y": CENTRE[1], "value": "v"}, label="Email",
                             user_asked=True))
    replay.run(SNAP, "undo that", 'say("never")')
    assert not session.STATE.tasks.can_undo  # restoring doesn't leave an undo of its own


def test_the_undo_store_and_old_clipboard_never_reach_the_trace_a_log_or_the_task_file(replay, caplog):
    caplog.set_level(logging.DEBUG)
    replay._install(SNAP)
    replay.platform.clipboard_before = SECRET
    store = session.STATE.tasks
    task_file.start(session.STATE)
    rec = store.start("copy the new text", "query")
    t = _Turn(task=rec, profile="query")
    _act(t, act.Action("copy", {"text": "new text"}, user_asked=True), profile="query")
    assert store.can_undo
    task_file.flush()
    r = replay.run(SNAP, "undo that", 'say("never")')
    task_file.flush()

    assert SECRET not in json.dumps(t.tr.rec) and SECRET not in json.dumps(r.trace)
    assert SECRET not in trace.log_path().read_text(encoding="utf-8")
    assert SECRET not in task_file.path().read_text(encoding="utf-8")
    assert SECRET not in json.dumps(r.events)
    assert SECRET not in caplog.text
    assert SECRET not in repr(store._undos) and "undo" not in json.dumps(rec.to_dict())
    assert "undos" not in json.dumps(task_file.load())


def test_undo_entries_print_without_their_value():
    from backend.companion.tasks import Undo

    u = Undo("copy", {"text": SECRET}, "the copy")
    assert SECRET not in repr(u) and SECRET not in str(u)
    s = Store()
    for i in range(15):
        s.push_undo(Undo("copy", {"text": str(i)}, "the copy"))
    assert len(s._undos) == 10 and s.pop_undo().args["text"] == "14"
