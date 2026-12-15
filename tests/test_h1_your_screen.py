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


async def test_never_another_tab_of_a_browser_it_can_read(screen):
    """Chrome is in front but not on the task's page (and it couldn't be bound): no driver, never the user's other
    tab."""
    p, _ = screen
    p.front = dict(CHROME)
    assert await ap_turn._your_screen_driver(_turn("search lamps on shop.example.com")) is None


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
