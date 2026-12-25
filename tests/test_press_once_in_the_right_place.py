"""Bugs 111, 110 and 109: a press that may have run is never made again, never lands in a floating window of the task's
own app, and a drag starts only where the picture still shows what the planner saw. Recordings and fakes only."""

from __future__ import annotations

import concurrent.futures
import sys
import time
from types import SimpleNamespace

import pytest

from backend.companion import ax, escalate, platform, session, uia
from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop import driver as drv
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.base import NoPlatform, NotAttempted, Unsure
from backend.companion.platform.mac import MacPlatform
from backend.companion.platform.win import WinPlatform
from tests.test_covered_pointer_clicks import cover
from tests.test_desktop_driver import World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.test_drag_checks_the_pointer import drag, ends, near
from tests.test_drive_full_screen import scene as drive  # noqa: F401
from tests.test_floating_window_on_top import click, clicks, rect_of, scene  # noqa: F401
from tests.test_uix_own_browser import _driver
from tests.ui_driver_contract import named

LATE = -25204  # kAXErrorCannotComplete


# -- 111: the calls ----------------------------------------------------------------------------------------------------
def mac_app(monkeypatch, answer=0, takes=0.0, role="AXButton", looks=0.0):
    did = []

    def act(name):
        did.append(name)
        time.sleep(takes)
        return answer

    def at(x, y):
        time.sleep(looks)
        return "el", 4242
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXUIElementGetPid=lambda el, _: (0, 4242), AXUIElementCopyActionNames=lambda el, _: (0, ("AXPress",)),
        AXUIElementIsAttributeSettable=lambda el, a, _: (0, True), AXUIElementPerformAction=lambda el, a: act(a),
        AXUIElementSetAttributeValue=lambda el, a, v: act(a)))
    monkeypatch.setattr(ax, "_element_at_point", at)
    monkeypatch.setattr(ax, "_read", lambda el: {"AXRole": role, "AXSubrole": "", "rect": [0, 0, 9, 9]})
    monkeypatch.setattr(ax, "_attr", lambda el, a: role if a == "AXRole" else None)
    return did


MAC = {"press": (lambda: ax.press_at(1, 1, timeout=0.05), "AXButton", "unsure"),
       "value": (lambda: ax.set_value_at(1, 1, "hi", timeout=0.05), "AXTextField", None),
       "value on it": (lambda: ax.set_on("el", "hi", timeout=0.05), "AXTextField", None),
       "its own press": (lambda: ax.act_on("el", timeout=0.05), "AXButton", "unsure")}


@pytest.mark.parametrize("what", MAC)
def test_mac_no_answer_in_time_is_couldnt_tell(monkeypatch, what):
    call, role, said = MAC[what]
    did = mac_app(monkeypatch, takes=0.3, role=role)
    assert call() == said and len(did) == 1


@pytest.mark.parametrize("what", ["press", "value", "value on it"])
def test_mac_the_apps_own_time_running_out_is_too(monkeypatch, what):
    """_app gives an app 0.35 s, less than Oculiz's own wait: that comes back as an error, and counted as pressed."""
    call, role, said = MAC[what]
    mac_app(monkeypatch, answer=LATE, role=role)
    assert call() == said


@pytest.mark.parametrize("answer,press,value", [(0, "ran", True), (-25206, "unsupported", False)])
def test_mac_a_real_answer_is_as_before(monkeypatch, answer, press, value):
    mac_app(monkeypatch, answer=answer)
    assert ax.press_at(1, 1) == press
    mac_app(monkeypatch, answer=answer, role="AXTextField")
    assert ax.set_value_at(1, 1, "hi") is value


def test_the_cursor_alone_is_never_couldnt_tell(monkeypatch):
    mac_app(monkeypatch, takes=0.3, role="AXTextField")
    assert ax.act_on("el", focus_only=True, timeout=0.05) == "" and ax.focus_at(1, 1, timeout=0.05) == "unsupported"


@pytest.mark.parametrize("mod", [ax, uia])
def test_what_broke_or_never_began_did_nothing(monkeypatch, mod):
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "_log_failure", lambda e: None)
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        monkeypatch.setattr(mod, "_pool", lambda: pool)
        monkeypatch.setattr(mod, "_inflight", None)
        assert mod._answer(lambda: 1 / 0, 0.5, "broke", "late") == "broke"
        ran = []
        pool.submit(time.sleep, 0.2)
        assert mod._answer(lambda: ran.append(1), 0.05, "broke", "late") == "broke"
    assert ran == []  # its turn came, and it did nothing


