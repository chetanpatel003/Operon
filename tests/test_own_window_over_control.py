"""Bugs 127, 128 and 108: an ordinary window the app opened over the control takes no press meant for it, a drag's end
still looks as the planner saw it, and on the Mac a drag that starts on selected text is known. Fakes only."""

from __future__ import annotations

import base64
import io
import sys
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from backend.companion import ax
from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop import driver as drv
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.mac import MacPlatform
from tests.test_covered_pointer_clicks import cover
from tests.test_desktop_driver import fast, installed  # noqa: F401  (fixtures)
from tests.test_drag_checks_the_pointer import drag, ends, near
from tests.test_drive_full_screen import scene as drive  # noqa: F401
from tests.test_floating_window_on_top import clicks, rect_of, scene  # noqa: F401
from tests.test_press_once_in_the_right_place import drags, grown
from tests.ui_driver_contract import named


# -- 127 ---------------------------------------------------------------------------------------------------------------
def opened(w, rect, modal=False, monkeypatch=None):
    """A window the app opens after the look, with a "Close" button all over it. Raising the task's own window puts it
    behind, unless it is modal."""
    w.src.front_infos = [w.src.info(w.window["app"], w.window["pid"], 9001, list(rect), "Second window", layer=0)]
    raised = []

    def show(win):
        raised.append(win["hwnd"])
        if not modal:
            w.src.front_infos = []
        return True
    monkeypatch.setattr(w.p, "show_window", show)
    return raised


async def press_next(w, d, rect, modal, monkeypatch):
    ref = named(await d.observe(), "Next").ref
    raised = opened(w, rect, modal, monkeypatch)
    return await d.act(Command(CommandKind.CLICK, ref=ref)), raised


@pytest.mark.parametrize("by", [40, 100], ids=["small", "larger"])
async def test_a_second_window_is_put_behind_and_the_control_pressed(scene, monkeypatch, by):  # noqa: F811
    w, d = scene("nothing")
    r, raised = await press_next(w, d, grown(rect_of(w, "Next"), by), False, monkeypatch)
    assert r.ok and raised == [w.window["hwnd"]] and w.pressed == [(w.window["pid"], "Next")] and w.screen == "after"
    await d.close()


@pytest.mark.parametrize("by", [40, 100], ids=["small", "larger"])
async def test_under_a_modal_dialog_nothing_is_pressed_and_it_says_what_is_there(scene, monkeypatch, by):  # noqa: F811
    w, d = scene("nothing")
    r, raised = await press_next(w, d, grown(rect_of(w, "Next"), by), True, monkeypatch)
    assert (r.ok, r.reason) == (False, errors.OFF_WINDOW) and d.at_point == "Close" and raised
    assert w.pressed == [] and clicks(w) == [] and w.in_app == [] and w.screen == "before"
    await d.close()


async def test_a_part_that_shows_is_pressed_and_nothing_raised(scene, monkeypatch):  # noqa: F811
    w, d = scene("nothing")
    x, y, ww, h = rect_of(w, "Next")
    r, raised = await press_next(w, d, [x - 100, y - 40, 100 + ww * 0.6, h + 80], False, monkeypatch)
    assert r.ok and raised == [] and w.pressed == [(w.window["pid"], "Next")]
    await d.close()


class One:
    """One point: the ordinary window there and what is read in it."""

    def __init__(self, hwnd, now):
        self.hwnd, self.now, self.reads = hwnd, now, 0

    def windows(self, area=None, point=None):
        return SimpleNamespace(popups=[], under={"hwnd": self.hwnd, "pid": 7, "title": "Save"} if self.hwnd else {})

    def element_at(self, x, y, full=False):
        self.reads += 1
        return self.now


OK = {"kind": "button", "name": "OK", "rect": [10, 10, 80, 24]}
BOX = {"kind": "control", "name": "", "rect": [0, 0, 400, 300]}


@pytest.mark.parametrize("hwnd,now,want,over", [
    (2, dict(OK, name="Close"), dict(OK, in_window=2), ""),   # the dialog's own control: as before, whatever it reads
    (2, dict(OK), dict(OK, in_window=1), ""),                 # a sheet: its controls are read with the main window
    (2, None, dict(OK, in_window=1), ""),                     # nothing can be read there: as before
    (2, dict(OK, name="Close"), dict(OK, in_window=1), "Close"), (2, BOX, dict(OK, in_window=1), "Save"),
    (1, dict(OK, name="Close"), dict(OK, in_window=1), ""), (0, dict(OK, name="Close"), dict(OK, in_window=1), "")],
    ids=["its own", "a sheet", "unread", "another", "a box over it", "the task's window", "no window"])
