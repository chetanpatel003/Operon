"""Several windows of one browser are normal (Chetan, 23 Dec: "there are multiple chrome sessions and this shouldn't be
a problem"). Live, eng-3133ae8105: Amazon opened in one Chrome window with another in front, a key had been pressed
while Oculiz was still planning, and the task stopped as "another tab or window". All faked: no real browser."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import ax, platform
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine import entry
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.platform.base import Windows
from tests.engine_fakes import DirectActor
from tests.test_uix_own_browser import URL, WIN, FakeBrowser, _driver

OTHER = dict(WIN, hwnd=99, title="Another Chrome window")


class Two(FakeBrowser):
    """Two windows of one browser: `front` is the one in front; show_window works unless `stuck`."""

    def __init__(self):
        super().__init__()
        self.shown, self.stuck = [], False

    def windows(self, area=None, point=None):
        both = [dict(WIN), dict(OTHER)]  # both open since before the task
        return Windows(front=dict(self.front), stack=both, popups=[], displays=self.displays())

    def show_window(self, window):
        self.shown.append(window["hwnd"])
        if not self.stuck:
            self.front = dict(WIN)
        return not self.stuck


@pytest.fixture
def two():
    p = Two()
    prev = platform.install(p)
    yield p
    platform.install(prev)


def driver():
    d = _driver()
    d.signals.watching = True
    return d


async def test_the_tasks_window_comes_forward_when_the_user_did_nothing(two):
    d = driver()
    two.front = dict(OTHER)
    obs = await d.observe()
    assert not d.pause_requested() and two.shown == [WIN["hwnd"]] and [c.name for c in obs.controls] == ["Play"]
    await d.act(Command(CommandKind.BACK))
    two.front = dict(OTHER)  # it comes forward again a moment later
    await d.observe()
    assert not d.pause_requested()
    await d.close()


async def test_a_window_that_will_not_come_forward_pauses_and_says_which(two):
    two.stuck = True
    d = driver()
    two.front = dict(OTHER)
    await d.observe()
    assert d.pause_requested()
    assert d.away_why == {"why": "front_window", "front": 99, "ours": WIN["hwnd"]}
    d.carry_on()
    assert d.away_why is None
    await d.close()


@pytest.mark.parametrize("acted", [False, True])
async def test_the_user_clicking_another_window_pauses(two, acted):
    d = driver()
    await d.observe()
    if acted:
        await d.act(Command(CommandKind.BACK))
    two.front = dict(OTHER)
    d.signals.on_event({"kind": "click", "x": 5, "y": 5})
    await d.observe()
    assert d.pause_requested() and d._away and two.shown == []
    await d.close()


async def test_a_key_counts_only_once_oculiz_has_acted(two):
    d = driver()
    d.signals.on_event({"kind": "key_pressed"})  # typing while Oculiz plans
    d.signals.carry_on()                         # the engine lets that go (loop.stopped)
    two.front = dict(OTHER)
    await d.observe()
    assert not d.pause_requested()
    await d.act(Command(CommandKind.BACK))
    d.signals.on_event({"kind": "key_pressed"})  # cmd+` to the other window
    two.front = dict(OTHER)
    await d.observe()
    assert d._away
    await d.close()


@pytest.mark.parametrize("change", ["the user went to another app", "no watch", "dry run"])
async def test_no_window_is_raised_when_it_should_not_be(two, change):
    d = driver()
    two.front = dict(OTHER)
    if change == "the user went to another app":  # one that came up by itself: bug 35, test_another_window_in_front.py
        two.front = dict(OTHER, pid=98)
        d.signals.on_event({"kind": "click", "x": 5, "y": 5})
    d.signals.watching = change != "no watch"
    d.may_raise = change != "dry run"
    await d.observe()
    assert d._away and two.shown == []
    await d.close()


@pytest.mark.parametrize("clicked", [False, True])
async def test_a_redirect_while_the_page_loads_is_not_the_user(two, monkeypatch, clicked):
    from backend.companion.autopilot.browser import driver as bdrv

    monkeypatch.setattr(bdrv, "SETTLE_POLL_S", 0)
    d = driver()
    pages = [URL, "https://signin.example/", "https://signin.example/"]

    def page(window, enable=False):
        return dict(two.page, url=pages.pop(0) if len(pages) > 1 else pages[0])
    two.browser_page = page
    if clicked:
        d.signals.on_event({"kind": "click", "x": 5, "y": 5})
    obs = await d.observe()
    assert d._away is clicked and obs.where == "https://signin.example/"
    if clicked:
        assert d.away_why["why"] == "host_change"
    await d.close()


def test_the_trace_says_which_check_and_which_windows(two):
    d = _driver()
    two.front = dict(OTHER)
    d._went_away("front_window")
    e = Engine(goal="x", driver=d, planner=None, host=None, actor=DirectActor(d))
    e.mode = Mode.DRIVE  # past its Settings row, which a test's fresh profile hasn't got
    assert e.stopped() and e._stop_reason == "takeover:tab"  # the line the user gets is the same
    rec = next(r for r in e.trace.records if r["event"] == "takeover")
    assert (rec["why"], rec["front"], rec["ours"]) == ("front_window", 99, WIN["hwnd"])


# -- the rebind: the window that shows the page ----------------------------------------------------------------------
A = {"hwnd": 1, "pid": 70, "process": "chrome", "app": "Google Chrome", "rect": [0, 0, 1000, 800], "title": "News"}
B = dict(A, hwnd=2, title="Amazon.in", rect=[50, 50, 1000, 800])
AMAZON = "https://www.amazon.in"


def plat(monkeypatch, pages, stack=(A, B)):
    p = SimpleNamespace(windows=lambda: SimpleNamespace(front=dict(stack[0]), stack=[dict(w) for w in stack]),
                        browser_page=lambda w: {"url": pages[w["hwnd"]]} if pages.get(w["hwnd"]) else None)
    monkeypatch.setattr(platform, "get", lambda: p)
    monkeypatch.setattr(entry, "PAGE_WINDOW_S", 0)


@pytest.mark.parametrize("pages, before, want", [
    ({1: "https://news.example/", 2: "https://www.amazon.in/"}, {1: "News", 2: "New tab"}, 2),
    ({1: "https://news.example/", 2: "https://www.amazon.in/?ref=nav"}, {1: "News"}, 2),  # a new window
    # an Amazon window from before is the user's own
    ({1: "https://news.example/", 2: "https://www.amazon.in/cart"}, {1: "News", 2: "Amazon.in"}, None),
    ({}, {1: "News", 2: "New tab"}, None),  # pages can't be read
])
async def test_of_several_windows_the_one_with_the_page_is_used(monkeypatch, pages, before, want):
    plat(monkeypatch, pages)
    got = await entry._page_window(SimpleNamespace(engine_titles=before), AMAZON)
    assert (got or {}).get("hwnd") == want


async def test_the_rebind_brings_that_window_forward_and_works_there(monkeypatch):
    plat(monkeypatch, {1: "https://news.example/", 2: "https://www.amazon.in/"})
    p, shown = platform.get(), []
    p.show_window = lambda w: shown.append(w["hwnd"]) or True
    turn = SimpleNamespace(engine_titles={1: "News", 2: "New tab"}, engine_opened_kind="browser",
                           engine_opened_url=AMAZON)

    async def drive(turn, host, mode):
        return None
    monkeypatch.setattr(entry, "_driver", drive)
    await entry._rebind(turn, None, Mode.DRIVE)
    assert shown == [2] and turn.engine_opened_hwnd == 2 and turn.engine_opened_url == ""


def test_two_windows_of_the_same_size_are_told_apart_by_title(monkeypatch):
    r = [0, 0, 1000, 800]
    wins = [{"rect": r, "AXTitle": "News - Google Chrome"}, {"rect": r, "AXTitle": "Amazon.in - Google Chrome"}]
    monkeypatch.setattr(ax, "_attr", lambda el, name: wins if name == "AXWindows" else None)
    monkeypatch.setattr(ax, "_read", lambda w: w)
    assert ax._window_for(None, r, "Amazon.in") is wins[1]
    assert ax._window_for(None, r) is wins[0]
