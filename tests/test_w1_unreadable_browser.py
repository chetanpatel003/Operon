"""W1 (Shahbaz's Windows run): a supported browser in front whose page address can't be read (Windows today) runs as an
app by the desktop driver on THAT window, for Autopilot and the engine, instead of giving up. A site the words name must
plausibly be that window (its title says so), else the user is asked to bring it forward; nothing is opened. A Mac
browser with a readable address is unchanged. Fake platform only; made-up names."""

from __future__ import annotations

import pytest

from backend.companion import platform
from backend.companion.autopilot import turn as ap_turn
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.engine import entry
from tests.test_desktop_driver import Turn
from tests.test_uix_own_browser import FakeBrowser

EDGE = {"hwnd": 21, "pid": 210, "app": "Microsoft Edge", "process": "msedge", "rect": [0, 0, 1400, 900], "layer": 0,
        "title": "Inbox (3) - sam@example.com - Gmail - Microsoft Edge"}


@pytest.fixture
def win_edge(monkeypatch):
    p = FakeBrowser()
    p.front = dict(EDGE)
    p.page = None  # Windows: the address can't be read
    prev = platform.install(p)
    opened = []

    async def no_open(*a, **k):
        opened.append(a)
        raise AssertionError("nothing may be opened when the browser's page can't be read")

    monkeypatch.setattr(ap_turn.act_mod, "act", no_open)
    yield p, opened
    platform.install(prev)


def _turn(words, site=""):
    t = Turn()
    t.user_text, t.tinfo, t.intent_site = words, {}, site
    return t


async def test_a_gmail_like_front_window_gets_the_desktop_driver_and_the_task_proceeds(win_edge):
    p, opened = win_edge
    d = await ap_turn._your_screen_driver(_turn("write an email to Sam saying hi", site="mail.google.com"))
    assert isinstance(d, DesktopDriver) and d.scope.window["hwnd"] == 21 and opened == []
    obs = await d.observe()
    assert any(c.name == "Play" for c in obs.controls)  # its tree is read: the task can go on
    await d.close()


async def test_a_front_window_that_isnt_the_named_site_asks_and_opens_nothing(win_edge):
    p, opened = win_edge
    p.front = dict(EDGE, title="Lumora Notes - Microsoft Edge")
    t = _turn("write an email to Sam saying hi", site="mail.google.com")
    assert await ap_turn._your_screen_driver(t) is None
    assert t.screen_line == ap_turn.BRING_FRONT_LINE.format(site="Gmail") and opened == []


async def test_no_site_named_the_window_in_front_runs_as_an_app(win_edge):
    p, _ = win_edge
    d = await ap_turn._your_screen_driver(_turn("click the compose button"))
    assert isinstance(d, DesktopDriver) and d.scope.window["hwnd"] == 21
    await d.close()


async def test_a_mac_browser_with_a_readable_address_is_unchanged():
    p = FakeBrowser()  # Chrome on a Mac, its page readable
    prev = platform.install(p)
    try:
        d = await ap_turn._your_screen_driver(_turn("click the second video"))
        assert isinstance(d, BrowserDriver)
        await d.close()
    finally:
        platform.install(prev)


async def test_the_engine_uses_the_same_rule(win_edge):
    d = await entry._front_driver(_turn("x"))
    assert isinstance(d, DesktopDriver)
    await d.close()
    p, _ = win_edge
    p.page = dict(FakeBrowser().page)
    p.front = dict(FakeBrowser().front)
    d = await entry._front_driver(_turn("x"))
    assert isinstance(d, BrowserDriver)
    await d.close()


@pytest.mark.parametrize("host,title,shows", [
    ("mail.google.com", "Inbox - Gmail - Edge", True), ("mail.google.com", "Notes - Edge", False),
    ("www.lumora.example.com", "Lumora Store - Chrome", False), ("lumora.com", "Lumora Store - Chrome", True),
    ("docs.google.com", "Plan - Google Docs - Edge", True), ("", "Anything", False),
])
def test_title_shows_the_site(host, title, shows):
    assert ap_turn.title_shows({"title": title}, host) is shows