def test_whose_control_it_is(hwnd, now, want, over):
    from backend.companion import escalate

    p, scope = One(hwnd, now), SimpleNamespace(window={"hwnd": 1, "pid": 7}, already_open=set())
    assert escalate.own_window_over(p, scope, 50, 20, want) == over
    assert escalate.own_window_over(p, scope, 50, 20, want, movable=False) == ""  # raising may uncover it
    assert escalate.on_top(p, scope, 50, 20, want) is (None if not hwnd else not over)


# -- 128 ---------------------------------------------------------------------------------------------------------------
FOLDERS = ["Photos", "Taxes 2026", "Music", "Old letters"]


def screen(w, order, lit=None, fill="white"):
    """The window as a picture, with a list of folders where the drag ends."""
    x, y, ww, h = (int(v) for v in w.window["rect"])
    img = Image.new("RGB", (ww, h), fill)
    g, (ex, ey) = ImageDraw.Draw(img), (ends(w)[1][0] - x, ends(w)[1][1] - y)
    for i, name in enumerate(order):
        top = ey - 58 + i * 24
        if name == lit:
            g.rectangle([ex - 90, top - 4, ex + 28, top + 20], fill=(180, 205, 250))
        g.text((ex - 70, top), name, fill="black", font_size=16)
    return img


def pictured(w, d, monkeypatch, before, nows):
    """The planner answered the picture `before`; every fresh capture is the next of `nows` (the last one stays)."""
    x, y, ww, h = w.window["rect"]
    cover(w, monkeypatch, lambda *a: False)
    monkeypatch.setattr(w.p, "element_at", lambda px, py, full=False: None)
    out = io.BytesIO()
    before.save(out, "PNG")
    d.planner_frame = SimpleNamespace(b64=base64.b64encode(out.getvalue()).decode(), origin=(x, y), scale=1.0, px=before.size)
    nows = list(nows)

    def capture(r):
        end = near((r[0] + r[2] / 2, r[1] + r[3] / 2), ends(w)[1]) or r[1] + r[3] > ends(w)[1][1] - 5
        img = nows.pop(0) if end and len(nows) > 1 else nows[0]
        return img.crop(tuple(round(v) for v in (r[0] - x, r[1] - y, r[0] - x + r[2], r[1] - y + r[3])))
    monkeypatch.setattr(w.p, "capture_area", capture, raising=False)
    monkeypatch.setattr(drv, "STILL_S", 0)


@pytest.mark.parametrize("now,goes", [
    ("the same", True), ("the folder is lit", True), ("the folders have moved", False), ("it keeps changing", True)])
async def test_a_drag_ends_where_the_planner_saw_it(drive, monkeypatch, now, goes):  # noqa: F811
    w, d = drive()
    same, moved = screen(w, FOLDERS), screen(w, ["Bank", *FOLDERS[:3]])
    nows = {"the same": [same], "the folder is lit": [screen(w, FOLDERS, lit=FOLDERS[2])],
            "the folders have moved": [moved], "it keeps changing": [moved, screen(w, ["x", "Bank", "Car", "Dogs, cats"])]}[now]
    pictured(w, d, monkeypatch, same, nows)
    r = await drag(w, d, "the file")
    assert (r.ok, len(drags(w))) == (goes, int(goes)) and (goes or r.reason == drv.SCREEN_CHANGED)
    if not goes:
        assert [s.get("what", s["kind"]) for s in w.shell.sent] == ["move"]  # the button never went down
    await d.close()


async def test_a_stroke_that_ends_on_an_earlier_one_goes(drive, monkeypatch):  # noqa: F811
    w, d = drive()
    same = screen(w, FOLDERS)
    pictured(w, d, monkeypatch, same, [same])
    assert (await drag(w, d, "line")).ok
    pictured_frame = d.planner_frame
    pictured(w, d, monkeypatch, same, [screen(w, ["Bank", *FOLDERS[:3]])])
    d.planner_frame = pictured_frame
    assert (await drag(w, d, "line")).ok and len(drags(w)) == 2
    await d.close()


# -- 108: a click that clears a selection does nothing else ----------------------------------------------------------
@pytest.mark.parametrize("what,clicks_it", [
    ({"kind": "link", "name": "Read more"}, False), ({"kind": "button", "name": "Send"}, False),
    ({"kind": "tab", "name": "Reviews"}, False), ({"kind": "combobox", "name": "Size"}, False),
    ({"kind": "combobox", "name": "Search", "editable": True}, True), ({"kind": "edit", "name": "Body", "editable": True}, True),
    ({"kind": "control", "name": "It has been a while"}, True), ({"kind": "listitem", "name": "A point in a list"}, True),
    ({"kind": "dataitem", "name": "12 KB"}, True), (None, True)],
    ids=lambda v: (v or {}).get("name", "unread") if not isinstance(v, bool) else "")
