"""Bug 21 (25 Dec 2026): a right click, a double click and a click with keys held had no other way when something came
over the target: off_window, where a plain click has one. Now another part of the same control gets the same real click,
judged there with the pointer on it; and a covered right click asks the control itself for its menu. Never through what
covers it, never in text (another point is another word), and never a second press."""

from __future__ import annotations

import os
import sys
import time
from types import SimpleNamespace

import pytest

from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop import driver as drv
from backend.companion.autopilot.types import Command, CommandKind
from tests.test_desktop_driver import fast, installed  # noqa: F401  (fixtures)
from tests.test_drive_full_screen import scene  # noqa: F401
from tests.ui_driver_contract import named

KINDS = [dict(button="right"), dict(count=2), dict(mods=("cmd",)), dict(mods=("shift",)), dict(button="middle")]
EVERY = pytest.mark.parametrize("how", KINDS, ids=["right", "double", "cmd", "shift", "middle"])
BAR = {"kind": "button", "name": "Close tab", "rect": [0, 0, 3000, 60]}


def pressed(w):
    return [s for s in w.shell.sent if s["kind"] == "click" or s["kind"] == "pointer" and s.get("what") != "move"]


def next_rect(w):
    els = w.snap["elements"][str(w.window["hwnd"])][-1]
    return next(e["rect"] for e in els if e.get("name") == "Next")


def cover(w, monkeypatch, covered, over=None):
    """`covered(x, y, down)`: something is over that point; `down`: Oculiz's pointer is on a control. `over`: what."""
    real, send = w.p.element_at, w.shell.input
    x0, y0, w0, h0 = w.window["rect"]

    def at(x, y, full=False):
        moves = [(s["x"], s["y"]) for s in w.shell.sent if s["kind"] == "pointer"]
        down = bool(moves) and moves[-1] != (x0 + w0 / 2, y0 + h0 / 2)
        return dict(over or BAR) if covered(x, y, down) else real(x, y, full)

    def move(kind, **a):
        if kind == "pointer":
            w.move_cursor(a["x"], a["y"])
        return send(kind, **a)

    monkeypatch.setattr(w.p, "element_at", at)
    monkeypatch.setattr(w.shell, "input", move)
    w.menus = []  # (asked for a menu, of what, inputs sent before it)
    w.menu = ""

    def act_on(held, focus_only=False, menu=False):
        w.menus.append((menu, held.info["name"], len(w.shell.sent)))
        return w.menu
    monkeypatch.setattr(w.p, "act_on", act_on)


async def on(d, name, how):
    c = named(await d.observe(), name)
    return await d.act(Command(CommandKind.CLICK, ref=c.ref, **how))


@EVERY
@pytest.mark.parametrize("early", [False, True], ids=["once the pointer is there", "before it goes there"])
async def test_the_same_click_goes_to_a_part_that_isnt_covered(scene, monkeypatch, how, early):  # noqa: F811
    w, d = scene()
    x, y, ww, h = next_rect(w)
    cover(w, monkeypatch, lambda px, py, down: (down or early) and py < y + h * 0.7, dict(BAR, pid=4242))
    r = await on(d, "Next", how)
    got = pressed(w)
    assert r.ok and len(got) == 1 and w.menus == []
    assert y + h * 0.7 <= got[0]["y"] < y + h and x <= got[0]["x"] < x + ww
    assert got[0].get("button", "left") == how.get("button", "left") and got[0].get("count", 1) == how.get("count", 1)
    assert tuple(got[0].get("mods") or ()) == how.get("mods", ())
    await d.close()


@EVERY
async def test_all_of_it_covered_nothing_is_clicked_and_it_says_what_is_in_the_way(scene, monkeypatch, how):  # noqa: F811
    w, d = scene()
    cover(w, monkeypatch, lambda x, y, down: down)
    r = await on(d, "Next", how)
    assert not r.ok and r.reason == errors.OFF_WINDOW and pressed(w) == [] and d.at_point == "Close tab"
    right = how == {"button": "right"}  # only a right click has a menu to ask for
    assert [m[:2] for m in w.menus] == ([(True, "Next")] if right else [])
    await d.close()


@pytest.mark.parametrize("said", ["menu", "unsure"])
async def test_a_covered_right_click_asks_the_control_for_its_menu_and_nothing_follows(scene, monkeypatch, said):  # noqa: F811
    """"unsure": it didn't answer in time, and the menu may be open. No input at all comes after either."""
    w, d = scene()
    cover(w, monkeypatch, lambda x, y, down: down)
    w.menu = said
    r = await on(d, "Next", {"button": "right"})
    assert r.ok and r.changed is None and pressed(w) == [] and not d.at_point
    assert w.menus == [(True, "Next", len(w.shell.sent))]
    await d.close()