class Late(Exception):
    hresult = -2146233083


def win_app(monkeypatch, error=None, takes=0.0):
    did = []

    def go(*a):
        did.append(a)
        time.sleep(takes)
        if error:
            raise error
    el = SimpleNamespace(CurrentIsPassword=False, CurrentControlType=50000, CurrentIsReadOnly=False,
                         GetCurrentPattern=lambda pid: SimpleNamespace(QueryInterface=lambda i: SimpleNamespace(
                             Invoke=go, SetValue=go, CurrentIsReadOnly=False)))
    mod = SimpleNamespace(tagPOINT=lambda x, y: None, IUIAutomationInvokePattern=1, IUIAutomationValuePattern=2)
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "_pool", lambda: concurrent.futures.ThreadPoolExecutor(1))  # a stuck thread is left behind
    monkeypatch.setattr(uia, "_inflight", None)
    monkeypatch.setattr(uia, "_log_failure", lambda e: None)
    monkeypatch.setattr(uia, "_uia", lambda: SimpleNamespace(ElementFromPoint=lambda p: el))
    monkeypatch.setitem(uia._state, "mod", mod)
    monkeypatch.setattr(uia, "_is_page_doc", lambda e: False)
    return el, did


@pytest.mark.parametrize("error,takes,press,own,value", [
    (Late(), 0, "unsure", "unsure", None), (None, 0.3, "unsure", "unsure", None),
    (ValueError(), 0, "unsupported", "", False), (None, 0, "ran", "press", True)],
    ids=["its own time ran out", "ours did", "refused", "done"])
def test_windows_says_the_same(monkeypatch, error, takes, press, own, value):
    el, did = win_app(monkeypatch, error, takes)
    t = 0.05 if takes else 0.8
    assert uia.press_at(1, 1, timeout=t) == press
    assert uia.act_on(el, timeout=t) == own
    assert uia.set_on(el, "hi", timeout=t) is value
    assert len(did) == 3


@pytest.mark.parametrize("cls", [MacPlatform, WinPlatform])
def test_the_platform_passes_it_on(cls):
    said = {}
    p = cls.__new__(cls)
    p.src = SimpleNamespace(press_at=lambda x, y: said["p"], set_value_at=lambda x, y, v: said["v"])
    p._map = lambda: SimpleNamespace(to_phys=lambda x, y: (x, y))
    box = {"rect": [0, 0, 10, 10]}
    said.update(p="unsure", v=None)
    for a in ("press", "set_value"):
        with pytest.raises(Unsure):
            p.perform(box, a, "x")
    said.update(p="unsupported", v=False)
    with pytest.raises(NotAttempted):
        p.perform(box, "press")
    assert p.perform(box, "set_value", "x") is False


# -- 111: who asks -----------------------------------------------------------------------------------------------------
async def test_a_press_with_no_answer_is_the_only_one(scene, monkeypatch):  # noqa: F811
    w, d = scene("nothing")
    pressed = []
    monkeypatch.setattr(w.src, "press_at", lambda x, y: pressed.append(1) or "unsure")
    r = await click(d)
    assert pressed == [1] and clicks(w) == [] and [s for s in w.shell.sent if s["kind"] in ("key", "keys")] == []
    assert r.ok and r.changed is None and d.last_outcome.result == escalate.UNSURE
    await d.close()


async def test_one_that_shows_it_worked_is_done(scene, monkeypatch):  # noqa: F811
    w, d = scene("nothing")
    monkeypatch.setattr(w.src, "press_at", lambda x, y: w.clicked(x, y) or "unsure")
    r = await click(d)
    assert r.ok and w.screen == "after" and len(d.last_outcome.attempts) == 1
    await d.close()


@pytest.mark.parametrize("took", [True, False])
async def test_typed_words_with_no_answer_are_read_back_never_typed_again(scene, monkeypatch, took):  # noqa: F811
    w, d = scene("nothing")
    box = named(await d.observe(), "Name")
    sets = []

    def set_value(x, y, v):
        sets.append(v)
        if took:
            next(e for e in w.before if e["name"] == "Name")["value"] = v
    monkeypatch.setattr(w.src, "set_value_at", set_value)
    monkeypatch.setattr(w.src, "value_at", lambda x, y: next(e for e in w.before if e["name"] == "Name").get("value", ""))
    r = await d.act(Command(CommandKind.TYPE, ref=box.ref, text="Asha"))
    assert sets == ["Asha"] and w.shell.sent == [] and r.ok
    assert r.changed is (True if took else None)
    await d.close()


