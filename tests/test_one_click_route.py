"""One way to click in the shell. A plain click used to have its own: no click count, and never a look at which app is in
front. Now it is the pointer's click, and says when it wasn't sent because another app was in front. Fakes only."""

from __future__ import annotations

import pytest

from backend.companion import escalate, platform
from backend.companion.autopilot import errors
from backend.companion.platform.base import NotAttempted
from backend.companion.platform.shell import ShellClient


def _shell(monkeypatch, reply):
    s, sent = object.__new__(ShellClient), []
    s._receipt = None
    monkeypatch.setattr(s, "request", lambda op, **a: sent.append((op, a)) or reply)
    return s, sent


def test_the_click_names_its_app_and_an_old_call_without_one_still_works(monkeypatch):
    s, sent = _shell(monkeypatch, {"ok": True})
    assert s.input("click", x=1, y=2, pid=70) and s.input("click", x=1, y=2)
    assert sent == [("click", {"x": 1.0, "y": 2.0, "pid": 70}), ("click", {"x": 1.0, "y": 2.0})]


def test_a_click_that_was_never_posted_is_told_apart_from_one_that_failed(monkeypatch):
    s, _ = _shell(monkeypatch, {"ok": False, "click": {"posted": False}})
    with pytest.raises(NotAttempted):
        s.input("click", x=1, y=2, pid=70)
    s, _ = _shell(monkeypatch, {"ok": False, "error": "no reply"})  # it may have gone: never sent again
    assert s.input("click", x=1, y=2, pid=70) is False


class Shell:
    """The shell: `behind` presses are answered "another app is in front", then the window is there."""

    def __init__(self, behind=0, comes=True):
        self.calls, self.behind, self.comes, self.raised = [], behind, comes, 0

    def input(self, kind, **a):
        self.calls.append(a)
        if a.get("pid") and self.behind:
            raise NotAttempted("another app is in front")
        return True

    def bring(self, P, scope, check):
        self.raised += 1
        if self.comes:
            self.behind = 0
        return self.comes


async def _click(monkeypatch, shell, halted="", left=False, watching=True, on_top=True, weighty=False):
    from backend.companion.autopilot.desktop.driver import DesktopDriver

    d = object.__new__(DesktopDriver)
    d.scope, d.weighty = type("S", (), {"window": {"pid": 70, "hwnd": 7}})(), weighty
    paused = []
    d.signals = type("G", (), {"watching": watching, "pause": lambda self, why: paused.append(why)})()
    monkeypatch.setattr(d, "_halted", lambda: halted, raising=False)
    monkeypatch.setattr(d, "_still_away", lambda: left, raising=False)
    monkeypatch.setattr(escalate, "bring_forward", shell.bring)
    monkeypatch.setattr(escalate, "on_top", lambda *a: on_top)
    why = await d._press_at(shell, 10, 20)
    assert bool(paused) == left
    return why


WITH, WITHOUT = {"x": 10, "y": 20, "pid": 70}, {"x": 10, "y": 20}


async def test_a_window_in_front_gets_one_press(monkeypatch):
    s = Shell()
    assert await _click(monkeypatch, s, weighty=True) == "" and s.calls == [WITH] and not s.raised


@pytest.mark.parametrize("weighty", [False, True])
async def test_a_window_covered_by_one_that_came_by_itself_is_raised_and_pressed_once(monkeypatch, weighty):
    s = Shell(behind=1)
    assert await _click(monkeypatch, s, weighty=weighty) == "" and s.raised == 1
    assert s.calls == [WITH, WITH]  # the first was never posted


@pytest.mark.parametrize("halted,left", [(errors.PAUSED, False), (errors.STOPPED, False), ("", True)])
async def test_where_the_user_went_nothing_is_raised_or_pressed(monkeypatch, halted, left):
    s = Shell(behind=1)
    assert await _click(monkeypatch, s, halted=halted, left=left) == (halted or errors.PAUSED)
    assert s.raised == 0 and s.calls == [WITH]


@pytest.mark.parametrize("watching", [True, False], ids=["it won't come", "can't tell who did it"])
@pytest.mark.parametrize("on_top,weighty,sent", [(True, False, True), (True, True, False), (False, False, False),
                                                 (None, False, False)])
