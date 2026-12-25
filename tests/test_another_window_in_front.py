"""Bugs 35 and 36: another app's window in front of the task's, with the user doing nothing, is not the user going
elsewhere (it is got past, or named); and every way that raises the task's window goes through escalate.bring_forward.
Fakes only: no real window, no real input."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import escalate, platform
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine.loop import FAILED, STOPPED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform.base import Windows
from backend.companion.platform.shared import cover_of
from tests.engine_fakes import DirectActor, RecHost
from tests.test_desktop_driver import Turn, fast  # noqa: F401  (fixture)
from tests.test_engine_t1 import allow
from tests.test_uix_own_browser import URL, WIN, FakeBrowser, _driver

CALL = {"hwnd": 501, "pid": 98, "app": "Quarkle", "process": "quarkle", "title": "Call with Asha",
        "rect": [0, 0, 1000, 800]}
CLICK = {"kind": "click", "x": 5, "y": 5}
KEY = {"kind": "key_pressed"}


class Desk(FakeBrowser):
    """The task's browser window and another app's. `movable`: show_window gets the task's in front; `gone`: the task's
    window is not on the screen (another Space, minimised); `floating`: the other window is kept above every app."""

    def __init__(self):
        super().__init__()
        self.shown, self.movable, self.gone, self.floating, self.deaf = [], True, False, False, 0

    def windows(self, area=None, point=None):
        stack = ([dict(CALL)] if self.front["hwnd"] == CALL["hwnd"] else []) + ([] if self.gone else [dict(WIN)])
        return Windows(front=dict(self.front), stack=stack, popups=[], displays=self.displays(), under=dict(self.front))

    def covering(self, window, point=None):
        over = [dict(CALL, floating=self.floating, level=3 if self.floating else 0)]
        return cover_of(over if self.front["hwnd"] == CALL["hwnd"] else [], self.front, window, point)

    def show_window(self, window):
        self.shown.append(window["hwnd"])
        if self.movable:
            self.front = dict(WIN)
        return True  # as the Mac's: activating the app went through, whatever is in front afterwards

    def input(self, kind, **args):
        if self.deaf:
            self.deaf -= 1
            return False
        return super().input(kind, **args)


@pytest.fixture
def desk():
    p = Desk()
    prev = platform.install(p)
    yield p
    platform.install(prev)


def driver(engine=True):
    d = _driver()
    d.signals.watching = True
    d.hand_to_user = not engine  # as entry sets it for the engine
    return d


# -- 35: nobody touched anything -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("acted", [False, True])
@pytest.mark.parametrize("engine", [False, True])
async def test_a_window_that_came_up_by_itself_is_got_past(desk, acted, engine):
    d = driver(engine)
    await d.observe()
    if acted:
        await d.act(Command(CommandKind.BACK))
    desk.front = dict(CALL)
    obs = await d.observe()
    assert not d.pause_requested() and desk.shown == [WIN["hwnd"]]
    assert [c.name for c in obs.controls] == ["Play"] and obs.where == URL
    await d.close()


@pytest.mark.parametrize("floating", [False, True])
async def test_one_that_stays_is_named_and_nothing_under_it_is_listed(desk, floating):
    d = driver()
    await d.observe()
    desk.front, desk.movable, desk.floating = dict(CALL), False, floating
    for look in (1, 2):
        obs = await d.observe()
        assert not d.pause_requested() and obs.controls == () and d.blank["why"] == "not_front"
        assert (d.covered["app"], d.covered["floating"]) == ("Quarkle", floating)
        assert len(desk.shown) == (1 if floating else look)  # one try a look; one in all when it can't be put behind
    desk.front = dict(WIN)  # the call ended
    obs = await d.observe()
    assert not d.pause_requested() and obs.controls and d.covered is None and d.blank is None
    await d.close()


async def test_the_first_look_does_not_wait_on_a_covered_page(desk):
    d = driver()
    desk.front, desk.movable = dict(CALL), False
    await d.observe()
    assert len(desk.shown) == 1
    await d.close()


async def test_the_older_autopilot_still_pauses_when_it_stays(desk):
    d = driver(engine=False)
    desk.front, desk.movable = dict(CALL), False
    await d.observe()
    assert d.pause_requested() and d.away_why["why"] == "front_window"
    await d.close()


# -- 35: the user's own switch --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("acted", [False, True])
@pytest.mark.parametrize("event", [CLICK, KEY], ids=["click", "key"])
@pytest.mark.parametrize("cleared", [False, True])
async def test_the_users_own_switch_still_pauses(desk, acted, event, cleared):
    d = driver()
    await d.observe()
    if acted:
        await d.act(Command(CommandKind.BACK))
    d.signals.on_event(event)
    if cleared:
        d.signals.carry_on()  # the engine lets a key go while it is still planning (loop.stopped)
    desk.front = dict(CALL)
    await d.observe()
    assert d._away and d.away_why == {"why": "front_window", "front": CALL["hwnd"], "ours": WIN["hwnd"]}
    assert desk.shown == []
    await d.close()


async def test_a_mouse_that_took_over_pauses(desk):
    d = driver()
    await d.observe()
    d.signals.pause("mouse")
    desk.front = dict(CALL)
    await d.observe()
    assert d._away and desk.shown == []
    await d.close()


@pytest.mark.parametrize("why", ["no watch", "dry run", "another space", "nothing in front"])
async def test_when_it_cannot_be_told_it_is_as_before(desk, why):
    d = driver()
    await d.observe()
    desk.front = dict(CALL) if why != "nothing in front" else {"hwnd": 0, "pid": 0}
    d.signals.watching, d.may_raise, desk.gone = why != "no watch", why != "dry run", why == "another space"
    await d.observe()
    assert d._away and desk.shown == []
    await d.close()


async def test_after_carry_on_an_old_key_is_forgotten(desk):
    d = driver()
    await d.observe()
    d.signals.on_event(KEY)
    desk.front = dict(CALL)
    await d.observe()
    assert d._away
    d.carry_on()
    await d.observe()
    assert not d.pause_requested() and desk.front["hwnd"] == WIN["hwnd"]
    await d.close()


@pytest.mark.parametrize("own", [{"process": "oculiz"}, {"app": "Oculiz", "process": ""}])
async def test_oculiz_itself_is_never_another_apps_window(desk, own):
    d = driver()
    await d.observe()
    desk.front = dict(CALL, **own)
    assert d._came_by_itself() == "" and not d._to_front() and desk.shown == []
    await d.close()


# -- 35: in the engine ----------------------------------------------------------------------------------------------------
def engine(d, replies):
    allow(Mode.DRIVE)
    return Engine(goal="play the newest one", driver=d, planner=ScriptedPlanner(replies), host=RecHost(),
                  actor=DirectActor(d), mode=Mode.DRIVE)


async def test_the_engine_tells_the_planner_then_the_user(desk):
    d = driver()
    desk.front, desk.movable = dict(CALL), False
    e = engine(d, ['step "Look"\n'] * 4)
    res = await e.run()
    assert "Quarkle" in e.planner.requests[0].history
    assert res.outcome == FAILED and res.line.startswith("Quarkle's window is in front of ")
    assert not [r for r in e.trace.records if r["event"] == "takeover"]


async def test_the_engine_still_stops_when_the_user_goes_there(desk):
    d = driver()
    e = engine(d, ["back\n", 'done "ok"\n'])
    act = d.act

    async def then_the_user_clicks(cmd):
        r = await act(cmd)
        d.signals.on_event(CLICK)
        desk.front = dict(CALL)
        return r
    d.act = then_the_user_clicks
    res = await e.run()
    assert res.outcome == STOPPED and str(e._stop_reason).startswith("takeover") and desk.shown == []


# -- 36: a key the shell refused --------------------------------------------------------------------------------------------
def desktop():
    d = DesktopDriver(Turn(), dict(WIN), poll=False, watch=False)
    return d


@pytest.mark.parametrize("make", [_driver, desktop], ids=["browser", "desktop"])
async def test_a_refused_key_is_sent_again_only_once_its_window_is_in_front(desk, make):
    d = make()
    desk.deaf = 1
    assert await d._send_key(what="key", key="pagedown", pid=70)
    assert desk.shown == [WIN["hwnd"]] and len(desk.inputs) == 1
    desk.front, desk.movable, desk.deaf = dict(CALL), False, 1  # show_window says yes, the other one is still in front
    assert not await d._send_key(what="key", key="pagedown", pid=70)
    assert len(desk.inputs) == 1
    await d.close()


@pytest.mark.parametrize("make", [_driver, desktop], ids=["browser", "desktop"])
async def test_refused_keys_do_not_wait_on_a_floating_window_again(desk, make):
    d = make()
    desk.front, desk.movable, desk.floating = dict(CALL), False, True
    for _ in range(3):
        desk.deaf = 1
        assert not await d._send_key(what="key", key="pagedown", pid=70)
    assert len(desk.shown) == 1 and desk.inputs == []
    await d.close()


# -- 36: where a control is pressed --------------------------------------------------------------------------------------------
RECT = [100, 300, 60, 24]


def held(desk, **k):
    return SimpleNamespace(scope=SimpleNamespace(window=dict(WIN), already_open=set(), stuck_under=None, **k))


def test_a_covered_control_is_uncovered_then_pressed(desk):
    desk.front = dict(CALL)
    assert escalate.press_point(held(desk), RECT) == (130, 312) and desk.shown == [WIN["hwnd"]]


@pytest.mark.parametrize("floating,tries", [(True, 1), (False, 3)])
def test_every_way_of_one_step_asks_a_floating_window_once(desk, floating, tries):
    desk.front, desk.movable, desk.floating = dict(CALL), False, floating
    host = held(desk)
    for _ in range(3):
        assert escalate.press_point(host, RECT) == (130, 312)
    assert len(desk.shown) == tries
    assert not escalate.bring_on_top(host.scope, 130, 312)
    assert len(desk.shown) == (1 if floating else 4)  # the same memory as the check before the press


class Seen(Desk):
    """As the Mac: the ordinary window under the point, and apart from it what floats there (bug 34)."""

    def windows(self, area=None, point=None):
        W = super().windows(area, point)
        W.under.clear()
        W.under.update(WIN)
        return W

    def floating_at(self, window, point):
        return point[0] < self.edge


@pytest.mark.parametrize("edge,point", [(1000, (130, 312)), (131, None)])
def test_nothing_is_raised_when_only_a_floating_window_is_over_it(edge, point):
    p = Seen()
    p.front, p.edge = dict(CALL), edge
    prev = platform.install(p)
    try:
        host = held(p)
        at = escalate.press_point(host, RECT)
        assert at == point if point else at[0] >= edge  # the part of it that shows, when some does
        assert escalate.bring_on_top(host.scope, *at) is (point is None)
        assert p.shown == []
        assert escalate.only_a_float_covers(p, host.scope, *at) is (point is not None)
    finally:
        platform.install(prev)


def test_a_control_in_sight_raises_nothing(desk):
    assert escalate.press_point(held(desk), RECT) == (130, 312) and desk.shown == []


def test_only_one_place_raises_the_tasks_window():
    """The task's window is raised by bring_forward alone, in the ladder and in both drivers."""
    import inspect

    from backend.companion.autopilot.browser import driver as browser
    from backend.companion.autopilot.desktop import driver as desk_driver

    assert inspect.getsource(escalate).count(".show_window(") == 1
    assert not [m.__name__ for m in (browser, desk_driver) if "show_window" in inspect.getsource(m)]
