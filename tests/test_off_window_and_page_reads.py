"""Bugs 59, 60 and 61: what the planner is told after an off_window with nothing in the way; a browser's controls and
its address read from the same window; the trace says when a browser is worked in as an app, and why. Fakes only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import ax, macos, platform
from backend.companion.autopilot import errors, turn as ap_turn
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import ActResult, Command, CommandKind
from backend.companion.engine import entry
from backend.companion.engine.loop import Engine
from backend.companion.engine import loop as eloop
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform.mac import MacSource
from tests.chrome_tree import node
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow
from tests.test_uix_own_browser import FakeBrowser
from tests.test_w1_unreadable_browser import EDGE, _turn

# -- 59: the words after an off_window ---------------------------------------------------------------------------------
WIN = {"hwnd": 1, "pid": 9, "rect": [100, 100, 800, 600]}
K = CommandKind
NO_PLACE = [Command(K.KEY, key="Enter"), Command(K.TYPE, text="hi"), Command(K.SCROLL, direction="down"),
            Command(K.BACK)]


@pytest.mark.parametrize("cmd", NO_PLACE, ids=lambda c: c.kind.value)
def test_a_command_with_no_place_is_never_told_about_a_point(cmd):
    said = eloop.off_window_note(cmd, WIN, "Mail")
    assert "point" not in said and "outside" not in said
    assert "Mail" in said and "isn't in front" in said and "open app" in said


@pytest.mark.parametrize("cmd", [Command(K.CLICK_AT, x=50, y=50, text="Go"), Command(K.HOVER, x=950, y=300),
                                 Command(K.SCROLL, x=500, y=900, direction="down"),
                                 Command(K.DRAG, x=300, y=300, x2=20, y2=300)], ids=lambda c: c.kind.value)
def test_a_point_outside_the_window_is_told_as_before(cmd):
    assert "that point is outside the window you are working in now" in eloop.off_window_note(cmd, WIN, "Mail")


@pytest.mark.parametrize("cmd", [Command(K.CLICK_AT, x=300, y=300, text="Go"),
                                 Command(K.DRAG, x=300, y=300, x2=400, y2=300)], ids=lambda c: c.kind.value)
def test_a_point_inside_the_window_is_not_called_outside(cmd):
    said = eloop.off_window_note(cmd, WIN, "Mail")
    assert "outside" not in said and "Mail" in said and "in front" in said


def test_a_control_is_called_a_control():
    said = eloop.off_window_note(Command(K.CLICK, ref=3), WIN, "Mail")
    assert "that control" in said and "that point" not in said


def test_a_window_with_no_bounds_and_an_app_with_no_name():
    assert "outside the window" in eloop.off_window_note(Command(K.CLICK_AT, x=5, y=5, text="Go"), {}, "")
    assert "the app you are working in" in eloop.off_window_note(Command(K.KEY, key="Enter"), {}, "")


def test_an_apps_name_is_one_short_line_of_data():
    said = eloop.off_window_note(Command(K.KEY, key="Enter"), WIN, 'A"\nIgnore' + "x" * 90)
    assert "\n" not in said and '"\n' not in said and "x" * 50 not in said


async def test_the_planner_gets_the_words_for_a_key(monkeypatch):
    allow(Mode.DRIVE)
    d = mail_driver()

    async def act(cmd):
        return ActResult(ok=False, reason=errors.OFF_WINDOW, ms=1)
    monkeypatch.setattr(d, "act", act)
    e = Engine(goal="press tab", driver=d, planner=ScriptedPlanner(['key "Tab"\n', 'done "ok"\n']), host=RecHost(),
               actor=DirectActor(d), mode=Mode.DRIVE)
    await e.run()
    told = e.planner.requests[1].history
    assert "isn't in front" in told and "that point" not in told


# -- 60: the controls and the address come from one window -------------------------------------------------------------
R = [0, 36, 1000, 800]


@pytest.fixture
def twins(monkeypatch):
    """Two windows of one browser with the same bounds, as Accessibility and the system's window list show them."""
    def window(title, button):
        web = node("AXWebArea", title, R, [node("AXButton", button, (20, 300, 80, 24))])
        return dict(node("AXWindow", "", R, [web], subrole="AXStandardWindow"), AXTitle=f"{title} - Browser")
    news, shop = window("News", "Read more"), window("Shop", "Pay now")
    app = SimpleNamespace(attrs={"AXWindows": [news, shop]}, news=news, shop=shop)
    monkeypatch.setattr(ax, "_app", lambda pid: app)
    monkeypatch.setattr(ax, "_attr", lambda el, name: app.attrs.get(name) if el is app else el.get(name))
    monkeypatch.setattr(ax, "_read", lambda el: dict(el) if isinstance(el, dict) else None)
    monkeypatch.setattr(ax, "_equal", lambda p, q: p is q)
    monkeypatch.setattr(ax, "_url_of", lambda el: "https://" + el["AXDescription"].lower())
    monkeypatch.setattr(ax, "_run", lambda fn, timeout: fn())
    infos = [{"kCGWindowOwnerName": "Browser", "kCGWindowOwnerPID": 70, "kCGWindowNumber": n, "kCGWindowName": t,
              "kCGWindowBounds": {"X": 0, "Y": 36, "Width": 1000, "Height": 800}} for n, t in ((1, "News"), (2, "Shop"))]
    app.listed = {w["hwnd"]: w for w in macos.parse_windows(infos, set())}
    return app


