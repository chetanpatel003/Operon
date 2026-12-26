"""Act and Check: every action has one of four results, and only what was seen decides which.

changed: the page reacted; the planner plans from the look that shows it. arrived: it got there and nothing showed.
elsewhere / not sent: it didn't reach the target. unknown: it can't be told. A made-up page with a clock of its own:
each click has an effect that shows some time after it (or never), and says where the press landed. Fakes only."""

from __future__ import annotations

import time

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, CommandKind, Lane
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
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

    def receipt(self):
        return {"posted": self.posted, "down": self.lands, "up": self.lands}

    async def act(self, command):
        if command.kind in (CommandKind.CLICK, CommandKind.KEY):
            self.calls.append(("act", command))
            self.presses += 1
            if self.posted and self.lands in ("task", None):
                self.pressed_at = time.monotonic()
            return ActResult(ok=self.posted, changed=None, reason="" if self.posted else "off_window", ms=1)
        return await super().act(command)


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