@pytest.mark.parametrize("now", [{}, {"name": "Delete"}, {"password": True}, {"pid": 4242},
                                 {"kind": "link", "part": True}, {"kind": "checkbox", "part": True},
                                 {"kind": "control", "name": "", "part": True}],
                         ids=["unreadable", "another button", "private", "another app's", "a link in it",
                              "a checkbox in it", "an unknown part"])
@EVERY
async def test_a_new_point_has_to_be_seen_to_be_the_control(scene, monkeypatch, how, now):  # noqa: F811
    w, d = scene()
    x, y, ww, h = next_rect(w)
    cover(w, monkeypatch, lambda px, py, down: down)
    first = w.p.element_at
    size = [ww / 2, h / 2] if now.get("part") else [ww, h]
    there = {"kind": "button", "name": "Next", "rect": [x, y, *size], **now} if now else None

    def at(px, py, full=False):
        middle = abs(px - x - ww / 2) < 1 and abs(py - y - h / 2) < 1
        return first(px, py, full) if middle else there
    monkeypatch.setattr(w.p, "element_at", at)
    r = await on(d, "Next", how)
    assert not r.ok and pressed(w) == []
    await d.close()


@EVERY
async def test_in_text_the_point_never_moves(scene, monkeypatch, how):  # noqa: F811
    w, d = scene()
    cover(w, monkeypatch, lambda x, y, down: down)
    r = await on(d, "Name", how)
    x0, y0, w0, h0 = w.window["rect"]
    on_it = {(s["x"], s["y"]) for s in w.shell.sent if s["kind"] == "pointer"} - {(x0 + w0 / 2, y0 + h0 / 2)}
    assert not r.ok and r.reason == errors.OFF_WINDOW and pressed(w) == [] and w.menus == []
    assert len(on_it) == 1
    await d.close()


@pytest.mark.parametrize("text,moves_on", [("Next", True), ("the green arrow", False)])
async def test_a_click_at_a_point_moves_only_on_a_control_its_label_names(scene, monkeypatch, text, moves_on):  # noqa: F811
    w, d = scene()
    x, y, ww, h = next_rect(w)
    cover(w, monkeypatch, lambda px, py, down: down and py < y + h * 0.7)
    await d.observe()
    r = await d.act(Command(CommandKind.CLICK_AT, x=x + ww / 2, y=y + h / 2, text=text, count=2))
    assert r.ok is moves_on and len(pressed(w)) == int(moves_on)
    await d.close()


async def test_a_click_that_may_have_landed_is_never_sent_again(scene, monkeypatch):  # noqa: F811
    w, d = scene()
    cover(w, monkeypatch, lambda x, y, down: False)
    send, tried = w.shell.input, []

    def no_answer(kind, **a):
        if kind == "pointer" and a.get("what") == "click":
            tried.append(a)
            raise TimeoutError("it may have landed")
        return send(kind, **a)
    monkeypatch.setattr(w.shell, "input", no_answer)
    r = await on(d, "Next", {"button": "right"})
    assert not r.ok and len(tried) == 1 and w.menus == []
    await d.close()


async def test_stop_ends_the_search_for_a_place(scene, monkeypatch):  # noqa: F811
    w, d = scene()
    cover(w, monkeypatch, lambda x, y, down: down)
    monkeypatch.setattr(d, "stop_requested", lambda: bool(w.shell.sent))
    r = await on(d, "Next", {"button": "right"})
    assert not r.ok and r.reason == errors.STOPPED and pressed(w) == [] and w.menus == []
    await d.close()


async def test_it_is_still_one_step_at_the_gate(scene, monkeypatch):  # noqa: F811
    from backend.companion import act as act_mod

    w, d = scene()
    x, y, ww, h = next_rect(w)
    cover(w, monkeypatch, lambda px, py, down: down and py < y + h * 0.7)
    real, seen = act_mod.act, []

    async def spy(turn, host, action, **kw):
        seen.append(action.kind)
        return await real(turn, host, action, **kw)
    monkeypatch.setattr(act_mod, "act", spy)
    r = await on(d, "Next", {"button": "right"})
    assert r.ok and seen == ["click"] and len(pressed(w)) == 1
    await d.close()