async def test_behind_an_ordinary_click_goes_only_onto_the_tasks_window(monkeypatch, watching, on_top, weighty, sent):
    s = Shell(behind=1, comes=False)
    why = await _click(monkeypatch, s, watching=watching, on_top=on_top, weighty=weighty)
    assert (why == "") == sent and s.calls == [WITH] + [WITHOUT] * sent and s.raised == watching
    assert sent or why == errors.OFF_WINDOW


async def test_a_click_that_failed_is_never_sent_again(monkeypatch):
    s = Shell()
    s.input = lambda kind, **a: s.calls.append(a) or False
    assert await _click(monkeypatch, s) == errors.NOT_SUPPORTED and len(s.calls) == 1


@pytest.mark.parametrize("name,goal,weighty", [("Open plans", "open the plans", False),
                                                      ("Send", "send the message", True),
                                                      ("Delete account", "delete my account", True)])
async def test_the_engine_says_which_press_cant_be_taken_back(name, goal, weighty):
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost
    from tests.test_engine_t1 import allow

    allow(Mode.DRIVE)
    d, seen = FakeDriver([Screen("s", [FakeControl("button", name)], title="Shop", where="https://shop.example/")]), []
    d.weighty, real = False, d.act

    async def act(cmd):
        seen.append(d.weighty)
        return await real(cmd)
    d.act = act
    await Engine(goal=goal, driver=d, planner=ScriptedPlanner(["click @1\n", 'done "x"\n']), host=RecHost(),
                 actor=DirectActor(d), mode=Mode.DRIVE).run()
    assert seen[:1] == [weighty]


def test_a_click_that_wasnt_posted_leaves_no_receipt_not_even_an_earlier_one(monkeypatch):
    s, _ = _shell(monkeypatch, {"ok": True, "click": {"down": [70, 7]}})
    assert s.input("click", x=1, y=2, pid=70)  # its receipt isn't fetched
    monkeypatch.setattr(s, "request", lambda op, **a: {"ok": False, "click": {"posted": False}})
    with pytest.raises(NotAttempted):
        s.input("click", x=1, y=2, pid=70)
    assert s.click_receipt() is None


async def _engine(page, replies, actor=None):
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost
    from tests.test_engine_t1 import allow

    allow(Mode.DRIVE)
    e = Engine(goal="open the plans", driver=page, planner=ScriptedPlanner(replies), host=RecHost(),
               actor=actor or DirectActor(page), mode=Mode.DRIVE)
    await e.run()
    return e


async def test_a_click_that_wasnt_posted_is_no_press_to_watch():
    from tests.test_act_and_check import Page, Shell as Receipts

    prev = platform.install(Receipts())
    try:
        page = Page(None, posted=False)
        e = await _engine(page, ["click @1\n", 'done "x"\n'])
    finally:
        platform.install(prev)
    assert e._press is None and not [r for r in e.trace.records if r["event"] in ("check", "sent")]
    assert "off_window" in e.planner.requests[1].history


@pytest.mark.parametrize("how", ["raises", "is declined"])
async def test_the_weight_never_outlives_its_command(how):
    from backend.companion.autopilot.types import ActResult
    from tests.test_act_and_check import Page

    page, seen = Page(None, name="Send"), []
    page.weighty = False

    async def actor(cmd, ctl, obs, confirmed):
        seen.append(page.weighty)
        if how == "raises":
            raise RuntimeError("taken over")
        return ActResult(ok=False, changed=None, reason="declined", ms=0)  # the driver was never asked
    try:
        await _engine(page, ["click @1\n", 'done "x"\n'], actor)
    except RuntimeError:
        pass
    assert seen[0] is True and page.weighty is False


async def test_a_window_raised_before_the_press_leaves_the_second_reading_where_it_was(monkeypatch):
    """sending_at is when the pointer set out; raising the window and pressing again doesn't move it."""
    from backend.companion.autopilot.desktop.driver import DesktopDriver

    d, s = object.__new__(DesktopDriver), Shell(behind=1)
    d.scope, d.weighty, d.sending_at = type("S", (), {"window": {"pid": 70, "hwnd": 7}})(), False, 123.0
    d.signals = type("G", (), {"watching": True})()
    monkeypatch.setattr(d, "_halted", lambda: "", raising=False)
    monkeypatch.setattr(d, "_still_away", lambda: False, raising=False)
    monkeypatch.setattr(escalate, "bring_forward", s.bring)
    assert await d._press_at(s, 10, 20) == "" and len(s.calls) == 2 and d.sending_at == 123.0
