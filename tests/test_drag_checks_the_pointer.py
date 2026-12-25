"""Bug 22 (25 Dec 2026): a drag was checked before the gate only, never once the pointer was on it, and the click that
clears a selection first wasn't checked at all. Bug 104: something of the same app already over a control at the first
look was taken for the control, since anything that overlaps it counted as it."""

from __future__ import annotations

import pytest

from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop import driver as drv
from backend.companion.autopilot.types import Command, CommandKind
from tests.test_covered_pointer_clicks import cover, next_rect, on, pressed
from tests.test_desktop_driver import fast, installed  # noqa: F401  (fixtures)
from tests.test_drive_full_screen import scene  # noqa: F401

BAR = {"kind": "button", "name": "Close tab", "rect": [0, 0, 3000, 60]}
OTHER_APP = dict(BAR, pid=4242)


def ends(w):
    """From the middle of Next to a place under it where nothing is."""
    x, y, ww, h = next_rect(w)
    wx, wy, w0, h0 = w.window["rect"]
    return (x + ww / 2, y + h / 2), (wx + w0 - 30, wy + h0 - 30)


def named_end(w, monkeypatch):
    """Something readable where the drag ends, and a screen that a click on Next doesn't change."""
    w.screen, real, end = "after", w.p.element_at, ends(w)[1]
    there = {"kind": "listitem", "name": "Photos", "rect": [end[0] - 20, end[1] - 10, 40, 20]}
    monkeypatch.setattr(w.p, "element_at", lambda x, y, full=False: dict(there) if near((x, y), end) else real(x, y, full))


async def drag(w, d, text="Next"):
    (x, y), (x2, y2) = ends(w)
    await d.observe()
    return await d.act(Command(CommandKind.DRAG, x=x, y=y, x2=x2, y2=y2, text=text))


def near(p, q):
    return abs(p[0] - q[0]) < 2 and abs(p[1] - q[1]) < 2


def selected(w, monkeypatch):
    """The drag starts on selected words: plain text, not a button (a click there does nothing else)."""
    real = w.p.element_at

    def words(x, y, full=False):
        hit = real(x, y, full)
        return dict(hit, kind="control") if hit and hit.get("name") == "Next" else hit
    monkeypatch.setattr(w.p, "element_at", words)
    monkeypatch.setattr(w.p, "in_text_selection", lambda x, y: True, raising=False)


async def test_a_drag_goes_once_with_the_pointer_on_its_start(scene, monkeypatch):  # noqa: F811
    w, d = scene()
    cover(w, monkeypatch, lambda x, y, down: False)
    r = await drag(w, d)
    assert r.ok and [s.get("what") for s in w.shell.sent] == ["move", "drag"]
    assert near((w.shell.sent[0]["x"], w.shell.sent[0]["y"]), ends(w)[0])
    await d.close()


@pytest.mark.parametrize("over", [BAR, OTHER_APP, dict(BAR, password=True)], ids=["a bar", "another app", "a private field"])
@pytest.mark.parametrize("which", [0, 1], ids=["start", "end"])
@pytest.mark.parametrize("sel", [False, True], ids=["", "on a selection"])
async def test_something_that_comes_over_either_end_is_never_dragged_or_clicked(scene, monkeypatch, over, which, sel):  # noqa: F811
    w, d = scene()
    if sel:
        selected(w, monkeypatch)
    named_end(w, monkeypatch)
    cover(w, monkeypatch, lambda x, y, down: down and near((x, y), ends(w)[which]), over)
    r = await drag(w, d)
    assert not r.ok and pressed(w) == []
    assert r.reason == (errors.SECURE_FIELD if over.get("password") else errors.OFF_WINDOW)
    if over is BAR:
        assert d.at_point == "Close tab"
    await d.close()


@pytest.mark.parametrize("which", [0, 1], ids=["start", "end"])
async def test_what_the_clearing_click_opens_isnt_dragged(scene, monkeypatch, which):  # noqa: F811
    w, d = scene()
    selected(w, monkeypatch)
    named_end(w, monkeypatch)
    cover(w, monkeypatch, lambda x, y, down: bool(pressed(w)) and near((x, y), ends(w)[which]))
    r = await drag(w, d)
    assert not r.ok and r.reason == errors.OFF_WINDOW and [p["kind"] for p in pressed(w)] == ["click"]
    await d.close()


