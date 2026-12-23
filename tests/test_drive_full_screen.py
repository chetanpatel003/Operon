"""Real clicks where a bar can slide over the page (live, 23 Dec, eng-3ac1bb8345: full-screen Chrome, Amazon's search box
and Go at y 66). In a full-screen Mac window's top band a control is pressed or focused through Accessibility; anywhere
else the pointer goes there first, and the click goes only while the target is still under it."""

from __future__ import annotations

import pytest

from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop import driver as drv
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.base import Monitor
from tests.test_desktop_driver import World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.test_drive_like_claude import clicks, nothing_at_point
from tests.ui_driver_contract import named


@pytest.fixture
def scene(installed, monkeypatch):  # noqa: F811
    """The contract screen: `full` makes its window cover its display. Its controls start 40 points from the top."""
    def build(backend="mac", full=True):
        w = installed(World(load("finder"), backend, 1.0))
        x, y, ww, h = w.window["rect"]
        w.done = []
        size = (ww, h) if full else (ww + 500, h + 500)
        monkeypatch.setattr(w.p, "displays", lambda: [Monitor(0, x, y, *size, 1.0, True)])
        monkeypatch.setattr(w.p, "perform", lambda el, action, value=None: w.done.append(action) or True)
        monkeypatch.setattr(drv, "REVEAL_AWAY_S", 0)
        monkeypatch.setattr(drv, "POINTER_SETTLE_S", 0)
        d = make(w)
        d.drive = True
        return w, d
    return build


async def click(d, name="Next"):
    return await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), name).ref))


async def test_in_the_top_band_of_a_full_screen_window_it_is_pressed_not_clicked(scene, monkeypatch):
    w, d = scene()
    nothing_at_point(monkeypatch, d)
    x, y, *_ = w.window["rect"]
    w.move_cursor(x + 50, y + 5)  # the pointer is up there: the bars are down
    # Next is at 40 + 90 = 130 points down: just inside a taller band
    monkeypatch.setattr(drv, "REVEAL_BAND", 160)
    r = await click(d)
    assert r.ok and w.done == ["press"] and not clicks(w)
    moves = [s for s in w.shell.sent if s["kind"] == "pointer"]
    assert [m["what"] for m in moves] == ["move"] and moves[0]["y"] >= y + 160  # out of the band, and nowhere else
    await d.close()


async def test_typing_there_gives_the_box_the_cursor_without_a_click(scene, monkeypatch):
    w, d = scene()
    nothing_at_point(monkeypatch, d)
    box = named(await d.observe(), "Name")
    r = await d.act(Command(CommandKind.TYPE, ref=box.ref, text="tennis"))
    assert r.ok and w.done == ["focus"] and not clicks(w) and w.text == "tennis"
    await d.close()


@pytest.mark.parametrize("backend,full", [("mac", False), ("win", True)])
async def test_a_window_with_no_hidden_bars_is_clicked(scene, monkeypatch, backend, full):
    w, d = scene(backend, full)
    nothing_at_point(monkeypatch, d)
    r = await click(d)
    assert r.ok and len(clicks(w)) == 1 and w.done == []
    await d.close()


BAR = {"kind": "edit", "name": "Address and search bar"}


async def test_a_bar_that_slides_over_the_control_is_never_clicked(scene, monkeypatch):
    w, d = scene(full=False)
    nxt = named(await d.observe(), "Next")
    rect = list(d._raw[nxt.ref]["rect"])
    nothing_at_point(monkeypatch, d, hit={"kind": "button", "name": "Next", "rect": rect})
    # it overlaps the control's place, so its place alone doesn't tell them apart
    over = dict(BAR, rect=[rect[0] - 40, rect[1] - 6, rect[2] + 200, rect[3]])
    monkeypatch.setattr(w.p, "element_at", lambda x, y, full=False: over)
    r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
    assert not r.ok and r.reason == errors.OFF_WINDOW and not clicks(w) and w.done == []  # nor pressed: it is the bar
    await d.close()


async def test_a_bar_that_leaves_again_lets_the_control_be_pressed(scene, monkeypatch):
    w, d = scene(full=False)
    nxt = named(await d.observe(), "Next")
    me = {"kind": "button", "name": "Next", "rect": list(d._raw[nxt.ref]["rect"])}
    nothing_at_point(monkeypatch, d, hit=me)
    seen = [dict(BAR, rect=[0, 0, 900, 30]), me]
    monkeypatch.setattr(w.p, "element_at", lambda x, y, full=False: seen.pop(0) if len(seen) > 1 else seen[0])
    r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
    assert r.ok and w.done == ["press"] and not clicks(w)
    await d.close()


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
