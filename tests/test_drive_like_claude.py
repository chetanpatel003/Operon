"""23 Dec 2026 (the user: "fix the mouse and keyboard ... the same way Claude does it, fast and smooth and error free").
Drive clicks and types the way Claude's computer use and Freefall do: the real pointer on the place the planner saw,
the real keyboard, and the next look says whether it worked. Live, 60 tasks: Accessibility clicks took 2.5 s and 32%
came back "not found"; Accessibility typing took 3 s and half never reached the box; real clicks (0.16 s) and real
typing (0.22 s) always did. Background keeps the Accessibility ladder (it never moves the pointer). Offline, on the
recorded screens of test_desktop_driver."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import escalate
from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop.driver import _same_place, _stable
from backend.companion.autopilot.types import Command, CommandKind, Control, Observation, Lane
from backend.companion.engine import safety
from tests.test_desktop_driver import SECURE_NAME, World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.ui_driver_contract import named


def no_ladder(monkeypatch):
    async def never(*a, **k):
        raise AssertionError("Drive went through the Accessibility ladder")

    monkeypatch.setattr(escalate, "run_step", never)


def nothing_at_point(monkeypatch, d, hit=None):
    async def check(x, y, label, need_name=True):
        d._hit = hit
        return ""

    monkeypatch.setattr(d, "_point_check", check)


def clicks(w):
    return [s for s in w.shell.sent if s["kind"] == "click"]


@pytest.mark.parametrize("backend,scale", [("win", 1.0), ("win", 1.5), ("mac", 2.0)])
async def test_drive_clicks_a_listed_control_with_one_real_click_at_its_middle(backend, scale, installed, monkeypatch):
    w = installed(World(load("finder"), backend, scale))
    d = make(w)
    d.drive = True
    no_ladder(monkeypatch)
    nothing_at_point(monkeypatch, d)
    try:
        nxt = named(await d.observe(), "Next")
        r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
        assert r.ok and len(clicks(w)) == 1 and w.screen == "after"
    finally:
        await d.close()


async def test_drive_clicks_where_the_planner_saw_it_even_when_a_quick_look_misses_it(installed, monkeypatch):
    """A big page's quick look stopped part way, or the page reloaded a section: the ref isn't in the newest look, but
    it was where the planner saw it, and what is at that point still agrees."""
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    d.drive = True
    no_ladder(monkeypatch)
    try:
        nxt = named(await d.observe(), "Next")
        raw = dict(d._raw[nxt.ref])
        d._raw.pop(nxt.ref)
        nothing_at_point(monkeypatch, d, hit={"name": "Next", "rect": raw["rect"]})
        r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
        assert r.ok and len(clicks(w)) == 1
    finally:
        await d.close()


async def test_drive_never_clicks_something_else_that_moved_into_the_place(installed, monkeypatch):
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    d.drive = True
    no_ladder(monkeypatch)
    try:
        nxt = named(await d.observe(), "Next")
        stale = dict(d._raw[nxt.ref])
        stale["rect"] = [stale["rect"][0], stale["rect"][1] + 400, stale["rect"][2], stale["rect"][3]]
        d._seen[nxt.ref] = stale
        d._raw.pop(nxt.ref)
        nothing_at_point(monkeypatch, d, hit={"name": "Sponsored: Buy this", "rect": [0, 0, 10, 10]})

        async def gone(*a, **k):  # the fresh look doesn't have it either
            d._raw = {}

        monkeypatch.setattr(d, "observe", gone)
        r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
        assert not r.ok and r.reason == errors.NO_SUCH_CONTROL and not clicks(w)
    finally:
        await d.close()


async def test_drive_types_by_clicking_into_the_box_and_using_the_keyboard(installed, monkeypatch):
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    d.drive = True
    no_ladder(monkeypatch)
    nothing_at_point(monkeypatch, d)
    try:
        box = named(await d.observe(), "Name")
        r = await d.act(Command(CommandKind.TYPE, ref=box.ref, text="Bitchless Bros"))
        kinds = [s["kind"] for s in w.shell.sent]
        assert r.ok and "click" in kinds and kinds[-1] == "keys" and w.text.endswith("Bitchless Bros")
    finally:
        await d.close()


async def test_drive_never_types_into_a_secure_field(installed, monkeypatch):
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    d.drive = True
    no_ladder(monkeypatch)
    nothing_at_point(monkeypatch, d)
    try:
        sec = named(await d.observe(), SECURE_NAME)
        r = await d.act(Command(CommandKind.TYPE, ref=sec.ref, text="hunter2"))
        assert not r.ok and r.reason == errors.SECURE_FIELD and not w.shell.sent
    finally:
        await d.close()


async def test_background_still_works_through_accessibility_and_never_moves_the_pointer(installed, monkeypatch):
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    assert not getattr(d, "drive", False)
    used = []

    async def ladder(*a, **k):
        used.append(1)
        return escalate.Outcome(result="refused", reason="not_in_profile")

    monkeypatch.setattr(escalate, "run_step", ladder)
    try:
        nxt = named(await d.observe(), "Next")
        await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
        assert used and not clicks(w)
    finally:
        await d.close()


# -- what still names the same thing ---------------------------------------------------------------------------------
@pytest.mark.parametrize("a,b", [("Bitchless Bros 20:38 Chetan De Gea : https://meet.google.com", "Bitchless Bros 21:05 You: hi"),
                                 ("Chetan Yesterday Photo", "Chetan 9:14 am typing…"),
                                 ("The Inner Game of Tennis: The classic guide", "The Inner Game of Tennis: The classic guide")])
def test_a_row_whose_time_or_preview_changed_is_the_same_row(a, b):
    assert _stable(a) == _stable(b)


def test_something_else_at_the_point_is_not_the_control():
    raw = {"name": "The Inner Game of Tennis", "rect": [0, 400, 300, 60]}
    assert not _same_place({"name": "Sponsored ad", "rect": [0, 500, 300, 60]}, raw)
    assert _same_place({"name": "", "rect": [10, 410, 40, 40]}, raw)  # the link's own picture
    assert _same_place(None, raw)  # nothing readable there: the AI saw it


# -- ordinary clicks are checked on the computer ---------------------------------------------------------------------
@pytest.mark.parametrize("name", ["Search", "Go", "The Inner Game of Tennis", "10,509 Reviews", "Customer reviews",
                                  "Bitchless Bros", "Images"])
def test_a_plainly_named_click_needs_no_risk_call(name):
    assert safety.plainly_named(name)


@pytest.mark.parametrize("name", ["OK", "Continue", "Send", "Place your order", "Leave group", "Empty bin", "Delete",
                                  "Install", "Add to Cart", "", "➤", "x", "Confirm", "Share"])
def test_risky_icons_and_dialog_words_still_get_the_risk_model(name):
    assert not safety.plainly_named(name)


def test_fast_allow_names_the_rule_only_when_check_passed():
    class Chk:
        tier, allowed, reason_code = safety.Tier.CHANGE, True, ""

    ctl = Control(ref=3, role="button", name="Search")
    cmd = Command(CommandKind.CLICK, ref=3)
    assert safety.fast_allow(cmd, ctl, None, Chk()) == "plainly_named"
    Chk.reason_code = "out_of_scope"
    assert safety.fast_allow(cmd, ctl, None, Chk()) == ""
    assert safety.fast_allow(Command(CommandKind.CLICK_AT, x=5, y=5, text="Search"), None, None, None) == ""


# -- typing never touches the clipboard ------------------------------------------------------------------------------
class Shell:
    def __init__(self, keys_ok=True):
        self.sent, self.keys_ok = [], keys_ok

    def input(self, kind, **a):
        self.sent.append(kind)
        return self.keys_ok if kind == "keys" else True


async def test_one_line_is_typed_as_real_key_presses_never_the_clipboard():
    from backend.companion.autopilot.desktop.driver import type_text

    s = Shell()
    assert await type_text(s, "Bitchless Bros") and s.sent == ["keys"]


@pytest.mark.parametrize("keys_ok,text,want", [(False, "hi", ["keys", "type"]), (True, "line one\nline two", ["type"])])
async def test_a_shell_without_key_typing_or_text_with_a_line_break_pastes(keys_ok, text, want):
    """A line break typed as a key could send a message or submit a form: such text is pasted, as before."""
    from backend.companion.autopilot.desktop.driver import type_text

    s = Shell(keys_ok)
    assert await type_text(s, text) and s.sent == want


def test_the_shell_client_refuses_a_line_break_as_keys():
    from backend.companion.platform.base import NotAttempted
    from backend.companion.platform.shell import ShellClient

    c = ShellClient.__new__(ShellClient)
    with pytest.raises(NotAttempted):
        c.input("keys", text="a\nb")


# -- "continue" carries the stopped task's own words -----------------------------------------------------------------
async def test_continue_hands_the_engine_the_stopped_tasks_own_request(monkeypatch):
    """Live, 22 Dec: after the looks limit, "continue" reached the engine as the request "continue", so its scope had no
    amazon.in and the task's own site asked "Open amazon.in? amazon.in isn't a site you asked for"."""
    from types import SimpleNamespace

    from backend.companion import intent_config, session, tasks

    goal = 'open amazon.in, search the inner game of tennis, and send a screenshot to bitchless bros on whatsapp'
    store = tasks.Store()
    t = store.start(goal, "autopilot")
    store.end(t, "cancelled", "limit")
    monkeypatch.setattr(session.STATE, "tasks", store)
    monkeypatch.setattr(intent_config, "intent_on", lambda: True)
    turn = SimpleNamespace(present=False, tr=SimpleNamespace(rec={}), resolved=None, resolver_unsure=False,
                           followup_open=False, backup_decision=None)
    inp = SimpleNamespace(continue_guide=False, clicked=False, do_it=False)
    out = await session._resolve(turn, inp, "continue", None)
    assert out.startswith(goal) and "amazon.in" in out and turn.resolved.rule == "words:resume"
    assert t.state == "paused"  # revived: the turn takes it back up


