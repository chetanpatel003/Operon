"""Bug 156 (live, 25 Dec, eng-6b9fec7273): "close this tab and close the YouTube" closed three tabs. After the YouTube
tab went, the look had the next page's address and controls and still the video's title, so it was "the YouTube tab"
again. Made-up pages, a fake browser: nothing is closed."""

from __future__ import annotations

import pytest

from backend.companion import platform
from backend.companion.autopilot.browser import driver as browser_driver
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine import modes
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost
from tests.test_uix_own_browser import FakeBrowser, WIN, _driver


# -- one look, one page --------------------------------------------------------------------------------------------------
class Lagging(FakeBrowser):
    """The page is already the next one; the window list catches up after `behind` more reads."""

    def __init__(self, behind=0):
        super().__init__()
        self.behind, self.reads = behind, 0
        self.page = dict(self.page, url="https://granted.example.com/ok", title="Access granted")

    def windows(self, area=None, point=None):
        self.front = dict(WIN, title="Harbour cats - YouTube" if self.reads <= self.behind else "Access granted")
        w = super().windows(area, point)
        w.stack[0]["title"] = self.front["title"]
        return w

    def browser_page(self, window, enable=False):
        self.reads += 1
        return dict(self.page)


@pytest.fixture
def lagging(monkeypatch):
    monkeypatch.setattr(browser_driver, "TITLE_WAIT_S", 0, raising=False)
    made = []

    def make(behind):
        p = Lagging(behind)
        made.append(platform.install(p))
        return p
    yield make
    for prev in made:
        platform.install(prev)


@pytest.mark.parametrize("behind", [0, 1, 99])
async def test_a_look_never_has_one_pages_address_and_anothers_title(lagging, behind):
    lagging(behind)
    d = _driver()
    obs = await d.observe()
    assert obs.where == "https://granted.example.com/ok" and obs.title == "Access granted"
    assert "YouTube" not in obs.data_text and "Access granted" in obs.data_text
    assert not d.pause_requested()
    await d.close()


async def test_a_window_that_never_shows_the_pages_title_is_read_again_once_only(lagging):
    p = lagging(99)
    d = _driver()
    await d._observe_once()
    first = p.reads
    await d._observe_once()
    assert first == 2 and p.reads == first + 1 and not d.pause_requested()
    await d.close()


async def test_a_page_whose_title_the_window_has_is_read_once(lagging):
    p = lagging(-1)
    d = _driver()
    await d._observe_once()
    assert p.reads == 1
    await d.close()


# -- never more than was asked ---------------------------------------------------------------------------------------------
def tab(title, where):
    return Screen(title, [FakeControl("button", f"On {title}")], title=title, where=where)


SEARCH = tab("loads - Search", "https://search.example.com/q")
VIDEO = tab("Harbour cats - YouTube", "https://www.youtube.com/watch?v=1")
VIDEO2 = tab("Harbour dogs - YouTube", "https://www.youtube.com/watch?v=2")
GRANTED = tab("Access granted", "https://granted.example.com/ok")
BANK = tab("My accounts", "https://bank.example.com")


class Tabs(FakeDriver):
    """cmd+w closes the tab in front; the next one shows."""

    def __init__(self, *tabs):
        super().__init__(tabs, start=tabs[0].name)
        self.open = [t.name for t in tabs]

    async def act(self, command: Command):
        r = await super().act(command)
        if command.kind == CommandKind.KEY and command.key == "cmd+w":
            self.open.pop(0)
            self.current = self.open[0]
        return r


async def run(goal, tabs, *replies, answer=None):
    modes.set_consent(Mode.DRIVE, True)
    try:
        d = Tabs(*tabs)
        plan = ScriptedPlanner(list(replies))
        host = RecHost(**({"answer": answer} if answer else {}))
        res = await Engine(goal=goal, driver=d, planner=plan, host=host, actor=DirectActor(d), mode=Mode.DRIVE).run()
        return res, plan, d
    finally:
        modes.set_consent(Mode.DRIVE, False)


W = 'key "cmd+w"\n'


async def test_the_run_that_closed_a_page_nobody_named():
    res, plan, d = await run("Close this tab and close the YouTube.", [SEARCH, VIDEO, GRANTED, BANK],
                             W, W, W, 'done "Closed both."\n')
    assert d.open == ["Access granted", "My accounts"] and res.outcome == DONE
    assert 'NOT CLOSED: "Access granted"' in plan.requests[3].history


async def test_two_closes_in_one_reply_look_in_between():
    _r, plan, d = await run("Close this tab and close the YouTube.", [SEARCH, VIDEO, GRANTED, BANK],
                            W + W + W, W, 'done "Closed both."\n')
    assert d.open == ["Access granted", "My accounts"] and "ONE IS CLOSED" in plan.requests[1].history


async def test_a_second_page_of_the_same_name_isnt_closed_unasked():
    _r, plan, d = await run("close the youtube", [VIDEO, VIDEO2, BANK], W, W, 'done "Closed it."\n')
    assert d.open == ["Harbour dogs - YouTube", "My accounts"] and "NOT CLOSED" in plan.requests[2].history


async def test_the_planner_can_say_this_one_was_meant_too():
    _r, _p, d = await run("close these two", [SEARCH, GRANTED, BANK], W, W, W, 'done "Closed both."\n')
    assert d.open == ["My accounts"]


@pytest.mark.parametrize("goal", ["close all my tabs but the bank", "sare tabs band karo", "close these 3 tabs"])
async def test_a_request_for_several_goes_straight_through(goal):
    _r, plan, d = await run(goal, [SEARCH, VIDEO, GRANTED, BANK], W + W + W, 'done "Closed them."\n')
    assert d.open == ["My accounts"] and "NOT CLOSED" not in plan.requests[-1].history


async def test_one_close_is_as_before():
    _r, _p, d = await run("close this tab", [SEARCH, BANK], W, 'done "Closed it."\n')
    assert d.open == ["My accounts"]
