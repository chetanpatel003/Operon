"""Act and Check: every action has one of four results, and only what was seen decides which.

changed: the page reacted; the planner plans from the look that shows it. arrived: it got there and nothing showed.
elsewhere / not sent: it didn't reach the target. unknown: it can't be told. A made-up page with a clock of its own:
each click has an effect that shows some time after it (or never), and says where the press landed. Fakes only."""

from __future__ import annotations

import asyncio
import dataclasses
import time

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, CommandKind, Control, Lane, Observation
from backend.companion import platform
from backend.companion.engine import watch
from backend.companion.engine.loop import STOPPED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform.base import NoPlatform
from tests.engine_fakes import DirectActor, RecHost
from tests.test_engine_t1 import allow

SILENT = "NOTHING ON THE SCREEN CHANGED"
ELSEWHERE = "LANDED IN ANOTHER WINDOW"
NOT_SENT = "DID NOT REACH"
UNKNOWN = "CAN'T TELL"


class Page(FakeDriver):
    """`shows_s`: how long after a press its effect is on the page (None: never). `lands`: where the shell says the
    press went (task, oculiz, other), None when it can't say. `ticking`: a counter on the page changes at every look."""

    def __init__(self, shows_s=None, lands="task", ticking=False, posted=True, name="Open plans"):
        self.shows_s, self.lands, self.ticking, self.posted, self.name = shows_s, lands, ticking, posted, name
        self.pressed_at, self.presses, self.looks, self.keys = None, 0, 0, []
        super().__init__([Screen("before", self._controls(0), title="Home", where="https://shop.example/"),
                          Screen("after", [FakeControl("heading", "Plans"), FakeControl("button", "Back")],
                                 title="Plans", where="https://shop.example/plans")], lane=Lane.WEB)
        self.scope = type("Scope", (), {"window": {"pid": 70, "hwnd": 7}})()

    def _controls(self, n):
        clock = [FakeControl("text", f"Offer ends in {90 - n} s")] if self.ticking else []
        return [FakeControl("link", self.name), FakeControl("textbox", "Search"), *clock]

    async def observe(self):
        self.looks += 1
        if self.pressed_at is not None and self.shows_s is not None \
                and time.monotonic() - self.pressed_at >= self.shows_s:
            self.current = "after"
        if self.ticking and self.current == "before":
            self.screens["before"].controls[:] = self._controls(self.looks)
        return await super().observe()

    async def peek(self):
        self.looks += 1
        if self.ticking and self.current == "before":
            self.screens["before"].controls[:] = self._controls(self.looks)
        return tuple(c for c, _ in self._visible())

    async def act(self, command):
        if command.kind in (CommandKind.CLICK, CommandKind.KEY):
            self.calls.append(("act", command))
            self.presses += 1
            await asyncio.sleep(0.01)  # the target is shown: time for the second reading
            self.sending_at = time.monotonic()
            Shell.sent = self.posted and self.lands
            if self.posted and self.lands in ("task", None):
                self.pressed_at = time.monotonic()
            return ActResult(ok=self.posted, changed=None, reason="" if self.posted else "off_window", ms=1)
        return await super().act(command)


class Shell(NoPlatform):
    """The shell's receipt for the press, as the platform gives it."""
    sent, AT = None, {"task": [70, 7], "oculiz": [99, 1], "other": [12, 3]}

    def click_receipt(self):
        got, Shell.sent = Shell.sent, None
        return {"own": 99, "down": self.AT[got], "up": self.AT[got]} if got else None


@pytest.fixture(autouse=True)
def shell():
    Shell.sent = None
    prev = platform.install(Shell())
    yield
    platform.install(prev)


async def run(page, *replies, goal="open the plans page"):
    allow(Mode.DRIVE)
    p = ScriptedPlanner(list(replies))
    e = Engine(goal=goal, driver=page, planner=p, host=RecHost(), actor=DirectActor(page), mode=Mode.DRIVE)
    t = time.monotonic()
    await e.run()
    return e, p, time.monotonic() - t


def click(page):
    return f"click @{next(c.ref for c, _ in page._visible() if c.name == page.name)}\n"


@pytest.mark.parametrize("ticking", [False, True], ids=["a still page", "a page that always moves"])
@pytest.mark.parametrize("shows_s", [0.0, 0.7, 1.2])
async def test_changed_is_planned_from_the_page_that_shows_it(shows_s, ticking):
    page = Page(shows_s, ticking=ticking)
    _, p, _ = await run(page, click(page), 'done "Open."\n')
    assert [c.name for c in p.requests[1].observation.controls] == ["Plans", "Back"]
    assert f'"{page.name}" [done]' in p.requests[1].history and page.presses == 1


