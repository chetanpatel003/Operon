"""PR C (fix/own-browser-live): what Chetan's first real run of PR B showed (14 Dec 2026). Fakes only.

1. The factory's open of the site the words name asked on a card (the gate's out_of_scope): the F237 site rules are
   seeded only when the loop starts, after it. 2. Chrome shows its page to Accessibility only with
   AXManualAccessibility on, and the factory read the page before setting it: never bound. 3. Typing into a search
   box that re-renders (its fingerprint changes, focus stays) was "couldn't tell", so Enter was never pressed."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion.autopilot import verify
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Control, Lane, Observation
from tests.test_desktop_driver import Turn, fast  # noqa: F401
from tests.test_uix_own_browser import URL, FakeBrowser, OpenHost

GOAL = "play latest spider man trailer on youtube"


class ChromeLike(FakeBrowser):
    """Chrome: no web area in the Accessibility tree until AXManualAccessibility is on."""

    def browser_page(self, window, enable=False):
        return super().browser_page(window, enable) if self.accessibility_was else None


@pytest.fixture
def chrome():
    from backend.companion import platform

    p = ChromeLike()
    prev = platform.install(p)
    yield p
    platform.install(prev)


def _turn(goal=GOAL):
    from backend.companion import tasks

    t = Turn()
    t.user_text, t.answer = goal, None  # a card would hang: answer None, the test fails on the card itself
    t.task = tasks.TaskRecord(goal, "autopilot")
    return t


async def _factory(turn, host, wait_s=0.5):
    from backend.companion.autopilot import turn as ap_turn

    return await asyncio.wait_for(
        ap_turn._own_browser_driver(turn, host, sleep=lambda s: asyncio.sleep(0), wait_s=wait_s), 5)


# -- 1. the site the words name opens with no card ------------------------------------------------------------------
async def test_the_factorys_open_of_the_named_site_asks_nothing(chrome):
    turn = _turn()
    host = OpenHost(on_open=lambda u: chrome.page.update(url=u))
    d = await _factory(turn, host)
    assert turn.of("confirm") == [] and host.opened == ["https://www.youtube.com"]
    assert isinstance(d, BrowserDriver)
    await d.close()


async def test_a_site_the_words_dont_name_still_asks(chrome):
    """Seeding is the words' sites only: the task's page from elsewhere still goes through the gate's card."""
    from types import SimpleNamespace

    from backend.companion import convlog

    convlog.LOG.clear()
    turn = _turn("play the latest one")
    convlog.write(SimpleNamespace(turn_id="w1", task=turn.task, front=None,
                                  done=[convlog.Done("open_url", "https://vidstream.example/latest", "ok")]),
                  words="play the latest one", source="typed", lane="autopilot", said=[])
    turn.answer = "cancel"
    host = OpenHost()
    chrome.page = dict(chrome.page, url="https://mybank.example/")
    assert await _factory(turn, host) is None
    assert len(turn.of("confirm")) == 1 and host.opened == []


# -- 2. Chrome's page read with AXManualAccessibility on ---------------------------------------------------------------
async def test_chrome_is_read_with_the_switch_on_and_the_driver_puts_it_back(chrome):
    turn = _turn()
    d = await _factory(turn, OpenHost(on_open=lambda u: chrome.page.update(url=u)))
    assert isinstance(d, BrowserDriver) and chrome.accessibility_was is True
    await d.close()
    assert chrome.accessibility_was is False and chrome.manual[-1] is False
    assert chrome.manual.count(True) == 1  # set once, by the factory; the driver didn't set it again


async def test_not_bound_puts_the_switch_back_and_says_why(chrome):
    turn = _turn()
    chrome.page = dict(chrome.page, url="https://mybank.example/")  # another site stays in front
    assert await _factory(turn, OpenHost()) is None
    assert chrome.accessibility_was is False
    assert turn.tr.rec["browser"]["miss"] == "other_host"


@pytest.mark.parametrize("setup,code", [
    (lambda p: p.front.update(bundle_id="org.mozilla.firefox", app="Firefox"), "front_not_supported"),
    (lambda p: setattr(p, "page", None), "page_unreadable"),
])
async def test_the_miss_codes(chrome, setup, code):
    setup(chrome)
    turn = _turn()
    assert await _factory(turn, OpenHost()) is None
    assert turn.tr.rec["browser"]["miss"] == code and chrome.accessibility_was is False


