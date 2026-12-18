"""Phase 5, step (b): retries. At most 2, each a new way (accessibility
press, then a click at the freshly found control's centre, then the
keyboard), about 20 s a step. Before each way: a fresh look, find() by
fingerprint and the gate. Only a failed check moves on; unsure never does;
an irreversible action is never tried again once a way ran (fix 2); a key
is sent only when focus is on the target (fix 1). Offline, on FakePlatform."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest

from backend.companion import act, escalate, platform, session, trace
from backend.companion.platform import fingerprint
from backend.companion.platform.fake import FakePlatform

WIN = {"hwnd": 1, "title": "Appearance", "process": "System Settings", "app": "System Settings",
       "rect": [0, 0, 900, 700]}
DARK = {"kind": "radio", "name": "Dark", "rect": [300, 200, 80, 60], "enabled": True, "path": ["window", "group"]}
SEND = {"kind": "button", "name": "Send", "rect": [500, 600, 80, 24], "enabled": True, "path": ["window", "toolbar"]}
EMAIL = {"kind": "edit", "name": "Email", "rect": [100, 300, 200, 24], "enabled": True, "path": ["window", "form"]}
HELP = {"kind": "button", "name": "Help", "rect": [10, 10, 20, 20], "enabled": True, "path": ["window"]}


@pytest.fixture(autouse=True)
def fast_checks(monkeypatch):
    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.03))


class World:
    """A screen whose target reacts only to the ways listed in `works`."""

    def __init__(self, target: dict, works=(), supports=("press", "focus"), shell=True):
        self.target = dict(target)
        self.snap = {"monitor": {"x": 0, "y": 0, "w": 1440, "h": 900}, "cursor": [50, 50], "window": WIN,
                     "under": WIN, "app_windows": [WIN], "popup_windows": [],
                     "elements": {"1": [[self.target, HELP]]}}
        self.p = FakePlatform(self.snap)
        self.p.supports = set(supports)
        self.p.accept_input = True if shell else None
        self.p.on_action = self.on
        self.works = set(works)
        self.effects: list[str] = []
        self.focus_lands_on: dict | None = None  # where a focus request really puts focus

    def on(self, kind, element, value):
        if kind == "focus" and self.focus_lands_on is not None:
            self.snap["focused"] = {k: self.focus_lands_on[k] for k in ("kind", "name", "rect")}
        if kind in self.works:
            self.effects.append(kind)
            changed = dict(self.target, state=["selected"]) if self.target["kind"] != "edit" else dict(self.target)
            self.snap["elements"]["1"] = [[changed, HELP]]


class Turn:
    def __init__(self, prep):
        self.tr = trace.Trace("t-esc", "type", False)
        self.events: list[dict] = []
        self.prep = prep
        self.cancel = threading.Event()
        self.task = None
        self.controls = []
        self.profile = "guide"
        self.answer = "confirm"
        self.asked = 0

    def emit(self, ev: dict) -> None:
        self.events.append(ev)
        if ev.get("type") == "confirm":
            self.asked += 1
            if self.answer is not None:
                asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], self.answer)

    def of(self, kind):
        return [e for e in self.events if e.get("type") == kind]

    def steps(self, cmd):
        return [s for s in self.tr.rec["steps"] if s["cmd"] == cmd]


def run(world: World, kind="click", value=None, answer="confirm"):
    prev = platform.install(world.p)
    try:
        prep = session.prepare(None, (50, 50), False)
        turn = Turn(prep)
        turn.answer = answer
        fp = fingerprint.fingerprint(world.target)
        out = asyncio.run(escalate.run_step(turn, session.HOST, fp, kind, label=world.target["name"], value=value,
                                            user_asked=True, profile="guide"))
    finally:
        platform.install(prev)
    return out, turn


def ways(out):
    return [(a.way, a.result) for a in out.attempts]


# -- the ladder ---------------------------------------------------------------------------
def test_a_retry_succeeds_on_the_second_way():
    """The press ran but nothing changed (failed); the click works."""
    w = World(DARK, works={"click"})
    out, turn = run(w)
    assert out.result == "done" and ways(out) == [("press", "failed"), ("click", "done")]
    assert [i["kind"] for i in w.p.inputs] == ["click"]
    x, y, ww, hh = DARK["rect"]
    assert (w.p.inputs[0]["x"], w.p.inputs[0]["y"]) == (round(x + ww / 2), round(y + hh / 2))  # the fresh centre
    assert [e["text"] for e in turn.of("status")] == [escalate.TRYING]  # the only thing a retry shows
    attempts = turn.steps("attempt")
    assert [(s["way"], s["result"]) for s in attempts] == ways(out) and all("ms" in s["args"] for s in attempts)


def test_the_first_way_that_works_ends_it():
    w = World(DARK, works={"press"})
    out, turn = run(w)
    assert out.result == "done" and ways(out) == [("press", "done")] and not w.p.inputs and not turn.of("status")


def test_each_way_finds_the_control_again_and_goes_through_the_gate(monkeypatch):
    calls = []
    real = act.check

    async def counting(turn, action, who):
        calls.append(action.way)
        return await real(turn, action, who)

    monkeypatch.setattr(act, "check", counting)
    w = World(DARK, works={"focus", "key"})
    w.focus_lands_on = DARK
    out, turn = run(w)
    assert ways(out) == [("press", "failed"), ("click", "failed"), ("keyboard", "done")]
    assert calls == ["press", "click", "keyboard"] and len(turn.steps("find")) == 3


def test_at_most_two_retries_then_it_is_failed():
    w = World(DARK, works=())
    w.focus_lands_on = DARK
    out, turn = run(w)
    assert out.result == "failed" and [a.way for a in out.attempts] == ["press", "click", "keyboard"]
    assert sum(1 for a in out.attempts if a.result != "not_attempted") - 1 <= escalate.MAX_RETRIES
    assert len(turn.of("status")) == 2


def test_a_step_stops_at_its_time_budget(monkeypatch):
    t = [0.0]

    def clock():
        t[0] += 8.0  # every look costs 8 s here
        return t[0]

    monkeypatch.setattr(escalate.time, "monotonic", clock)
    w = World(DARK, works=())
    prev = platform.install(w.p)
    try:
        turn = Turn(session.prepare(None, (50, 50), False))
        out = asyncio.run(escalate.run_step(turn, session.HOST, fingerprint.fingerprint(DARK), "click", label="Dark",
                                            clock=clock))
    finally:
        platform.install(prev)
    assert out.reason == "budget" and len(out.attempts) < 3


# -- unsure never retries ---------------------------------------------------------------------
def test_an_unsure_check_never_retries():
    """Something else changed after the press: unsure, straight to the user."""
    w = World(DARK, works=())

    def other_change(kind, element, value):
        w.snap["elements"]["1"] = [[w.target, dict(HELP, name="Help (2)")]]

    w.p.on_action = other_change
    out, turn = run(w)
    assert out.result == "unsure" and ways(out) == [("press", "unsure")]
    assert not w.p.inputs and not turn.of("status")


def test_a_click_the_overlay_never_reported_is_never_retried(monkeypatch):
    async def never(turn, action):
        return act.Result("timeout")

    monkeypatch.setattr(act, "_click_by_overlay", never)
    w = World(DARK, works=(), supports=(), shell=False)  # no press, no shell: the overlay clicks
    out, turn = run(w)
    assert out.result == "unsure" and out.status == "timeout"
    assert ways(out) == [("press", "not_attempted"), ("click", "unsure")]


# -- fix 2: not attempted vs attempted --------------------------------------------------------
def test_an_irreversible_press_that_ran_but_failed_is_handed_over_not_clicked():
    w = World(SEND, works={"click"})
    out, turn = run(w)
    assert out.result == "failed" and out.reason == "irreversible" and out.tier == act.IRREVERSIBLE
    assert ways(out) == [("press", "failed")] and not w.p.inputs  # checked once, never clicked
    assert turn.asked == 1


def test_an_irreversible_step_whose_press_is_unsupported_falls_through_to_the_click_once():
    w = World(SEND, works={"click"}, supports=())
    out, turn = run(w)
    assert out.result == "done" and ways(out) == [("press", "not_attempted"), ("click", "done")]
    assert [i["kind"] for i in w.p.inputs] == ["click"] and turn.asked == 1  # asked once for the step
    assert not turn.of("status")  # moving on from a way that never ran is not a retry


def test_an_irreversible_action_is_never_retried_even_after_confirmation():
    w = World(SEND, works=(), supports=())
    out, turn = run(w)
    assert ways(out) == [("press", "not_attempted"), ("click", "failed")] and out.reason == "irreversible"
    assert len(w.p.inputs) == 1 and turn.asked == 1


def test_cancel_on_the_card_runs_nothing():
    w = World(SEND, works={"press"})
    out, turn = run(w, answer="cancel")
    assert out.result == "declined" and not w.p.performed and not w.p.inputs


# -- fix 1: a key only reaches the target ------------------------------------------------------
def test_focus_on_a_different_control_sends_no_key():
    w = World(DARK, works=(), supports=("focus",), shell=True)
    w.p.accept_input = True
    w.focus_lands_on = HELP  # the focus request put focus somewhere else
    out, turn = run(w)
    assert ("keyboard", "not_attempted") in ways(out)
    assert not [i for i in w.p.inputs if i["kind"] == "key"]


def test_focus_on_the_target_sends_space_for_a_radio():
    w = World(DARK, works={"key"}, supports=("focus",))
    w.focus_lands_on = DARK
    w.p.on_action = lambda kind, el, v: (w.on(kind, el, v) if kind != "click" else None)
    out, turn = run(w)
    assert out.result == "done" and ways(out)[-1] == ("keyboard", "done")
    assert [i for i in w.p.inputs if i["kind"] == "key"] == [{"kind": "key", "key": "space"}]


def test_the_shell_sends_only_allowed_keys():
    from backend.companion.platform.base import KEYS, NotAttempted
    from backend.companion.platform.shell import ShellClient

    c = ShellClient.__new__(ShellClient)
    sent = []
    c.request = lambda op, **a: sent.append((op, a)) or {"ok": True}
    assert c.input("key", key="space") and sent == [("key", {"key": "space"})]
    for bad in ("cmd", "escape", "delete", "q"):
        with pytest.raises(NotAttempted):
            c.input("key", key=bad)
    assert KEYS == ("space", "return", "tab") and len(sent) == 1


# -- a field ------------------------------------------------------------------------------
def test_a_field_is_set_by_accessibility_first():
    w = World(EMAIL)
    out, turn = run(w, kind="set_value", value="a@example.com")
    assert out.result == "done" and ways(out) == [("press", "done")]
    assert w.p.performed[-1]["action"] == "set_value" and "a@example.com" not in str(turn.tr.rec)


def test_typing_into_a_field_waits_for_focus_on_it():
    """set_value isn't supported there (it raises): click into the field, and
    type only once focus is on it."""
    w = World(EMAIL)

    def refuse_set_value(element, action, value=None):
        from backend.companion.platform.base import NotAttempted

        if action == "set_value":
            raise NotAttempted("read-only via accessibility")
        return FakePlatform.perform(w.p, element, action, value)

    w.p.perform = refuse_set_value
    out, turn = run(w, kind="set_value", value="a@example.com")
    # The click put focus nowhere, so it typed nothing; the keyboard way focused the field, then typed.
    assert [a.way for a in out.attempts][:2] == ["press", "click"] and ways(out)[1] == ("click", "not_attempted")
    assert [i["kind"] for i in w.p.inputs] == ["click", "type"]
    assert [p["action"] for p in w.p.performed] == ["focus"]


def test_an_app_that_ignores_set_value_is_typed_into_first_the_next_time(monkeypatch):
    monkeypatch.setattr(escalate, "_KEYS_FIRST", set())
    monkeypatch.setattr(session.HOST, "scope", SimpleNamespace(window={"pid": 77, "process": "WhatsApp"}), raising=False)
    monkeypatch.setattr(escalate, "check", _ignores_set_value(escalate.check))
    first, _ = run(World(EMAIL, supports=("set_value", "focus", "press")), "set_value", "hi")
    assert [a.way for a in first.attempts][0] == "press" and first.result == "done"
    again, _ = run(World(EMAIL, supports=("set_value", "focus", "press")), "set_value", "hi")
    assert [a.way for a in again.attempts] == ["keyboard"] and again.result == "done"


def _ignores_set_value(real):
    async def check(look, before, fp, kind, value=None, read=None, **kw):
        w = seen.pop(0) if seen else "keyboard"
        return escalate.Check("failed", "no_change") if w == "press" else escalate.Check("done", "value")
    seen = ["press"]
    return check