async def test_a_quick_page_is_not_kept_waiting():
    page = Page(0.0)
    _, _, took = await run(page, click(page), 'done "Open."\n')
    assert took < 1.0


@pytest.mark.parametrize("ticking", [False, True], ids=["a still page", "a page that always moves"])
async def test_arrived_and_nothing_seen_is_said_so_and_never_done(ticking):
    page = Page(None, ticking=ticking)
    _, p, took = await run(page, click(page), 'done "Nothing happened."\n')
    told = p.requests[1].history
    assert SILENT in told and f'"{page.name}" [done]' not in told and page.presses == 1 and took < 3.0


@pytest.mark.parametrize("lands", ["other", "oculiz"])
async def test_a_press_that_landed_elsewhere_is_said_so_and_not_called_unsent(lands):
    page = Page(None, lands=lands)
    _, p, _ = await run(page, click(page), 'done "It went to another window."\n')
    told = p.requests[1].history
    assert ELSEWHERE in told and NOT_SENT not in told and "[done]" not in told and page.presses == 1


async def test_a_press_that_was_never_posted_may_be_tried_again():
    page = Page(None, posted=False)
    _, p, _ = await run(page, click(page), 'done "It could not be pressed."\n')
    told = p.requests[1].history
    assert ELSEWHERE not in told and SILENT not in told and "[done]" not in told


async def test_with_no_receipt_and_nothing_seen_it_is_unknown_and_no_refusal():
    page = Page(None, lands=None)
    _, p, _ = await run(page, click(page), 'done "I can not tell."\n')
    told = p.requests[1].history
    assert UNKNOWN in told and "[done]" not in told and "[failed]" not in told and page.presses == 1


async def test_with_no_receipt_a_change_is_still_a_change():
    page = Page(0.7, lands=None)
    _, p, _ = await run(page, click(page), 'done "Open."\n')
    assert f'"{page.name}" [done]' in p.requests[1].history


async def test_the_same_silent_press_goes_at_most_once_more():
    page = Page(None)
    c = click(page)
    await run(page, c, c, c, c, 'done "It does not react."\n')
    assert page.presses == 2


async def test_the_same_press_again_is_dropped_when_the_page_has_changed_since():
    page = Page(1.9)  # after the wait, before the planner's next line is run
    c = click(page)

    class Late(ScriptedPlanner):
        async def stream(self, request):
            if len(self.requests) == 1:
                time.sleep(0.6)
            async for part in super().stream(request):
                yield part
    allow(Mode.DRIVE)
    p = Late([c, c, 'done "Open."\n'])
    await Engine(goal="open the plans page", driver=page, planner=p, host=RecHost(), actor=DirectActor(page),
                 mode=Mode.DRIVE).run()
    assert page.presses == 1 and [x.name for x in p.requests[-1].observation.controls] == ["Plans", "Back"]


@pytest.mark.parametrize("second", ["scroll down\n", 'type @2 "blue shoes"\n'])
async def test_what_changes_nothing_or_only_its_box_waits_for_no_reaction(second):
    page = Page(None)
    _, _, took = await run(page, second, 'done "Ok."\n')
    assert took < 1.0


async def test_focus_on_the_target_is_no_reaction():
    page = Page(0.9)
    page.screens["before"].controls[:] = page._controls(0)
    real = page.observe

    async def focused():
        obs = await real()
        if page.presses and page.current == "before":
            obs = dataclasses.replace(obs, controls=tuple(
                dataclasses.replace(c, state=c.state | {"focused"}) if c.role == "link" else c for c in obs.controls))
        return obs
    page.observe = focused
    _, p, _ = await run(page, click(page), 'done "Open."\n')
    assert [c.name for c in p.requests[1].observation.controls] == ["Plans", "Back"]


async def test_putting_the_cursor_in_a_box_waits_for_nothing():
    page = Page(None, name="Open plans")
    ref = next(c.ref for c, _ in page._visible() if c.role == "textbox")
    _, p, took = await run(page, f"click @{ref}\n", 'done "Ready."\n')
    assert took < 1.0 and '"Search" [done]' in p.requests[1].history


async def test_a_page_that_never_goes_quiet_is_gone_on_with(monkeypatch):
    monkeypatch.setattr(watch, "QUIET_S", 1.0)
    page = Page(0.0)
    real, n = page.observe, []

    async def restless():
        obs = await real()
        if page.current == "after":
            n.append(1)
            obs = dataclasses.replace(obs, title=f"Plans {len(n)}")
        return obs
    page.observe = restless
    _, p, took = await run(page, click(page), 'done "Open."\n')
    assert '[done]' in p.requests[1].history and took < 2.5