def test_a_rows_own_cell_is_the_row_and_a_link_in_it_isnt():
    row = {"kind": "listitem", "name": "report.pdf", "rect": [0, 0, 400, 20]}
    cell = {"kind": "dataitem", "name": "12 KB", "rect": [300, 0, 80, 20]}
    assert drv._same_control(dict(row), row) and drv._same_control(cell, row)
    assert not drv._same_control(dict(cell, kind="link"), row) and not drv._same_control(dict(cell, kind="checkbox"), row)
    assert not drv._same_control(dict(cell, rect=[300, 20, 80, 20]), row)  # the next row's
    assert not drv._same_control(dict(row, rect=[0, 20, 400, 20]), row)
    assert not drv._same_control(cell, dict(cell, rect=[0, 0, 80, 20]))  # in a sheet the cell itself is the target


# -- macOS: the menu, on made-up elements ---------------------------------------------------------------------------
def _ax(monkeypatch, role="AXButton", sub="", actions=("AXPress", "AXShowMenu"), pid=4242, answer=0, takes=0.0):
    from backend.companion import ax

    ran = []

    def perform(el, a):
        ran.append(a)
        time.sleep(takes)
        return answer
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXUIElementGetPid=lambda el, _: (0, pid), AXUIElementCopyActionNames=lambda el, _: (0, actions),
        AXUIElementIsAttributeSettable=lambda el, a, _: (0, True),
        AXUIElementSetAttributeValue=lambda el, a, v: ran.append(a) or 0, AXUIElementPerformAction=perform))
    monkeypatch.setattr(ax, "_attr", lambda el, a: {"AXRole": role, "AXSubrole": sub}.get(a))
    return ax, ran


@pytest.mark.parametrize("kw,said,did", [
    ({}, "menu", ["AXShowMenu"]),
    ({"actions": ("AXPress",)}, "", []),  # never a press in place of its menu
    ({"role": "AXTextField", "sub": "AXSecureTextField"}, "", []),
    ({"role": "AXTextArea"}, "", []),  # its menu would be the cursor's place, not the point's
    ({"role": ""}, "", []), ({"pid": os.getpid()}, "", []),  # gone; Oculiz's own
    ({"answer": -25206}, "", ["AXShowMenu"]),  # unsupported: nothing was done
    ({"answer": -25204}, "unsure", ["AXShowMenu"])])  # no answer from the app: it may be open
def test_the_menu_is_asked_for_only_where_there_is_one(monkeypatch, kw, said, did):
    ax, ran = _ax(monkeypatch, **kw)
    assert ax.act_on(object(), menu=True) == said and ran == did


def test_no_answer_in_time_is_couldnt_tell(monkeypatch):
    ax, _ran = _ax(monkeypatch, takes=0.4)
    assert ax.act_on(object(), menu=True, timeout=0.05) == "unsure"


def test_windows_has_no_menu_way_yet():
    from backend.companion.platform.base import Held
    from backend.companion.platform.win import WinPlatform

    class Src:
        def act_on(self, *a, **k):
            raise AssertionError("a press in place of the menu")
    p = WinPlatform.__new__(WinPlatform)
    p.src = Src()
    assert p.act_on(Held({}, object()), menu=True) == ""


def test_the_places_tried_are_few():
    assert 0 < len(drv.OTHER_POINTS) <= 4


@pytest.mark.parametrize("early", [False, True], ids=["once the pointer is there", "before it goes there"])
async def test_a_plain_click_takes_a_free_part_too_and_presses_once(scene, monkeypatch, early):  # noqa: F811
    w, d = scene()
    x, y, ww, h = next_rect(w)
    cover(w, monkeypatch, lambda px, py, down: (down or early) and py < y + h * 0.7, dict(BAR, pid=4242))
    w.menu = "press"  # it could press itself too: never both
    r = await on(d, "Next", {})
    got = pressed(w)
    assert r.ok and len(got) == 1 and got[0]["kind"] == "click" and got[0]["y"] >= y + h * 0.7 and w.menus == []
    await d.close()


async def test_oculizs_click_at_another_point_isnt_taken_for_the_users(scene, monkeypatch):  # noqa: F811
    w, d = scene()
    x, y, ww, h = next_rect(w)
    cover(w, monkeypatch, lambda px, py, down: down and py < y + h * 0.7)
    r = await on(d, "Next", {"button": "right"})
    p = pressed(w)[0]
    w.shell.user({"kind": "click", "x": p["x"], "y": p["y"], "button": 1, "mods": []})
    assert r.ok and not d.pause_requested()
    await d.close()