async def test_on_a_selection_one_click_then_one_drag(scene, monkeypatch):  # noqa: F811
    w, d = scene()
    w.screen = "after"  # the contract's Next changes the screen when clicked
    selected(w, monkeypatch)
    cover(w, monkeypatch, lambda x, y, down: False)
    r = await drag(w, d)
    assert r.ok and [p.get("what", p["kind"]) for p in pressed(w)] == ["click", "drag"]
    await d.close()


async def test_when_the_clearing_click_fails_the_text_isnt_moved(scene, monkeypatch):  # noqa: F811
    w, d = scene()
    selected(w, monkeypatch)
    cover(w, monkeypatch, lambda x, y, down: False)
    send = w.shell.input

    def no_click(kind, **a):
        if kind == "click":
            raise RuntimeError("refused")
        return send(kind, **a)
    monkeypatch.setattr(w.shell, "input", no_click)
    r = await drag(w, d)
    assert not r.ok and pressed(w) == []
    await d.close()


@pytest.mark.parametrize("what,reason", [("stop_requested", errors.STOPPED), ("pause_requested", errors.PAUSED)])
@pytest.mark.parametrize("after,sel", [("the pointer moved", False), ("the click", True)])
async def test_stop_or_a_takeover_before_the_press_sends_no_drag(scene, monkeypatch, what, reason, after, sel):  # noqa: F811
    w, d = scene()
    if sel:
        selected(w, monkeypatch)
    cover(w, monkeypatch, lambda x, y, down: False)
    monkeypatch.setattr(d, what, lambda: bool(pressed(w) if sel else w.shell.sent))
    r = await drag(w, d)
    assert not r.ok and r.reason == reason and not [s for s in w.shell.sent if s.get("what") == "drag"]
    await d.close()


@pytest.mark.parametrize("before,now", [
    (None, None), (None, dict(BAR)), ({"kind": "control", "name": "", "rect": [0, 0, 900, 900]}, None),
    ({"kind": "control", "name": "", "rect": [0, 0, 900, 900]}, {"kind": "control", "name": "", "rect": [5, 80, 40, 9]}),
    ({"kind": "listitem", "name": "a.txt", "rect": [0, 0, 300, 20]}, {"kind": "button", "name": "Move handle", "rect": [0, 0, 20, 20]}),
    ({"kind": "listitem", "name": "Sam 9:14 am", "rect": [0, 0, 300, 20]}, {"kind": "listitem", "name": "Sam 9:15 am", "rect": [0, 30, 300, 20]}),
], ids=["a canvas", "read only now", "read only before", "unnamed parts", "a handle the planner meant", "a row that moved"])
async def test_a_drag_goes_as_before_when_it_cant_be_told_or_still_agrees(scene, monkeypatch, before, now):  # noqa: F811
    w, d = scene()
    cover(w, monkeypatch, lambda x, y, down: False)
    start = ends(w)[0]
    monkeypatch.setattr(w.p, "element_at", lambda x, y, full=False: (now if w.shell.sent else before) if near((x, y), start) else None)
    r = await drag(w, d, "Move handle")
    assert r.ok and [p["what"] for p in pressed(w)] == ["drag"]
    await d.close()


# -- 104 -------------------------------------------------------------------------------------------------------------
HOW = [dict(), dict(button="right"), dict(count=2), dict(mods=("cmd",))]


@pytest.mark.parametrize("how", HOW, ids=["plain", "right", "double", "cmd"])
async def test_a_bar_there_from_the_first_look_is_never_clicked(scene, monkeypatch, how):  # noqa: F811
    w, d = scene()
    x, y, ww, h = next_rect(w)
    cover(w, monkeypatch, lambda px, py, down: x <= px < x + ww and y <= py < y + h,
          {"kind": "button", "name": "Close tab", "rect": [x - 50, y - 10, ww + 100, h + 20]})
    r = await on(d, "Next", how)
    assert not r.ok and r.reason == errors.OFF_WINDOW and pressed(w) == [] and w.menus == [] and d.at_point == "Close tab"
    await d.close()