async def test_stop_ends_the_wait_at_once_and_pays_for_no_look(monkeypatch):
    monkeypatch.setattr(watch, "FIRST_S", 60.0)
    page = Page(None)
    allow(Mode.DRIVE)
    p = ScriptedPlanner([click(page), 'done "x"\n'])
    e = Engine(goal="open the plans page", driver=page, planner=p, host=RecHost(), actor=DirectActor(page), mode=Mode.DRIVE)
    task = asyncio.ensure_future(e.run())
    end = time.monotonic() + 5
    while (not page.presses or page.looks < 4) and time.monotonic() < end:
        await asyncio.sleep(0.01)
    assert page.presses == 1
    t = time.monotonic()
    e.stop()
    res = await asyncio.wait_for(task, 5)
    assert res.outcome == STOPPED and time.monotonic() - t < 1 and len(p.requests) == 1


async def test_a_silent_press_is_no_failure():
    page = Page(None)
    e, _, _ = await run(page, click(page), 'done "Nothing happened."\n')
    assert e._bad == 0 and e._misses == 0 and not e._failed


async def test_a_send_that_landed_elsewhere_needs_a_new_yes():
    page = Page(None, lands="other", name="Send")
    allow(Mode.DRIVE)
    p, host = ScriptedPlanner([click(page), click(page), 'done "x"\n']), RecHost()
    await Engine(goal="send the message", driver=page, planner=p, host=host, actor=DirectActor(page),
                 mode=Mode.DRIVE).run()
    assert len(host.cards) == page.presses == 2
    assert "already pressed once" in host.cards[1]


def _look(*controls, **kw):
    return Observation(lane=Lane.WEB, controls=controls, data_text="", ts=0.0,
                       **{"title": "Home", "where": "https://shop.example/", "window_id": "7", **kw})


def _c(name, x, y, **kw):
    return Control(ref=1, role=kw.pop("role", "link"), name=name, box=(float(x), float(y), 80.0, 20.0), **kw)


def test_only_what_both_readings_have_can_be_moving_by_itself():
    a, clock, only = _c("Plans", 0, 0), _c("89 s", 0, 40, role="text"), _c("Basket", 0, 80)
    mark = watch.Mark(_look(a, clock, only)).also([a, _c("88 s", 0, 40, role="text"), _c("Toolbar", 0, -30)])
    assert mark.moving == {(0, 40)}
    assert mark.shows_change(_look(a, _c("70 s", 0, 40, role="text"), only)) is False
    assert mark.shows_change(_look(a, clock)) is True  # the basket went: seen, though the second reading lacked it
    assert watch.Mark(_look(a)).also(None).moving == frozenset()


def test_a_page_is_settled_when_nearly_all_of_it_holds():
    many = [_c(f"Item {i}", 0, 20 * i) for i in range(20)]
    assert watch.settled(_look(*many), _look(*many[:-1], _c("70 s", 0, 380)))
    assert not watch.settled(_look(*many[:5]), _look(*many))
    assert not watch.settled(_look(*many), _look(*many, title="Plans")) and not watch.settled(_look(), _look())


async def test_the_second_reading_changes_nothing_the_driver_knows(monkeypatch):
    from backend.companion.autopilot.desktop.driver import DesktopDriver

    class Reads(NoPlatform):
        def snapshot(self, window, area, timeout=0.9, keep_unnamed=False):
            return [{"kind": "button", "name": "Play", "rect": [1, 2, 3, 4], "state": []}]
    platform.install(Reads())
    d = object.__new__(DesktopDriver)
    d.scope = type("Scope", (), {"window": {"pid": 70, "hwnd": 7, "rect": [0, 0, 9, 9]}})()
    before = dict(d.__dict__)
    assert [(c.name, c.box) for c in await d.peek()] == [("Play", (1.0, 2.0, 3.0, 4.0))] and d.__dict__ == before


class Search(Page):
    """A search box: typing shows its words at once, Enter opens the results `shows_s` later."""
    box = "Search"

    def _controls(self, n):
        return [c if c.role != "textbox" else FakeControl("textbox", self.box) for c in super()._controls(n)]

    async def act(self, command):
        if command.kind == CommandKind.TYPE:
            self.screens["before"].controls[1] = FakeControl("textbox", self.box, value=command.text)
            self.screens["before"].controls.append(FakeControl("button", "Clear"))
            return ActResult(ok=True, changed=True, reason="", ms=1)
        return await super().act(command)