async def test_selected_words_are_let_go_by_a_click_only_where_it_does_nothing_else(drive, monkeypatch, what, clicks_it):  # noqa: F811
    w, d = drive()
    w.screen = "after"
    cover(w, monkeypatch, lambda *a: False)
    (x, y), _ = ends(w)
    there = dict(what, rect=[x - 40, y - 10, 80, 20]) if what else None
    monkeypatch.setattr(w.p, "element_at", lambda px, py, full=False: there if near((px, py), (x, y)) else None)
    monkeypatch.setattr(w.p, "in_text_selection", lambda px, py: True, raising=False)
    r = await drag(w, d, (what or {}).get("name") or "words")
    sent = [s.get("what", s["kind"]) for s in w.shell.sent]
    if clicks_it:
        assert r.ok and sent == ["move", "click", "drag"]
    else:
        assert (r.ok, r.reason) == (False, drv.SELECTED_ACTS) and sent == ["move"]
    await d.close()


async def test_the_planner_is_told_how_to_go_on():
    from backend.companion.autopilot.fake_driver import FakeDriver, Screen
    from backend.companion.autopilot.types import ActResult, Lane
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost

    from tests.test_click_as_seen import frame, screen as shot

    d = FakeDriver([Screen("s", [], image=frame(shot()), title="App", where="App")], lane=Lane.DESKTOP,
                   results=[ActResult(ok=False, changed=None, reason=drv.SELECTED_ACTS, ms=1)])
    plan = ScriptedPlanner(['drag 100,100 300,120 "Read more"\ndone "Selected."\n', 'done "It is a link."\n'])
    modes.set_consent(Mode.DRIVE, True)
    try:
        await Engine(goal="select those words", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                     mode=Mode.DRIVE).run()
    finally:
        modes.set_consent(Mode.DRIVE, False)
    assert len(plan.requests) == 2 and "Click plain text" in plan.requests[1].history


# -- 108: what is selected, on the Mac ---------------------------------------------------------------------------------------------------------------
class Text:
    """An element: text 10 points a letter wide, its selection as numbers (a text box) or as places (a web page)."""

    def __init__(self, sel=None, web=False, parent=None, sub=""):
        self.sel, self.web, self.parent, self.sub = sel, web, parent, sub

    def attr(self, name):
        if name == "AXParent":
            return self.parent
        if name == "AXSubrole":
            return self.sub
        if self.sel is None:
            return None
        return self.sel if name == ("AXSelectedTextMarkerRange" if self.web else "AXSelectedTextRange") else None

    def ask(self, what, arg):
        if what in ("AXRangeForPosition", "AXTextMarkerForPosition"):
            i = int(arg[0] // 10)
            return i if self.web else (i, 1)
        if what == "AXTextMarkerRangeForUnorderedTextMarkers":
            return min(arg), abs(arg[0] - arg[1])
        return arg[1] if what == "AXLengthForTextMarkerRange" else None


@pytest.fixture
def text(monkeypatch):
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXValueCreate=lambda k, p: p, kAXValueCGPointType=1, kAXValueCFRangeType=2,
        AXValueGetValue=lambda v, k, _: (True, v), AXTextMarkerRangeCopyStartMarker=lambda r: r[0],
        AXTextMarkerRangeCopyEndMarker=lambda r: r[0] + r[1]))
    monkeypatch.setitem(sys.modules, "Quartz", SimpleNamespace(CGPoint=lambda x, y: (x, y)))
    monkeypatch.setattr(ax, "_attr", lambda el, a: el.attr(a))
    monkeypatch.setattr(ax, "_ask", lambda el, what, arg: el.ask(what, arg))

    def at(el, x):
        monkeypatch.setattr(ax, "_element_at_point", lambda px, py: (el, 4242))
        p = MacPlatform.__new__(MacPlatform)
        p.src = SimpleNamespace(in_selection=ax.in_selection)
        return p.in_text_selection(x, 5)
    return at


@pytest.mark.parametrize("web", [False, True], ids=["a text box", "a web page"])
@pytest.mark.parametrize("x,on", [(55, False), (65, True), (105, True), (165, False)])
def test_mac_knows_what_text_is_selected(text, web, x, on):
    assert text(Text((6, 10), web), x) is on
    assert text(Text(parent=Text(parent=Text((6, 10), web))), x) is on  # a piece inside the text


@pytest.mark.parametrize("el", [Text(), Text((6, 0)), Text((6, 0), True), Text((6, 10), sub="AXSecureTextField"), None],
                         ids=["no text", "just the cursor", "a page's cursor", "a private field", "nothing"])
def test_mac_nothing_selected_there(text, el):
    assert text(el, 65) is False


def test_mac_a_read_that_fails_is_no(text, monkeypatch):
    monkeypatch.setattr(ax, "_ask", lambda *a: None)
    assert text(Text((6, 10)), 65) is False and text(Text((6, 10), True), 65) is False