def test_a_guided_value_with_no_answer_is_read_back(monkeypatch):
    class P(NoPlatform):
        now = "old"

        def perform(self, element, action, value=None):
            raise Unsure(action)

        def value_of(self, element):
            return self.now
    p = P()
    prev = platform.install(p)
    try:
        assert session.HOST.set_value_at(1, 1, "new") is False
        p.now = "new"
        assert session.HOST.set_value_at(1, 1, "new") is True
    finally:
        platform.install(prev)


@pytest.mark.parametrize("raises,keys", [(Unsure("press"), 0), (NotAttempted("gone"), 1)])
async def test_the_browsers_back_is_never_pressed_twice(monkeypatch, raises, keys):
    class P(NoPlatform):
        def perform(self, *a):
            raise raises
    prev = platform.install(P())
    try:
        d, sent = _driver(), []

        async def shell(done, what, **a):
            sent.append(what)
            return done(True)
        monkeypatch.setattr(d, "_shell", shell)
        d._page = {"back": {"rect": [0, 0, 9, 9]}}
        r = await d._back(lambda ok, changed=None, reason="": SimpleNamespace(ok=ok))
        assert r.ok and len(sent) == keys
    finally:
        platform.install(prev)


# -- 110 ---------------------------------------------------------------------------------------------------------------
def own_window(w, rect, layer=3, title="Picture in Picture"):
    w.src.front_infos = [w.src.info(w.window["app"], w.window["pid"], 9001, list(rect), title, layer=layer)]


def grown(r, by):
    return [r[0] - by, r[1] - by, r[2] + 2 * by, r[3] + 2 * by]


@pytest.mark.parametrize("layer", [3, 8, 101])
@pytest.mark.parametrize("by", [0, 100], ids=["its size", "larger"])
async def test_a_floating_window_of_the_same_app_never_takes_the_press(scene, layer, by):  # noqa: F811
    w, d = scene("nothing")
    own_window(w, grown(rect_of(w, "Next"), by), layer)  # the test's window has a "Close" button all over it
    r = await click(d)
    assert (r.ok, r.reason) == (False, errors.OFF_WINDOW) and d.at_point == "Close"
    assert w.pressed == [] and clicks(w) == [] and w.in_app == [] and w.shows == [] and w.screen == "before"
    await d.close()


async def test_over_a_part_of_it_the_press_goes_beside(scene):  # noqa: F811
    w, d = scene("nothing")
    x, y, ww, h = rect_of(w, "Next")
    own_window(w, [x - 5, y - 5, ww * 0.6 + 5, h + 10])
    r = await click(d)
    assert r.ok and w.pressed == [(w.window["pid"], "Next")] and w.screen == "after"
    await d.close()


async def test_typed_words_dont_go_into_it_either(scene):  # noqa: F811
    w, d = scene("nothing")
    ref = named(await d.observe(), "Name").ref
    own_window(w, grown(rect_of(w, "Name"), 20))
    r = await d.act(Command(CommandKind.TYPE, ref=ref, text="Asha"))
    assert r.reason == errors.OFF_WINDOW and w.shell.sent == [] and w.pressed == []
    await d.close()


@pytest.mark.parametrize("now", ["itself", "nothing read"])
async def test_a_real_menu_or_dropdown_still_works(scene, monkeypatch, now):  # noqa: F811
    """What is at the point is the item itself."""
    w, d = scene("nothing")
    own_window(w, grown(rect_of(w, "Next"), 30), 101, "")
    item = dict(w.control_at(*[rect_of(w, "Next")[i] + rect_of(w, "Next")[i + 2] / 2 for i in (0, 1)]), pid=w.window["pid"])
    monkeypatch.setattr(w.src, "element_detail", lambda x, y: item if now == "itself" else None)
    monkeypatch.setattr(w.src, "press_at", lambda x, y: w.clicked(x, y) or "ran")
    r = await click(d)
    assert r.ok and w.screen == "after"
    await d.close()


BTN = {"kind": "button", "name": "Inbox (3)", "rect": [100, 100, 80, 30]}