@pytest.mark.parametrize("shows_s", [0.0, 0.9])
async def test_enter_after_typing_is_judged_by_what_the_enter_did(shows_s):
    page = Search(shows_s, lands=None)
    _, p, took = await run(page, 'type @2 "blue shoes"\nkey "Enter"\n', 'done "Searched."\n', goal="search blue shoes")
    assert [c.name for c in p.requests[1].observation.controls] == ["Plans", "Back"]
    assert page.presses == 1 and took < shows_s + 1.2  # one wait for the two, and only for as long as the page needs


async def test_an_enter_that_shows_nothing_is_not_called_done():
    page = Search(None, lands=None)
    _, p, took = await run(page, 'type @2 "blue shoes"\nkey "Enter"\n', 'done "x"\n', goal="search blue shoes")
    assert UNKNOWN in p.requests[1].history and page.presses == 1 and took < 3.0


async def test_lines_typed_one_after_another_are_never_held_back():
    page = Search(None, lands=None)
    line = 'type @2 "a line"\nkey "Enter"\n'
    await run(page, line, line, line, line, 'done "x"\n', goal="write four lines")
    assert page.presses == 4


BOX = (200.0, 200.0, 80.0, 20.0)


@pytest.mark.parametrize("now,moving,commits,want", [
    ({"title": "Plans"}, (), False, watch.CHANGED), ({"where": "https://shop.example/b"}, (), False, watch.CHANGED),
    ([(230, 240)], (), False, watch.CHANGED), ([(900, 700)], (), False, watch.ELSEWHERE),
    ([(230, 240)], ((230, 240),), False, watch.ELSEWHERE), ([], (), False, watch.ELSEWHERE),
    ({"title": "Plans"}, (), True, watch.UNKNOWN), ([], (), True, watch.ELSEWHERE)])
def test_landed_elsewhere_and_the_page_changed_all_the_same(now, moving, commits, want):
    """Only a clear change, not one that was going on already, makes it the press's; for a send or an order it never is."""
    mark = watch.Mark(_look(_c("Buy", 200, 200)), frozenset(moving))
    seen = _look(_c("Buy", 200, 200), **now) if isinstance(now, dict) else \
        _look(_c("Buy", 200, 200), *(_c("New", x, y) for x, y in now))
    for landed in ("other", "oculiz"):
        assert watch.result(mark.shows_change(seen), landed, watch.clear_change(mark, seen, BOX), commits) == want
    assert not watch.clear_change(mark, _look(_c("Buy", 200, 200), _c("New", 230, 240)), None)


async def test_a_send_that_landed_elsewhere_is_never_done_whatever_the_page_shows():
    page = Page(0.0, lands="other", name="Send")
    real = page.act

    async def act(command):  # the task's page goes on by itself
        r = await real(command)
        page.pressed_at = time.monotonic()
        return r
    page.act = act
    _, p, _ = await run(page, click(page), 'done "x"\n', goal="send the message")
    assert UNKNOWN in p.requests[1].history and "[done]" not in p.requests[1].history


@pytest.mark.parametrize("slow_s", [0.3, 5.0], ids=["back after the press", "never back"])
async def test_a_second_reading_that_comes_after_the_press_is_not_used(slow_s):
    """It would show the press's own doing as moving by itself, and a click that worked would be called silent."""
    page = Page(None)
    quick = page.peek

    async def slow():
        await asyncio.sleep(slow_s)
        return tuple(dataclasses.replace(c, name="Close plans") if c.role == "link" else c for c in await quick())
    page.peek = slow
    real_act, real_look = page.act, page.observe

    async def act(command):
        r = await real_act(command)
        await asyncio.sleep(0.4)  # the driver is still busy when that reading comes back
        return r

    async def observe():
        obs = await real_look()
        return dataclasses.replace(obs, controls=tuple(
            dataclasses.replace(c, name="Close plans") if c.role == "link" else c for c in obs.controls)) \
            if page.presses else obs
    page.act, page.observe = act, observe
    e, p, _ = await run(page, click(page), 'done "Open."\n')
    assert '"Open plans" [done]' in p.requests[1].history
    assert next(r for r in e.trace.records if r["event"] == "check")["moving"] == 0
    assert not [t for t in asyncio.all_tasks() if "_second_mark" in repr(t)]


async def test_an_action_that_is_cut_short_leaves_no_reading_behind():
    page, seen = Page(None), []

    async def slow():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            seen.append("let go")
            raise

    async def act(command):
        await asyncio.sleep(0.05)
        raise RuntimeError("taken over")
    page.peek, page.act = slow, act
    await run(page, click(page))
    await asyncio.sleep(0.01)
    assert seen == ["let go"]


