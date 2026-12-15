"""H1 (Chetan, 15 Dec 2026, "your computer"): Autopilot works only on the user's own screen, in the apps they already
have, and never opens a window of its own. Fakes only."""

from __future__ import annotations

import pytest

from backend.companion import platform
from backend.companion.autopilot import turn as ap_turn
from backend.companion.autopilot.desktop.driver import DesktopDriver
from tests.test_desktop_driver import Turn
from tests.test_uix_own_browser import FakeBrowser

CHROME = {"hwnd": 7, "pid": 70, "app": "Google Chrome", "bundle_id": "com.google.Chrome", "title": "t",
          "rect": [0, 36, 1470, 920], "layer": 0}
FIREFOX = dict(CHROME, hwnd=8, pid=80, app="Firefox", bundle_id="org.mozilla.firefox")
KEYNOTE = dict(CHROME, hwnd=9, pid=90, app="Keynote", bundle_id="com.apple.iWork.Keynote")


@pytest.fixture
def screen(monkeypatch):
    p = FakeBrowser()
    prev = platform.install(p)
    bound = {"driver": None}

    async def own_browser(turn, host=None):
        return bound["driver"]
    monkeypatch.setattr(ap_turn, "OWN_BROWSER_FACTORY", own_browser)
    yield p, bound
    platform.install(prev)


def _turn(words):
    t = Turn()
    t.user_text, t.tinfo = words, {}
    return t


async def test_a_web_task_runs_in_the_users_browser_tab(screen):
    p, bound = screen
    bound["driver"] = object()  # the browser bound to the task's page (PR B / PR C)
    assert await ap_turn._your_screen_driver(_turn("search lamps on shop.example.com")) is bound["driver"]


async def test_an_unreadable_browser_in_front_is_driven_as_an_app(screen):
    p, _ = screen
    p.front = dict(FIREFOX)
    d = await ap_turn._your_screen_driver(_turn("search lamps on shop.example.com"))
    assert isinstance(d, DesktopDriver) and d.scope.window["pid"] == 80
    await d.close()


async def test_never_another_tab_of_a_browser_it_can_read_and_it_says_what_to_do(screen):
    """Chrome is in front but not on the task's site, and the task's tab couldn't be found after opening it: no
    driver (never the user's other tab), and a code line saying what to do (not a silent None)."""
    p, _ = screen
    p.front = dict(CHROME)
    t = _turn("search lamps on shop.example.com")
    assert await ap_turn._your_screen_driver(t) is None and t.screen_line == ap_turn.OTHER_TAB_LINE


async def test_a_browser_in_front_with_no_task_page_is_driven_in_that_tab(screen):
    """Case 1 (Chetan's real use): "click the second video" with Chrome on YouTube in front, no site named and no page
    of the task: the tab in front, by the BrowserDriver (not an app driver, not None)."""
    from backend.companion.autopilot.browser.driver import BrowserDriver

    p, _ = screen
    p.front = dict(CHROME)
    d = await ap_turn._your_screen_driver(_turn("click the second video"))
    assert isinstance(d, BrowserDriver) and d.pid == 70
    await d.close()


async def test_a_task_in_an_app_runs_in_the_app_in_front(screen):
    p, _ = screen
    p.front = dict(KEYNOTE)
    d = await ap_turn._your_screen_driver(_turn("make the title bold"))
    assert isinstance(d, DesktopDriver) and d.scope.window["app"] == "Keynote"
    await d.close()


async def test_nothing_in_front_no_driver(screen):
    p, _ = screen
    p.front = {}
    assert await ap_turn._your_screen_driver(_turn("make the title bold")) is None


def test_the_turn_never_names_oculiz_own_window():
    """No WebDriver, no launch, no install in the turn's code: Oculiz never opens a window of its own."""
    import ast
    import inspect

    src = inspect.getsource(ap_turn)
    tree = ast.parse(src)
    names = {getattr(n, "attr", getattr(n, "id", "")) for n in ast.walk(tree) if isinstance(n, (ast.Attribute, ast.Name))}
    assert not names & {"WebDriver", "_web_driver", "installed_browser", "ensure_browser", "browser_status"}
    assert "autopilot_browser" not in src



# -- the real factory: the site already open in front; another host gets the site in a new tab ------------------------
class OpenHost:
    def __init__(self, browser=None):
        self.opened, self.browser = [], browser

    def open_url(self, url):
        self.opened.append(url)
        if self.browser is not None:
            self.browser.page.update(url=url)  # the browser shows what was opened (a new tab, in front)


async def test_the_site_already_open_in_front_is_used_with_no_open_and_no_card(monkeypatch):
    """Case 2 (Chetan's 05:19 trace): YouTube already in front and the task is on youtube.com: no out_of_scope card to
    open youtube.com again; the front tab is driven."""
    from backend.companion import tasks
    from backend.companion.autopilot.browser.driver import BrowserDriver

    p = FakeBrowser()
    p.page = dict(p.page, url="https://www.youtube.com/watch?v=abcdefghijk")
    prev = platform.install(p)
    try:
        t = _turn("play the latest one")
        t.intent_site, t.task = "youtube.com", tasks.TaskRecord("play the latest one", "autopilot")
        host = OpenHost()
        d = await ap_turn._own_browser_driver(t, host, wait_s=0.2)
        assert isinstance(d, BrowserDriver) and host.opened == [] and t.of("confirm") == []
        await d.close()
    finally:
        platform.install(prev)


async def test_another_host_in_front_gets_the_tasks_site_in_a_new_tab():
    """Case 3: the browser in front is on another site; the task's site is opened through act() (a new tab in the
    user's browser) and that tab is driven."""
    import asyncio

    from backend.companion import tasks
    from backend.companion.autopilot.browser.driver import BrowserDriver

    p = FakeBrowser()
    p.page = dict(p.page, url="https://mail.example.com/inbox")
    prev = platform.install(p)
    try:
        t = _turn("search lamps on shop.example.com")
        t.task = tasks.TaskRecord("search lamps on shop.example.com", "autopilot")
        host = OpenHost(p)
        d = await ap_turn._own_browser_driver(t, host, sleep=lambda s: asyncio.sleep(0), wait_s=0.5)
        from backend.companion.autopilot.loop import start_url

        assert host.opened == [start_url("search lamps on shop.example.com")] and isinstance(d, BrowserDriver)
        await d.close()
    finally:
        platform.install(prev)