# -- the stronger planner hands back once the task moves -------------------------------------------------------------
def test_the_everyday_planner_takes_back_over_after_a_working_step():
    from backend.companion.engine.models import BrainPlanner as OculizPlanner

    p = OculizPlanner.__new__(OculizPlanner)
    p.strong = False
    assert p.escalate() and p.strong
    p.calm()
    assert p.strong is False


# -- the look limit counts only looks that went nowhere ---------------------------------------------------------------
def test_a_long_task_that_keeps_moving_is_not_stopped_at_fifteen_looks():
    from backend.companion.engine import loop as eloop

    e = eloop.Engine.__new__(eloop.Engine)
    e.limits, e.looks, e.acted, e.work_credits, e._t0, e._clock = eloop.EngineLimits(), 0, 0, 0.0, 0.0, lambda: 1.0
    from backend.companion.autopilot.types import Command, CommandKind

    for i in range(20):  # every look followed by a new working step
        e._count_look()
        e.acted += 1
        e._note_step(Command(CommandKind.CLICK, ref=i), None)
    assert e.looks == 20 and e._limit() == ""
    for _ in range(15):  # then looks that change nothing
        e._count_look()
    assert e._limit() == "looks"


def test_the_same_step_again_and_again_is_not_progress():
    """A type whose check never passes, repeated each look, still stops at the 15-look limit (test_verify_done)."""
    from backend.companion.autopilot.types import Command, CommandKind
    from backend.companion.engine import loop as eloop

    e = eloop.Engine.__new__(eloop.Engine)
    e.limits, e.looks, e.acted, e.work_credits, e._t0, e._clock = eloop.EngineLimits(), 0, 0, 0.0, 0.0, lambda: 1.0
    for _ in range(17):
        e._count_look()
        e.acted += 1
        e._note_step(Command(CommandKind.TYPE, ref=1, text="Pune"), None)
    assert e._limit() == "looks"