async def test_a_screen_that_cant_be_read_is_unknown_and_never_held_against_the_press():
    page = Page(None)
    real = page.observe

    async def blind():
        obs = await real()
        return dataclasses.replace(obs, controls=()) if page.presses else obs
    page.observe = blind
    e, p, _ = await run(page, click(page), 'done "x"\n')
    assert UNKNOWN in p.requests[1].history and "[done]" not in p.requests[1].history and not e._unseen_presses


async def test_a_screen_that_can_be_read_again_in_time_is_judged_by_it():
    page = Page(0.0)
    real, n = page.observe, []

    async def blind():
        obs = await real()
        if page.presses and len(n) < 2:
            n.append(1)
            return dataclasses.replace(obs, controls=(), title="Home", where="https://shop.example/")
        return obs
    page.observe = blind
    _, p, _ = await run(page, click(page), 'done "Open."\n')
    assert '"Open plans" [done]' in p.requests[1].history


async def test_an_enter_that_is_only_a_new_line_is_neither_read_for_nor_judged(monkeypatch):
    monkeypatch.setattr(Search, "box", "Message body")
    page, reads = Search(None, lands=None), []

    async def peek():
        reads.append(1)
        return ()

    async def typing_in():
        return {"box": True, "secure": False, "name": "Message body", "page": ""}
    page.peek, page.typing_in = peek, typing_in
    e, _, _ = await run(page, 'type @2 "a line"\nkey "Enter"\n', 'done "x"\n', goal="write a line")
    assert page.presses == 1 and not reads and not [r for r in e.trace.records if r["event"] in ("check", "before_enter")]


async def test_the_reading_before_an_enter_is_timed_in_the_trace():
    page = Search(0.0, lands=None)
    e, _, _ = await run(page, 'type @2 "shoes"\nkey "Enter"\n', 'done "x"\n', goal="search shoes")
    got = [r for r in e.trace.records if r["event"] == "before_enter"]
    assert len(got) == 1 and got[0]["ms"] >= 0


async def test_a_repeat_hits_the_same_control_when_the_page_lists_it_in_another_order(monkeypatch):
    """The real browser driver. Two buttons of one name: their numbers go by their turn in the list. The fresh look before
    a repeat may list them the other way round with nothing on the page moved; the repeat still goes to the first one."""
    from tests.test_uix_own_browser import FakeBrowser, _driver

    class Rows(FakeBrowser):
        def __init__(self):
            super().__init__()
            self.controls = [{"kind": "text", "name": "Asha", "rect": [100, 200, 60, 24], "state": []},
                             {"kind": "button", "name": "Open", "rect": [300, 200, 60, 24], "state": []},
                             {"kind": "text", "name": "Ravi", "rect": [100, 300, 60, 24], "state": []},
                             {"kind": "button", "name": "Open", "rect": [300, 300, 60, 24], "state": []}]
            self.at, self.last = [], (0, 0)

        def element_at(self, px, py, full=False):
            for c in self.controls:
                x, y, w, h = c["rect"]
                if x <= px <= x + w and y <= py <= y + h:
                    return dict(c, pid=70)
            return {"kind": "page", "name": "", "rect": [0, 100, 1000, 700], "pid": 70}

        def input(self, kind, **a):
            if kind == "click" or a.get("what") == "click":
                self.at.append((a["x"], a["y"]))
                self.controls[1:2], self.controls[3:4] = self.controls[3:4], self.controls[1:2]
            return super().input(kind, **a)

    p = Rows()
    prev = platform.install(p)
    try:
        d = _driver()
        look = await d.observe()
        ref = next(c.ref for c in look.controls if c.name == "Open" and c.box[1] == 200)
        allow(Mode.DRIVE)
        plan = ScriptedPlanner([f"click @{ref}\n", "x", 'done "x"\n'])

        class Same(ScriptedPlanner):
            async def stream(self, request):  # it asks for the very control it asked for first, by today's number
                if len(self.requests) == 1:
                    now = next(c.ref for c in request.observation.controls if c.name == "Open" and c.box[1] == 200)
                    self.replies = [self.replies[0], f"click @{now}\n", self.replies[2]]
                    p.controls[1:2], p.controls[3:4] = p.controls[3:4], p.controls[1:2]  # before the fresh look
                async for part in super().stream(request):
                    yield part
        plan = Same(list(plan.replies))
        await Engine(goal="open Asha's row", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                     mode=Mode.DRIVE).run()
        await d.close()
    finally:
        platform.install(prev)
    assert [y for _, y in p.at] == [212, 212], p.at
