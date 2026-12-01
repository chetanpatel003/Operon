"""The companion only looks at the screen when the question is about it."""

import asyncio

import pytest

from backend.companion import capture, intent, session


class _Speaker:
    def __init__(self, on_event):
        self.on_event = on_event

    def say(self, line_id, text):
        self.on_event("start", line_id)
        self.on_event("end", line_id)

    def finish(self):
        pass

    def wait(self, timeout=None):
        return True

    def stop(self):
        pass


@pytest.fixture
def turn_env(monkeypatch):
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    monkeypatch.setattr(session.speech, "LineSpeaker", _Speaker)
    shots = []

    def fake_capture(mon):
        shots.append(mon)
        return None  # pretend capture failed: we only care whether it was attempted

    monkeypatch.setattr(capture, "capture", fake_capture)
    monkeypatch.setattr(session, "prepare", lambda *a, **k: session.Prepared(window={}, monitor=None, cursor=(0, 0)))
    session.STATE.history.clear()
    session.STATE.guide = None
    session.STATE.pending_look = ""
    return shots


def _run(**kw):
    async def go():
        return [ev async for ev in session.run_turn(voice=False, monitor=None, cursor=None, **kw)]
    return asyncio.run(go())


def test_ordinary_question_never_captures(turn_env):
    evs = _run(text="who is rohit sharma?")
    assert turn_env == []
    assert any(e["type"] == "need_screen" for e in evs) or any(e["type"] == "line" for e in evs)


def test_offer_then_yes_looks(turn_env):
    evs = _run(text="what's the total of column B?")
    assert turn_env == []
    ask = [e for e in evs if e["type"] == "need_screen"]
    assert ask and ask[0]["question"] == "what's the total of column B?"
    _run(text="yes, take a look")
    assert len(turn_env) == 1  # looked once, for the earlier question


def test_screen_question_looks(turn_env):
    _run(text="where is the export button?")
    assert len(turn_env) == 1


def test_intent_examples():
    assert not intent.needs_screen("who is rohit sharma?")
    assert intent.needs_screen("guide me through this page")
    assert intent.is_yes_look("sure, go ahead")
    assert not intent.is_yes_look("no thanks")


# --- precise pointing --------------------------------------------------------
from backend.companion import script as _script

_CTL = [{"id": 1, "kind": "button", "name": "Settings", "rect": [1020, 70, 40, 40]},
        {"id": 2, "kind": "edit", "name": "What would you like to get done?", "rect": [100, 925, 800, 70]}]


def _marks(line):
    return [c.to_dict() for c in _script.ScriptParser(1100, 1050, _CTL).feed(line + "\n")]


def test_point_by_control_number():
    m = _marks('target(#1, "Settings")')[0]
    assert (m["x"], m["y"], m["w"], m["h"]) == (1020, 70, 40, 40) and m["snapped"]


def test_wrong_position_rescued_by_label():
    m = _marks('ring(960, 80, "Settings")')[0]
    assert m["control"] == 1


def test_spot_inside_a_control_snaps_to_it():
    m = _marks('target(400, 950, 120, 40, "text box")')[0]
    assert m["control"] == 2


def test_unknown_number_draws_nothing():
    assert _marks("ring(#9)") == []