def test_every_task_still_stops_at_forty_looks():
    from backend.companion.engine import loop as eloop

    e = eloop.Engine.__new__(eloop.Engine)
    e.limits, e.looks, e.acted, e.work_credits, e._t0, e._clock = eloop.EngineLimits(max_commands=999), 0, 0, 0.0, 0.0, lambda: 1.0
    for _ in range(40):
        e._count_look()
        e.acted += 1
    assert e._limit() == "looks"


# -- typing is done only when the box holds the words (live, 23 Dec: "ok", and Amazon's search box stayed empty) --------
class Box:
    """The box's value through the platform's value_of: typing and set_value each work or not."""

    def __init__(self, w, monkeypatch, typed=True, settable=True, readable=True):
        self.value, self.set = "", []

        def keys(text):
            self.value += text if typed else ""

        def perform(element, action, value=None):
            self.set.append((action, value))
            self.value = value if settable else self.value
            return True
        monkeypatch.setattr(w, "typed", keys)
        monkeypatch.setattr(w.p, "perform", perform)
        monkeypatch.setattr(w.p, "value_of", lambda el: self.value if readable else None)


@pytest.mark.parametrize("typed,settable,readable,ok,changed,sets", [
    (True, True, True, True, True, 0),
    (False, True, True, True, True, 1),    # the keys were dropped: its value is set
    (False, False, True, False, None, 1),  # neither worked: not done
    (True, True, False, True, None, 0),    # can't be read: the next look tells, as before
])
@pytest.mark.parametrize("backend", ["mac", "win"])
async def test_typing_is_read_back_and_set_when_the_keys_did_not_land(installed, monkeypatch, backend, typed, settable,
                                                                      readable, ok, changed, sets):
    from backend.companion.autopilot.desktop.driver import TEXT_NOT_THERE

    w = installed(World(load("finder"), backend, 1.0))
    d = make(w)
    d.drive = True
    nothing_at_point(monkeypatch, d)
    b = Box(w, monkeypatch, typed, settable, readable)
    try:
        box = named(await d.observe(), "Name")
        r = await d.act(Command(CommandKind.TYPE, ref=box.ref, text="The Inner Game of Tennis"))
        assert (r.ok, r.changed, len(b.set)) == (ok, changed, sets)
        assert ok or r.reason == TEXT_NOT_THERE
        keys = next(s for s in w.shell.sent if s["kind"] == "keys")
        assert keys["pid"] == int(w.window["pid"])  # to the task's own app
    finally:
        await d.close()


def test_the_shell_is_told_which_app_the_keys_are_for(monkeypatch):
    from backend.companion.platform.shell import ShellClient

    c, sent = ShellClient.__new__(ShellClient), []
    monkeypatch.setattr(c, "request", lambda op, **a: sent.append((op, a)) or {"ok": True}, raising=False)
    assert c.input("keys", text="hi", pid=70)
    assert sent == [("type", {"text": "hi", "keys": True, "pid": 70})]


def test_a_formatted_value_still_holds_the_words():
    from backend.companion.autopilot.desktop.driver import _has_words

    assert _has_words("(987) 654-3210", "9876543210") and _has_words("a  b", "a b") and _has_words("=-", "=-")
    assert not _has_words("The Iner Gam", "The Inner Game") and not _has_words("", "x")
