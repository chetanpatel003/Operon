"""Real clicks where a bar can slide over the page (live, 23 Dec, eng-3ac1bb8345: full-screen Chrome, Amazon's search box
and Go at y 66; 24 Dec, eng-9850b03583: a fixed band at the top of the screen refused every click there). Everywhere on
the screen the pointer goes to the control first and the click goes only while the control is still under it; when
something has come over it, the element that was there before does its own action, or nothing is done."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop import driver as drv
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.base import Held, Monitor
from tests.test_desktop_driver import World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.test_drive_like_claude import clicks, nothing_at_point
from tests.ui_driver_contract import named


def _own_action(w, held, focus_only):
    if not w.acts:
        return ""
    did = "focus" if focus_only or held.info["kind"] == "edit" else "press"
    w.done.append((did, held.info["name"]))
    return did


BAR = {"kind": "edit", "name": "Address and search bar", "rect": [0, 0, 3000, 60]}


def bar_comes_down(w, monkeypatch, leaves=True):
    """The bar covers everything once Oculiz's pointer has moved to a control; it leaves when the pointer does."""
    real, middle = w.p.element_at, w.window["rect"][1] + w.window["rect"][3] / 2

    def at(x, y, full=False):
        moves = [s["y"] for s in w.shell.sent if s["kind"] == "pointer"]
        down = bool(moves) and not (leaves and moves[-1] == middle)
        return dict(BAR) if down else real(x, y, full)

    send = w.shell.input

    def move(kind, **a):
        if kind == "pointer":
            w.move_cursor(a["x"], a["y"])
        return send(kind, **a)

    monkeypatch.setattr(w.p, "element_at", at)
    monkeypatch.setattr(w.shell, "input", move)


@pytest.fixture
def scene(installed, monkeypatch):  # noqa: F811
    """The contract screen: `full` makes its window cover its display. Its controls start 40 points from the top."""
    def build(backend="mac", full=True):
        w = installed(World(load("finder"), backend, 1.0))
        x, y, ww, h = w.window["rect"]
        w.done = []
        size = (ww, h) if full else (ww + 500, h + 500)
        monkeypatch.setattr(w.p, "displays", lambda: [Monitor(0, x, y, *size, 1.0, True)])
        w.acts = True  # the element has an action of its own
        monkeypatch.setattr(w.p, "act_on", lambda held, focus_only=False: _own_action(w, held, focus_only))
        monkeypatch.setattr(drv, "POINTER_AWAY_S", 0)
        monkeypatch.setattr(drv, "POINTER_SETTLE_S", 0)
        d = make(w)
        d.drive = True
        return w, d
    return build


async def click(d, name="Next"):
    return await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), name).ref))


@pytest.mark.parametrize("backend,full", [("mac", True), ("mac", False), ("win", True)])
async def test_near_the_top_of_a_window_the_real_pointer_clicks(scene, backend, full):
    w, d = scene(backend, full)
    r = await click(d)
    assert r.ok and len(clicks(w)) == 1 and w.done == []
    await d.close()


async def test_a_click_at_a_point_near_the_top_is_a_real_click(scene):
    """eng-9850b03583: the page couldn't be read, so the AI clicked the picture; three tries, no click was sent."""
    w, d = scene()
    x, y, *_ = w.window["rect"]
    r = await d.act(Command(CommandKind.CLICK_AT, x=x + 100, y=y + 52, text="Search Amazon.in"))
    assert r.ok and len(clicks(w)) == 1 and w.done == []
    await d.close()


async def test_typing_near_the_top_clicks_into_the_box(scene):
    w, d = scene()
    r = await d.act(Command(CommandKind.TYPE, ref=named(await d.observe(), "Name").ref, text="tennis"))
    assert r.ok and len(clicks(w)) == 1 and w.text == "tennis"
    await d.close()


@pytest.mark.parametrize("name,did", [("Next", "press"), ("Name", "focus")])
async def test_a_bar_that_comes_down_is_never_clicked_the_control_does_its_own_action(scene, monkeypatch, name, did):
    w, d = scene()
    bar_comes_down(w, monkeypatch)
    r = await click(d, name)
    assert r.ok and w.done == [(did, name)] and not clicks(w)
    x, y, ww, h = w.window["rect"]
    moves = [m for m in w.shell.sent if m["kind"] == "pointer"]
    assert (moves[-1]["x"], moves[-1]["y"]) == (x + ww / 2, y + h / 2)  # off the bar again
    assert not d.at_point
    await d.close()