@pytest.mark.parametrize("how", HOW, ids=["plain", "right", "double", "cmd"])
async def test_a_bar_over_part_of_it_from_the_first_look_the_free_part_is_clicked(scene, monkeypatch, how):  # noqa: F811
    w, d = scene()
    x, y, ww, h = next_rect(w)
    cover(w, monkeypatch, lambda px, py, down: py < y + h * 0.7,
          {"kind": "button", "name": "Close tab", "rect": [x - 50, y - 100, ww + 100, 100 + h * 0.7]})
    r = await on(d, "Next", how)
    got = pressed(w)
    assert r.ok and len(got) == 1 and got[0]["y"] >= y + h * 0.7 and not d.at_point
    await d.close()


RAW = {"kind": "button", "name": "Play", "rect": [100, 100, 80, 30]}
ROW = {"kind": "listitem", "name": "report.pdf", "rect": [0, 100, 600, 24]}
LINK = {"kind": "link", "name": "The Inner Game of Tennis", "rect": [100, 100, 300, 60]}


@pytest.mark.parametrize("hit,raw", [
    ({"kind": "button", "name": "Pause", "rect": [100, 100, 80, 30]}, RAW),
    ({"kind": "button", "name": "Pause", "rect": [98, 100, 90, 30]}, RAW),
    ({"kind": "checkbox", "name": "Muted", "rect": [100, 100, 80, 30]}, RAW),
    ({"kind": "button", "name": "Play all", "rect": [60, 90, 200, 60]}, RAW),
    ({"kind": "control", "name": "", "rect": [130, 105, 20, 20]}, RAW),
    ({"kind": "control", "name": "Icon", "rect": [130, 105, 20, 20]}, RAW),
    ({"kind": "control", "name": "Toolbar", "rect": [0, 90, 900, 60]}, RAW),
    ({"kind": "listitem", "name": "Track 4", "rect": [0, 90, 900, 60]}, RAW),
    ({"kind": "dataitem", "name": "12 KB", "rect": [300, 100, 80, 24]}, ROW),
    ({"kind": "link", "name": "Open", "rect": [280, 100, 40, 24]}, ROW),
    ({"kind": "button", "name": "Submit form", "rect": [0, 0, 900, 600]}, {"kind": "text", "name": "Save", "rect": [100, 100, 80, 30]}),
    ({"kind": "link", "name": "Some card", "rect": [0, 0, 900, 600]}, RAW),
    ({"kind": "edit", "name": "Page 1", "rect": [0, 0, 900, 600]}, LINK),
    ({"kind": "button", "name": "Close tab", "rect": [0, 0, 900, 600]}, dict(RAW, name="")),
    ({"kind": "button", "name": "", "rect": [0, 0, 900, 600]}, RAW), (None, RAW), ({}, RAW)],
    ids=["renamed", "renamed, wider", "another role in the same place", "a longer name", "an icon", "a named icon",
         "what holds it", "its row", "a cell", "a link in a row", "text in a button", "a card's link",
         "a page being written", "no name of its own", "no name there", "nothing readable", "empty"])
def test_ordinary_things_still_count_as_the_control(hit, raw):
    assert drv._same_place(hit, raw)


@pytest.mark.parametrize("hit", [
    {"kind": "button", "name": "Close tab", "rect": [0, 80, 900, 60]}, {"kind": "edit", "name": "Search tabs", "rect": [0, 80, 900, 60]},
    {"kind": "menuitem", "name": "Delete", "rect": [90, 95, 200, 30]}], ids=["a bar", "a box", "a menu"])
@pytest.mark.parametrize("raw", [RAW, dict(LINK, rect=[100, 100, 80, 30])], ids=["a button", "a link"])
def test_another_control_over_it_doesnt(hit, raw):
    assert not drv._same_place(hit, raw)
