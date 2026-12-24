"""Bug 34: on the Mac, escalate.on_top saw ordinary windows only (level 0). With a floating window of another app (a
picture-in-picture video, a panel) over the target it said the task's window was on top, and Background's ladder pressed
or clicked into the floating window. Recordings and fakes only."""

from __future__ import annotations

import pytest

from types import SimpleNamespace

from backend.companion import act, ax, escalate, macos
from backend.companion.autopilot import errors
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.base import NotAttempted, Unsure
from tests.test_covering_window import CALL, put_over, shows
from tests.test_desktop_driver import World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.ui_driver_contract import named


def rect_of(w, name):
    els = w.snap["elements"][str(w.window["hwnd"])][-1]
    return next(e["rect"] for e in els if e.get("name") == name)


def holds(b, x, y):
    return b["X"] <= x < b["X"] + b["Width"] and b["Y"] <= y < b["Y"] + b["Height"]


def mac(w, monkeypatch, there=True, app_press="ran"):
    """What macOS does: a press or a read by point goes to the window on top there; an app asked itself answers for its
    own window. `there`: what a floating window's app says it has at a point."""
    w.pressed, w.in_app, w.app_press = [], [], app_press

    def element(x, y):
        i = next((i for i in w.src.front_infos if holds(i["kCGWindowBounds"], x, y)
                  and i["kCGWindowOwnerPID"] in (777, w.window["pid"]) and there is not False), None)
        if i is not None:
            b = i["kCGWindowBounds"]
            return {"kind": "button", "name": "Close", "rect": [b["X"], b["Y"], b["Width"], b["Height"]],
                    "pid": i["kCGWindowOwnerPID"]}
        return dict(w.control_at(x, y) or {}, pid=w.window["pid"])

    def press(x, y):
        e = element(x, y)
        w.pressed.append((e["pid"], e.get("name")))
        if e["pid"] == w.window["pid"]:
            w.clicked(x, y)
        return "ran"

    def act_in(pid, x, y, what, want, value=""):
        w.in_app.append((pid, what, want["name"], value))
        if what == "focus":
            w.snap["focused"] = {k: want.get(k) for k in ("kind", "name", "rect")}
            return "ran" if w.app_press != "unsupported" else "unsupported"
        if w.app_press != "ran":
            return w.app_press
        if what == "press":
            w.clicked(x, y)
        else:
            next(e for e in w.before if e["name"] == want["name"])["value"] = value
        return "ran"
    monkeypatch.setattr(w.src, "element_detail", element)
    monkeypatch.setattr(w.src, "press_at", press)
    monkeypatch.setattr(w.src, "act_in", act_in)
    monkeypatch.setattr(w.src, "has_at", lambda pid, x, y: there)


@pytest.fixture
def scene(installed, monkeypatch):  # noqa: F811
    def go(over=None, there=True, app_press="ran", **cover):
        w = installed(World(load("finder"), "mac", 2.0))
        d = make(w)
        mac(w, monkeypatch, there, app_press)
        w.shows = shows(w, monkeypatch)
        if over != "nothing":
            put_over(w, over, **cover)
        return w, d
    return go


def clicks(w):
    return [s for s in w.shell.sent if s["kind"] == "click"]


async def click(d, name="Next"):
    ref = named(await d.observe(), name).ref
    return await d.act(Command(CommandKind.CLICK, ref=ref))


def middle(r):
    return r[0] + r[2] / 2, r[1] + r[3] / 2


# -- Background's ladder -------------------------------------------------------------------------------------------------
async def test_the_control_under_a_floating_window_is_pressed_through_its_own_app(scene):
    w, d = scene()
    r = await click(d)
    assert r.ok and r.changed and w.screen == "after"
    assert w.pressed == [] and clicks(w) == [] and w.in_app == [(w.window["pid"], "press", "Next", "")]
    await d.close()


async def test_when_its_app_cannot_press_it_nothing_is_and_it_says_what_is_over_it(scene):
    w, d = scene(app_press="unsupported")
    r = await click(d)
    assert not r.ok and r.reason == errors.OFF_WINDOW and d.covered["hwnd"] == CALL
    assert w.pressed == [] and clicks(w) == [] and w.screen == "before"
    assert [s for s in w.shell.sent if s["kind"] in ("key", "keys", "type")] == []
    await d.close()


async def test_a_press_that_gave_no_answer_is_never_repeated(scene):
    w, d = scene(app_press="unsure")
    await click(d)
    assert len(w.in_app) == 1 and w.pressed == [] and clicks(w) == []
    assert d.last_outcome.result == escalate.UNSURE
    await d.close()