@pytest.mark.parametrize("now,want,in_it,same", [
    ({}, {}, False, True),
    ({"name": "Inbox (4)"}, {}, False, True),  # a count that ticks
    ({"name": "Close"}, {}, False, False),  # the same size, the same kind, another name
    ({"name": "Close"}, {}, True, False),
    ({"name": ""}, {}, False, True), ({"name": "", "kind": "checkbox"}, {}, False, False),
    ({"name": "3"}, {"name": "4"}, False, True),  # only the count
    ({"name": "Close"}, {"name": "(unlabelled)"}, False, True),  # no name to go by: its kind and place
    ({"rect": [300, 300, 80, 30]}, {}, False, False),  # the name in another place
    ({"rect": [110, 105, 20, 20], "kind": "control", "name": "arrow"}, {}, True, True),  # its icon
    ({"rect": [110, 105, 20, 20], "kind": "text", "name": "Inbox"}, {}, False, True),  # its text
    ({"rect": [50, 50, 400, 300], "kind": "control", "name": "Actions"}, {}, True, True),  # the box around it
    ({"rect": [50, 50, 400, 300], "kind": "control", "name": ""}, {}, False, False),  # a video over it
    ({"rect": [110, 105, 20, 20], "kind": "control", "name": "LIVE"}, {}, False, False),  # words of a window over it
], ids=lambda v: None)
def test_what_is_there_is_the_control_meant(now, want, in_it, same):
    got = {**BTN, **now}
    meant = {**BTN, **want, **({"in_popup": 9} if in_it else {})}
    assert escalate._is_the_control(got, meant, in_it) is same


def test_an_items_own_menu_is_known_from_the_look(scene):  # noqa: F811
    from backend.companion.autopilot.desktop.look import gather

    w, d = scene("nothing")
    own_window(w, [300, 300, 200, 200], 101)
    real = w.p.snapshot
    w.p.snapshot = lambda win, area, **k: [dict(BTN, rect=[310, 310, 80, 20])] if win.get("hwnd") == 9001 else real(win, area, **k)
    got = gather(d.scope)[0]
    assert [c["in_popup"] for c in got if c.get("in_popup")] == [9001]


# -- 109 ---------------------------------------------------------------------------------------------------------------
def canvas(w, d, monkeypatch, same=True, named_start=None):
    """Nothing readable where the drag starts; `same`: the picture there is as the planner saw it."""
    looked = []
    cover(w, monkeypatch, lambda x, y, down: False)
    monkeypatch.setattr(w.p, "element_at", lambda x, y, full=False: named_start if near((x, y), ends(w)[0]) else None)
    monkeypatch.setattr(w.p, "capture_area", lambda r: "now", raising=False)
    monkeypatch.setattr(drv.spot, "planned", lambda f, x, y, win: ((x, y, 9, 9), "then"))
    monkeypatch.setattr(drv.spot, "same", lambda a, b: looked.append(len(w.shell.sent)) or same)
    d.planner_frame = object()
    return looked


def drags(w):
    return [s for s in w.shell.sent if s.get("what") == "drag"]


@pytest.mark.parametrize("same", [True, False])
async def test_a_drag_from_a_canvas_goes_only_if_it_still_looks_as_it_did(drive, monkeypatch, same):  # noqa: F811
    w, d = drive()
    looked = canvas(w, d, monkeypatch, same)
    r = await drag(w, d, "the shape")
    assert set(looked) == {1}  # once the pointer is there, and before the button goes down
    assert (r.ok, len(drags(w))) == ((True, 1) if same else (False, 0)) and (same or r.reason == drv.SCREEN_CHANGED)
    await d.close()


async def test_a_start_with_the_name_meant_needs_no_picture(drive, monkeypatch):  # noqa: F811
    w, d = drive()
    start = ends(w)[0]
    looked = canvas(w, d, monkeypatch, True, {"kind": "listitem", "name": "Photo", "rect": [start[0] - 9, start[1] - 9, 18, 18]})
    assert (await drag(w, d, "Photo")).ok and looked == [1]  # only its end is held to it (bug 128)
    await d.close()


async def test_the_next_stroke_of_a_drawing_goes_on(drive, monkeypatch):  # noqa: F811
    """Chosen from the same picture, it starts where the first one drew."""
    w, d = drive()
    canvas(w, d, monkeypatch)
    assert (await drag(w, d, "line")).ok
    monkeypatch.setattr(drv.spot, "same", lambda a, b: False)
    assert (await drag(w, d, "line")).ok and len(drags(w)) == 2
    d.planner_frame = object()  # a new picture shows the first ones
    assert (await drag(w, d, "line")).reason == drv.SCREEN_CHANGED
    await d.close()