async def test_put_back_even_when_the_wait_is_cancelled(chrome):
    turn = _turn()
    chrome.page = dict(chrome.page, url="https://mybank.example/")
    from backend.companion.autopilot import turn as ap_turn

    task = asyncio.ensure_future(ap_turn._own_browser_driver(turn, OpenHost(), sleep=lambda s: asyncio.sleep(0.05),
                                                             wait_s=10))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert chrome.accessibility_was is False


# -- 3. typing into a field that re-renders --------------------------------------------------------------------------
def _box(ref, path, value="", focused=True, role="combobox", secure=False):
    return Control(ref, role, "Search", frozenset({"focused"}) if focused else frozenset(), value=value,
                   fingerprint={"role": role, "name": "Search", "path": list(path)}, secure=secure)


def _obs(*controls):
    return Observation(Lane.WEB, tuple(controls), title="YouTube", where=URL)


TYPE = Command(CommandKind.TYPE, ref=1, text="spider man trailer")


async def test_a_rerendered_search_box_that_keeps_focus_is_done():
    before = _obs(_box(1, ["main", "form", "input"]), Control(2, "button", "Search button"))
    # YouTube redraws the box as suggestions show: another ref, another path, and a second "Search" elsewhere
    after = _obs(_box(7, ["main", "form", "div", "input"], value="spider man trailer"),
                 Control(8, "combobox", "Search", fingerprint={"path": ["aside"]}),
                 Control(9, "listbox", "Suggestions"))
    assert await verify.check(TYPE, before, after, ActResult(True), target=before.controls[0]) == "done"
    assert verify.typed_detail(TYPE, before.controls[0], after) == "not_found_again"


async def test_focus_moved_elsewhere_is_still_unsure():
    before = _obs(_box(1, ["main", "form", "input"]))
    after = _obs(_box(7, ["main", "form", "div", "input"], value="spider man trailer", focused=False),
                 Control(8, "combobox", "Search", fingerprint={"path": ["aside"]}),
                 Control(9, "textbox", "Comment", frozenset({"focused"}), value="spider man trailer"))
    assert await verify.check(TYPE, before, after, ActResult(True), target=before.controls[0]) == "unsure"


async def test_a_focused_secure_or_non_field_is_never_used():
    before = _obs(_box(1, ["main", "form", "input"]))
    for focused in (_box(7, ["x"], value="spider man trailer", role="combobox", secure=True),
                    Control(7, "button", "Go", frozenset({"focused"}))):
        after = _obs(focused, Control(8, "combobox", "Search", fingerprint={"path": ["aside"]}))
        assert await verify.check(TYPE, before, after, ActResult(True), target=before.controls[0]) == "unsure"


def test_the_type_detail_codes():
    t = _box(1, ["main", "input"])
    assert verify.typed_detail(TYPE, t, _obs(_box(1, ["main", "input"], value=None))) == "value_none"
    assert verify.typed_detail(TYPE, t, _obs(_box(1, ["main", "input"], value="spider"))) == "differs"
    assert verify.typed_detail(TYPE, t, _obs(_box(1, ["main", "input"], value="spider man trailer"))) == ""


async def test_the_loop_traces_the_detail_on_an_unverified_type():
    """The trace step carries the code only: never the typed text."""
    import json

    from backend.companion.autopilot import loop as L
    from tests.ui_executor.uix_loop_helpers import FakeHost, ScriptDecider

    class Drv:
        lane = Lane.WEB

        def __init__(self):
            self.n = 0

        async def observe(self):
            self.n += 1
            return _obs(_box(1, ["main", "input"])) if self.n == 1 else _obs(_box(1, ["main", "input"], value=None))

        async def act(self, command):
            return ActResult(True)

        def pause_requested(self):
            return False

        async def close(self):
            pass

    steps = []

    class Sink:
        def step(self, rec):
            steps.append(rec)

    ap = L.Autopilot(goal=GOAL, driver=Drv(), decider=ScriptDecider(['type @1 "spider man trailer"', 'done "x"']),
                     host=FakeHost(user="stop"), trace=Sink(), enabled=lambda: True)
    await ap.run()
    typed = [s for s in steps if s.get("outcome") == "unverified"]
    assert typed and typed[0]["detail"] == "value_none"
    assert "spider man trailer" not in json.dumps(steps)