@pytest.mark.parametrize("part", ["left", "middle"])
async def test_a_floating_window_over_part_of_it_is_passed_by(scene, part):
    """The press goes where the control is free, not to its covered centre."""
    w, d = scene("nothing")
    x, y, ww, h = rect_of(w, "Next")
    put_over(w, [x - 5, y - 5, ww * 0.6 + 5, h + 10] if part == "left" else [x + ww * 0.4, y - 5, ww * 0.2, h + 10])
    r = await click(d)
    assert r.ok and w.pressed == [(w.window["pid"], "Next")] and w.in_app == [] and w.screen == "after"
    await d.close()


@pytest.mark.parametrize("there", [False, None])
async def test_a_window_with_nothing_there_or_that_cannot_say_stops_nothing(scene, there):
    w, d = scene(there=there)
    x, y = middle(rect_of(w, "Next"))
    assert escalate.on_top(w.p, d.scope, x, y) is (True if there is False else None)
    await click(d)
    assert w.in_app == [] and len(w.pressed) == 1 and w.shows == []  # as before
    await d.close()


async def test_text_goes_in_through_the_app_too(scene):
    w, d = scene()
    ref = named(await d.observe(), "Name").ref
    r = await d.act(Command(CommandKind.TYPE, ref=ref, text="Asha"))
    assert r.ok and w.in_app == [(w.window["pid"], "set_value", "Name", "Asha")] and clicks(w) == []
    await d.close()


async def test_under_an_ordinary_window_nothing_is_pressed_through_the_app(scene):
    w, d = scene(floating=False)
    r = await click(d)
    assert r.reason == errors.OFF_WINDOW and w.in_app == [] and w.pressed == [] and clicks(w) == []
    await d.close()


async def test_under_an_ordinary_and_a_floating_window_neither(scene):
    w, d = scene()
    w.src.front_infos.append(w.src.info("Marble", 778, 9002, w.window["rect"], "Notes"))
    r = await click(d)
    assert r.reason == errors.OFF_WINDOW and w.in_app == [] and w.pressed == [] and clicks(w) == []
    await d.close()


# -- on_top ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("what, layer, own, want", [
    ("another app's panel", 3, False, False), ("another app's high window", 1000, False, False),
    ("the app's own menu", 101, True, True), ("the app's own popup", 3, True, True), ("the app's own dialog", 0, True, True),
    ("another app's ordinary window", 0, False, False)])
def test_whose_window_is_there(scene, what, layer, own, want):
    w, d = scene("nothing")
    w.src.front_infos = [w.src.info(w.window["app"] if own else "Quarkle", w.window["pid"] if own else 777, CALL,
                                    w.window["rect"], what, layer=layer)]
    assert escalate.on_top(w.p, d.scope, *middle(w.window["rect"])) is want


def test_what_is_under_the_apps_own_menu_is_not_over_it(scene):
    """The menu is open over the floating window: a click in the menu is the task's."""
    w, d = scene()
    x, y = middle(w.window["rect"])
    menu = w.src.info(w.window["app"], w.window["pid"], 9003, [x - 50, y - 50, 100, 100], "", layer=101)
    w.src.front_infos.insert(0, menu)
    assert escalate.on_top(w.p, d.scope, x, y) is True
    w.src.front_infos.reverse()  # and the other way round it is covered
    assert escalate.on_top(w.p, d.scope, x, y) is False


@pytest.mark.parametrize("over", ["overlay", "pid", "clear"])
def test_oculiz_and_clear_windows_never_count(scene, over):
    w, d = scene()
    i = w.src.front_infos[0]
    if over == "overlay":
        i.update(kCGWindowOwnerName="Oculiz", kCGWindowName="Oculiz Companion")
    elif over == "pid":
        i.update(kCGWindowOwnerPID=next(iter(w.src.own_pids())))
    else:
        i.update(kCGWindowAlpha=0.0)
    assert escalate.on_top(w.p, d.scope, *middle(w.window["rect"])) is True


def test_the_dock_covers_only_where_it_has_an_icon(scene, monkeypatch):
    """macOS lists the Dock's window as the whole display."""
    w, d = scene(app="Dock", title="Dock")
    x, y = middle(w.window["rect"])
    monkeypatch.setattr(w.src, "has_at", lambda pid, px, py: py > y + 50)
    assert escalate.on_top(w.p, d.scope, x, y) is True and escalate.on_top(w.p, d.scope, x, y + 60) is False


def test_a_read_that_breaks_cannot_tell(scene, monkeypatch):
    w, d = scene()
    monkeypatch.setattr(w.src, "has_at", lambda *a: 1 / 0)
    assert escalate.on_top(w.p, d.scope, *middle(w.window["rect"])) is None


@pytest.mark.parametrize("origin", [(0, 0), (-1440, 0), (0, -900), (0, 900), (1440, 0)],
                         ids=["main", "left", "above", "below", "right"])