async def test_typing_under_a_bar_gives_the_box_the_cursor(scene, monkeypatch):
    w, d = scene()
    bar_comes_down(w, monkeypatch)
    r = await d.act(Command(CommandKind.TYPE, ref=named(await d.observe(), "Name").ref, text="tennis"))
    assert r.ok and w.done == [("focus", "Name")] and not clicks(w) and w.text == "tennis"
    await d.close()


async def test_with_no_action_of_its_own_nothing_is_done_and_it_says_what_is_in_the_way(scene, monkeypatch):
    w, d = scene()
    w.acts = False
    bar_comes_down(w, monkeypatch)
    r = await click(d)
    assert not r.ok and r.reason == errors.OFF_WINDOW and not clicks(w) and d.at_point == BAR["name"]
    await d.close()


async def test_another_apps_window_under_the_pointer_is_never_clicked_or_acted_on(scene, monkeypatch):
    w, d = scene(full=False)
    nxt = named(await d.observe(), "Next")
    nothing_at_point(monkeypatch, d)
    other = {"kind": "button", "name": "Next", "rect": list(d._raw[nxt.ref]["rect"]), "pid": 4242}
    monkeypatch.setattr(w.p, "element_at", lambda x, y, full=False: dict(other))
    monkeypatch.setattr(w.p, "hold_at", lambda x, y: Held(dict(other)))
    r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
    assert not r.ok and r.reason == errors.OFF_WINDOW and not clicks(w) and w.done == []
    await d.close()


async def test_a_private_field_is_never_held(scene):
    w, d = scene()
    x, y, *_ = w.window["rect"]
    assert await d._hold(w.p, x + 30, y + 75, None, {}) is None  # the contract's secure field
    assert (await d._hold(w.p, x + 30, y + 45, None, {})).info["name"] == "Name"
    await d.close()


async def test_a_pointer_the_user_moved_is_left_alone(scene):
    w, d = scene()
    d._left_at = (10, 10)
    w.move_cursor(300, 300)
    assert await d._pointer_away(w.p) is False and not w.shell.sent
    await d.close()


# -- the Mac's own actions, on made-up elements --------------------------------------------------------------------
@pytest.mark.parametrize("role,sub,actions,can_focus,focus_only,did", [
    ("AXButton", "", ["AXPress"], True, False, "press"),
    ("AXLink", "", ["AXShowMenu", "AXPress"], True, False, "press"),
    ("AXTextField", "AXSearchField", ["AXConfirm"], True, False, "focus"),
    ("AXComboBox", "", ["AXPress"], True, False, "focus"),
    ("AXTextField", "", ["AXConfirm"], False, False, ""),  # never Enter in place of a click
    ("AXGroup", "", ["AXConfirm"], False, False, "confirm"),
    ("AXGroup", "", ["AXShowMenu"], False, False, ""),
    ("AXButton", "", ["AXPress"], False, True, ""),  # about to type: only the cursor will do
    ("AXTextField", "AXSecureTextField", ["AXPress"], True, False, ""),
])
def test_an_element_does_only_what_it_says_it_can(monkeypatch, role, sub, actions, can_focus, focus_only, did):
    from backend.companion import ax

    ran = []
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXUIElementGetPid=lambda el, _: (0, 4242), AXUIElementCopyActionNames=lambda el, _: (0, actions),
        AXUIElementIsAttributeSettable=lambda el, a, _: (0, can_focus),
        AXUIElementSetAttributeValue=lambda el, a, v: ran.append(a) or 0,
        AXUIElementPerformAction=lambda el, a: ran.append(a) or 0))
    monkeypatch.setattr(ax, "_attr", lambda el, a: {"AXRole": role, "AXSubrole": sub}.get(a))
    assert ax._act_on(object(), focus_only) == did
    assert ran == {"press": ["AXPress"], "focus": ["AXFocused"], "confirm": ["AXConfirm"], "": []}[did]


async def test_a_look_that_lists_nothing_says_why():
    from backend.companion import platform
    from tests.test_uix_own_browser import WIN, FakeBrowser, _driver

    p = FakeBrowser()
    prev = platform.install(p)
    try:
        d = _driver()
        await d.observe()
        assert d.blank is None
        for page, why in ((dict(p.page, url=""), "url_unreadable"), (dict(p.page, web_rect=None), "no_web_rect"),
                          (None, "no_page")):
            p.page = page
            await d.observe()
            assert d.blank == {"why": why, "full_screen": False}
        p.front = dict(WIN, hwnd=99, pid=99)
        await d.observe()
        assert d.blank["why"] == "not_front"
        await d.close()
    finally:
        platform.install(prev)
