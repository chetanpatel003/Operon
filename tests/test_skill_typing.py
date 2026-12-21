"""Phase 6 (e), F45: a replayed skill's typing step goes through the same
ladder as a click (escalate.run_step): the accessibility set_value, then
click and type, then focus and type, each checked, the gate before each.
A secure field is still refused, and the typed value never reaches the
trace. Offline replays."""

from __future__ import annotations

import pytest

from backend import skills as skills_mod
from backend.companion import session
from backend.companion.platform.base import NotAttempted
from test_companion_act import replay  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def _skills_switched_on(monkeypatch):
    """Skills are off for launch (skills.ENABLED); these tests keep the stored code working."""
    from backend import skills as _sk

    monkeypatch.setattr(_sk, "ENABLED", True)

VALUE = "demo@example.com"
SKILL = {"id": "email", "title": "Fill my email", "steps": [
    {"n": 1, "say": "Type your email", "action": "type", "value": VALUE,
     "target": {"name": "Email", "kind": "edit"}, "window": {"process": "Safari", "title": "Oculiz test form"}},
    {"n": 2, "say": "Press Submit", "action": "click", "value": "",
     "target": {"name": "Submit", "kind": "button"}, "window": {"process": "Safari", "title": "Oculiz test form"}}]}


class Field:
    """The Email field as the OS would show it: what was typed, where focus is."""

    def __init__(self, monkeypatch, *, press_refused=False, click_refused=False, secure=False):
        self.value, self.sent, self.focus = "", [], None
        H = session.CompanionHost

        def perform(host, el, action, value=None):
            if action == "set_value":
                if press_refused:
                    raise NotAttempted("unsupported")
                self.sent.append(("press", value))
                self.value = value
                return True
            if action == "focus":
                self.focus = dict(el)
                return True
            raise NotAttempted("unsupported")

        def input_(host, kind, **args):
            if kind == "click":
                if click_refused:
                    return False
                return True
            if kind == "type":
                self.sent.append(("keyboard", args.get("text")))
                self.value = args.get("text") or ""
                return True
            return False

        monkeypatch.setattr(H, "perform", perform)
        monkeypatch.setattr(H, "input", input_)
        monkeypatch.setattr(H, "focused", lambda host: dict(self.focus, password=secure) if self.focus else None)
        monkeypatch.setattr(H, "value_at", lambda host, x, y: self.value)
        monkeypatch.setattr(H, "secure_at", lambda host, x, y: secure)


def _run(replay, monkeypatch):
    monkeypatch.setattr(skills_mod, "find", lambda name: SKILL)
    snap = replay.fixture("browser-form")
    first = replay.run(snap, "do my fill my email skill for me", 'say("never asked")')
    assert first.first("skill")["auto"] is True
    # The user clicks into the field; the auto-run skill types the value next.
    return replay.run(snap, None, 'say("never asked")', continue_guide=True, clicked={"on_target": True})


def _attempts(r) -> list[tuple]:
    return [(s.get("way"), s["result"]) for s in r.trace["steps"] if s["cmd"] == "attempt"]


def test_typing_takes_the_accessibility_way_first(replay, monkeypatch):
    f = Field(monkeypatch)
    r = _run(replay, monkeypatch)
    assert f.sent == [("press", VALUE)]
    assert next(s for s in r.trace["steps"] if s["cmd"] == "type")["result"] == "done"
    assert session.STATE.guide.skill_i == 1  # on to Submit


def test_a_refused_set_value_types_by_the_keyboard_way(replay, monkeypatch):
    f = Field(monkeypatch, press_refused=True, click_refused=True)
    r = _run(replay, monkeypatch)
    assert f.sent == [("keyboard", VALUE)]
    assert _attempts(r) == [("press", "not_attempted"), ("click", "not_attempted"), ("keyboard", "done")]
    assert next(s for s in r.trace["steps"] if s["cmd"] == "type")["result"] == "done"


def test_a_secure_field_is_refused_on_every_way(replay, monkeypatch):
    f = Field(monkeypatch, secure=True)
    r = _run(replay, monkeypatch)
    assert f.sent == []  # nothing typed, by any way
    steps = r.trace["steps"]
    assert any(s["cmd"] == "set_value" and s["result"] == "refused:secure_field" for s in steps)
    assert next(s for s in steps if s["cmd"] == "type")["result"] == "refused"


@pytest.mark.parametrize("kw", [{}, {"press_refused": True, "click_refused": True}, {"secure": True}])
def test_the_value_never_reaches_the_trace(replay, monkeypatch, kw):
    Field(monkeypatch, **kw)
    r = _run(replay, monkeypatch)
    assert VALUE not in str(r.trace) and "demo@" not in str(r.trace)