def test_on_every_display_place_is_the_same_kind_of_point(origin):
    """The window list and Accessibility both count from the main display's top left, so other displays are negative."""
    ox, oy = origin
    task = {"hwnd": 1, "pid": 10, "rect": [ox, oy, 1000, 800]}

    def info(pid, rect, layer):
        return dict(zip(("X", "Y", "Width", "Height"), rect)), pid, layer
    rows = [{"kCGWindowBounds": b, "kCGWindowOwnerPID": p, "kCGWindowLayer": n, "kCGWindowOwnerName": "Quarkle"}
            for b, p, n in (info(20, [ox + 100, oy + 100, 50, 50], 3), info(10, task["rect"], 0))]
    assert macos.floating_over(rows, set(), task, (ox + 120, oy + 120)) == [20]
    assert macos.floating_over(rows, set(), task, (ox + 90, oy + 120)) == []


# -- the app asked itself ------------------------------------------------------------------------------------------------------
class El:
    def __init__(self, role="AXButton", title="Next", rect=(10, 10, 80, 24), **attrs):
        self.a = {"AXRole": role, "AXTitle": title, "rect": list(rect), **attrs}


WANT = {"kind": "button", "name": "Next", "rect": [10, 10, 80, 24]}


@pytest.fixture
def app(monkeypatch):
    got = SimpleNamespace(el=El(), err=0, did=[])
    monkeypatch.setattr(ax, "_in_app_at", lambda pid, x, y: (got.err, got.el))
    monkeypatch.setattr(ax, "_attr", lambda el, name: el.a.get(name))
    monkeypatch.setattr(ax, "_read", lambda el: dict(el.a))
    monkeypatch.setattr(ax, "_do", lambda el, what: got.did.append(what) or "ran")
    monkeypatch.setattr(ax, "_set_on", lambda el, text: got.did.append(text) or True)
    return got


def test_only_the_control_that_was_meant_is_pressed(app):
    assert ax._act_in(5, 50, 20, "press", WANT, "") == "ran" and app.did == ["press"]


@pytest.mark.parametrize("el", [El(title="Delete"), El(role="AXCheckBox"), El(rect=(10, 200, 80, 24)), El(rect=(0, 0, 900, 700)),
                                El(role="AXWindow", title="Save changes?", rect=(0, 0, 400, 300))],
                         ids=["another name", "another kind", "another place", "something bigger", "its app's own dialog"])
def test_anything_else_at_that_point_is_left_alone(app, el):
    app.el = el
    assert ax._act_in(5, 50, 20, "press", WANT, "") == "gone" and app.did == []


@pytest.mark.parametrize("private", [dict(role="AXSecureTextField"), dict(role="AXTextField", AXSubrole="AXSecureTextField")])
@pytest.mark.parametrize("what", ["press", "focus", "set_value"])
def test_a_password_box_is_never_touched(app, private, what):
    app.el = El(title="Password", **private)
    assert ax._act_in(5, 50, 20, what, dict(WANT, kind="edit", name="Password"), "x") in ("unsupported", "gone")
    assert app.did == []


def test_oculiz_itself_is_never_asked(app):
    import os

    assert ax._act_in(os.getpid(), 50, 20, "press", WANT, "") == "gone" and app.did == []


@pytest.mark.parametrize("err, el, want", [(-25212, None, False), (-25204, None, None), (0, El(), True),
                                           (0, El(role="AXApplication"), False), (0, None, None)])
def test_what_an_app_says_it_has_there(app, err, el, want):
    app.err, app.el = err, el
    assert ax._has_at(5, 1, 1) is want


def test_no_answer_in_time_may_have_run(monkeypatch):
    monkeypatch.setattr(ax, "_run", lambda fn, timeout: None)
    assert ax.act_in(5, 1, 1, "press", WANT) == "unsure" and ax.has_at(5, 1, 1) is None


@pytest.mark.parametrize("said, raises, result", [("ran", None, "ok"), ("failed", None, "failed"), ("gone", NotAttempted, "not_attempted"),
                                                  ("unsupported", NotAttempted, "not_attempted"), ("unsure", Unsure, "unknown")])
async def test_the_answer_reaches_the_ladder(scene, monkeypatch, said, raises, result):
    w, _ = scene()
    monkeypatch.setattr(w.src, "act_in", lambda *a: said)
    c = dict(WANT, in_app=5, at=[12, 12])
    if raises:
        with pytest.raises(raises):
            w.p.perform(c, "press")
    else:
        assert w.p.perform(c, "press") is (said == "ran")
    host = SimpleNamespace(perform=w.p.perform)
    assert (await act._by_way(None, host, act.Action("click", {"x": 1, "y": 1}, control=c, way="press"))).status == result