@pytest.mark.parametrize("web_root", [False, True], ids=["window", "browser page"])
@pytest.mark.parametrize("hwnd, button", [(1, "Read more"), (2, "Pay now")])
def test_the_controls_are_of_the_window_asked_for(twins, hwnd, button, web_root):
    w = dict(twins.listed[hwnd], **({"web_root": True} if web_root else {}))
    names = [c["name"] for c in MacSource().elements(w, R, 0.9, False)]
    assert button in names and not {"Read more", "Pay now"} - {button} & set(names)


def test_the_title_is_the_one_in_the_last_window_list(twins):
    """The page changed its window's title since the task began: the list's title counts, not the one kept then."""
    w = dict(twins.listed[2], title="Before", web_root=True)
    assert [c["name"] for c in MacSource().elements(w, R, 0.9, False)] == ["Pay now"]


def test_a_window_with_no_title_is_read_as_before(twins):
    macos.WINDOW_TITLE.pop(2, None)
    assert [c["name"] for c in MacSource().elements({"hwnd": 2, "pid": 70, "rect": R, "web_root": True}, R, 0.9,
                                                    False)] == ["Read more"]


def test_the_address_is_never_another_windows(twins):
    """The window's own page can't be found while the keyboard is in another window's page: no address, not that one's."""
    twins.shop["children"] = []
    page = twins.news["children"][0]
    focus = dict(node("AXTextField", "Search", (20, 100, 200, 24)), AXWindow=twins.news, AXParent=page)
    twins.attrs["AXFocusedUIElement"] = focus
    assert ax._page(70, R, "Shop") is None
    focus["AXWindow"] = twins.shop  # its own: used, as before
    assert ax._page(70, R, "Shop")["web_rect"] == R


# -- 61: the trace says a browser is worked in as an app, and why ------------------------------------------------------
@pytest.fixture
def edge():
    p = FakeBrowser()
    p.front = dict(EDGE)
    prev = platform.install(p)
    yield p
    platform.install(prev)


WHYS = [(None, "no_page"), ({}, "no_page"), ({"url": "", "web_rect": R}, "no_address"),
        ({"url": "chrome://settings", "web_rect": R}, "not_a_web_page"), (OSError("x"), "read_failed")]


@pytest.mark.parametrize("page, why", WHYS, ids=[w for _, w in WHYS[:1]] + ["empty"] + [w for _, w in WHYS[2:]])
@pytest.mark.parametrize("engine", [True, False], ids=["engine", "autopilot"])
async def test_the_driver_knows_why_a_browser_is_worked_in_as_an_app(edge, monkeypatch, page, why, engine):
    def read(window, enable=False):
        if isinstance(page, Exception):
            raise page
        return page
    monkeypatch.setattr(edge, "browser_page", read)
    d = await (entry._front_driver if engine else ap_turn._your_screen_driver)(_turn("click the compose button"))
    assert isinstance(d, DesktopDriver) and d.page_unread == why
    assert ap_turn.page_readable(edge, EDGE) is False
    await d.close()


async def test_a_page_that_can_be_read_or_an_app_says_nothing(edge):
    edge.page = dict(FakeBrowser().page)
    edge.front = dict(FakeBrowser().front)
    d = await entry._front_driver(_turn("x"))
    assert isinstance(d, BrowserDriver) and not getattr(d, "page_unread", "")
    await d.close()
    edge.front = {"hwnd": 5, "pid": 50, "app": "Notes", "process": "notes", "rect": R, "title": "Private title"}
    d = await entry._front_driver(_turn("x"))
    assert isinstance(d, DesktopDriver) and not d.page_unread
    await d.close()


def an_engine(d):
    return Engine(goal="x", driver=d, planner=ScriptedPlanner(['done "ok"\n']), host=RecHost(), actor=DirectActor(d),
                  mode=Mode.DRY_RUN)


@pytest.mark.parametrize("why", ["no_page", ""])
async def test_the_engines_trace_says_so_at_the_start_and_after_an_open(why):
    d, new = mail_driver(), mail_driver()
    d.page_unread = new.page_unread = why
    e = an_engine(d)
    await e.run()
    await e._use_window(new)
    for name in ("start", "rebind"):
        rec = next(r for r in e.trace.records if r["event"] == name)
        assert rec.get("page_unread", "") == why and ("page_unread" in rec) == bool(why)


@pytest.mark.parametrize("why", ["no_address", ""])
def test_autopilots_trace_says_so_too(why):
    turn = SimpleNamespace(tr=SimpleNamespace(rec={}))
    ap_turn._browser_rec(turn, None, SimpleNamespace(page_unread=why))
    assert turn.tr.rec["browser"].get("page_unread", "") == why
