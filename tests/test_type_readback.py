"""Bug 6 (live, 24 Dec, eng-0d11c8df5c): the words went into the address bar, but they were looked for at the place the
bar had before it was clicked; "text_not_in_the_box", and the value was then set at that old place. Typing is read back
from the box that has the cursor. Fakes only."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from backend.companion import ax, escalate, readback
from backend.companion.autopilot.desktop import driver as drv
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.base import Held
from tests.test_desktop_driver import World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.test_drive_like_claude import nothing_at_point
from tests.ui_driver_contract import named

WORDS = "The Inner Game of Tennis"


ELSE = Held({"kind": "edit", "name": "Name", "rect": [900, 700, 90, 20], "editable": True, "value": "x"}, "other")


class Box:
    """The task's box once it has the cursor: `now` is what hold_focused says after the keys were sent."""

    def __init__(self, w, monkeypatch, name="Name", moved=0, lands=True, readable=True, after=None, finish="",
                 settable=True):
        self.value, self.sets, self.stale, self.sent, self.clicked = "", [], [], False, False
        x, y, ww, h = w.window["rect"]
        self.info = {"kind": "edit", "name": name, "rect": [x + 20, y + 40 + moved, 600, 40], "editable": True}

        def keys(text):
            self.sent = True
            self.value += text + finish if lands else ""

        def hold():
            if self.sent and after is not None:
                return after
            return Held(dict(self.info, value=self.value if readable else None), "box")

        def set_on(held, text):
            self.sets.append((held.ref, text))
            self.value = text if settable else self.value
            return settable

        monkeypatch.setattr(w, "typed", keys)
        monkeypatch.setattr(w.p, "focused", lambda: dict(self.info) if self.clicked else dict(ELSE.info))
        monkeypatch.setattr(w.p, "hold_focused", hold)
        monkeypatch.setattr(w.p, "value_on", lambda held: self.value if held.ref == "box" and readable else None)
        monkeypatch.setattr(w.p, "set_on", set_on)
        # whatever is at the old place now: a suggestion
        monkeypatch.setattr(w.p, "value_of", lambda el: self.stale.append("read") or "a suggestion")
        monkeypatch.setattr(w.p, "perform", lambda *a: self.stale.append("set") or True)


@pytest.fixture
def typing(installed, monkeypatch):  # noqa: F811
    async def go(**k):
        w = installed(World(load("finder"), "mac", 1.0))
        d = make(w)
        d.drive = True
        nothing_at_point(monkeypatch, d)
        b = Box(w, monkeypatch, **k)

        def sure_click(done, *a, **kw):
            async def click():
                b.clicked = True
                return done(True)
            return click

        monkeypatch.setattr(d, "_sure_click", sure_click)
        r = await d.act(Command(CommandKind.TYPE, ref=named(await d.observe(), "Name").ref, text=WORDS))
        b.steps = d.turn.steps("readback")
        await d.close()
        assert b.stale == []  # the old place is neither read nor written, whatever happens
        return r, b
    return go


@pytest.mark.parametrize("k", [{}, {"moved": 25}, {"name": "Address and search bar"}, {"finish": " by W. Gallwey"}],
                         ids=["there", "moved", "renamed", "finished-by-the-app"])
async def test_the_words_are_read_in_the_box_that_has_the_cursor(typing, k):
    r, b = await typing(**k)
    assert r.ok and r.changed is True and b.sets == [] and [s["result"] for s in b.steps] == ["here:yes"]


async def test_a_box_that_does_not_say_what_it_holds_is_unsure_not_a_failure(typing):
    r, b = await typing(readable=False)
    assert r.ok and r.changed is None and b.sets == []


async def test_words_that_did_not_land_are_set_on_the_box_itself(typing):
    r, b = await typing(lands=False, moved=25)
    assert r.ok and r.changed is True and b.sets == [("box", WORDS)]
    r, b = await typing(lands=False, settable=False)
    assert not r.ok and r.reason == drv.TEXT_NOT_THERE and len(b.sets) == 1


OTHER = Held({"kind": "edit", "name": "Card holder", "rect": [900, 700, 90, 20], "editable": True, "value": "x"}, "other")
LIST = Held({"kind": "listitem", "name": "tennis racket", "rect": [900, 700, 90, 20], "value": None}, "row")


async def test_a_second_box_of_the_same_name_is_never_the_one_that_is_set(typing):
    r, b = await typing(after=ELSE, lands=False)
    assert b.sets == [("box", WORDS)]


async def test_a_box_of_the_same_name_that_already_had_the_cursor_is_not_ours(installed, monkeypatch):  # noqa: F811
    w = installed(World(load("finder"), "mac", 1.0))
    d = make(w)
    monkeypatch.setattr(w.p, "focused", lambda: dict(ELSE.info))

    async def click():
        return drv.ActResult(ok=True, changed=None)
    box = {"kind": "edit", "name": "Name", "rect": [10, 10, 90, 20]}
    assert await d._cursor_reaches(w.p, box["rect"], 5, 5, click, 0.05, box=box, before=ELSE.info) is None
    assert (await d._cursor_reaches(w.p, box["rect"], 5, 5, click, 0.05, box=box, before={}))["name"] == "Name"
    await d.close()


async def test_words_in_another_box_never_count(installed, monkeypatch):  # noqa: F811
    """A list box elsewhere had the cursor all along: what it holds says nothing about ours."""
    w = installed(World(load("finder"), "mac", 1.0))
    d = make(w)
    d.drive = True
    nothing_at_point(monkeypatch, d)
    b = Box(w, monkeypatch)
    b.info = dict(OTHER.info, kind="combobox")
    b.clicked = True
    ref = named(await d.observe(), "Name").ref
    r = await d.act(Command(CommandKind.TYPE, ref=ref, text=WORDS))
    assert not r.ok and r.reason == drv.FOCUS_ELSEWHERE and b.sets == [] and b.stale == []
    await d.close()


@pytest.mark.parametrize("after", [OTHER, LIST], ids=["another-box", "a-suggestion"])
async def test_when_the_cursor_has_left_the_box_itself_is_asked_and_nothing_is_set(typing, after):
    r, b = await typing(after=after)
    assert r.ok and r.changed is True and b.sets == []  # a box that moves on by itself: the words are in it
    r, b = await typing(after=after, lands=False)
    assert not r.ok and r.reason == drv.FOCUS_ELSEWHERE and b.sets == []


async def test_typing_where_the_cursor_is_reads_that_box_too(installed, monkeypatch):  # noqa: F811
    w = installed(World(load("finder"), "mac", 1.0))
    d = make(w)
    d.drive = True
    b = Box(w, monkeypatch, moved=25)
    b.clicked = True
    await d.observe()
    r = await d.act(Command(CommandKind.TYPE, text=WORDS))
    assert r.ok and r.changed is True and b.stale == []
    await d.close()


def test_a_private_field_is_never_the_box():
    p = SimpleNamespace(hold_focused=lambda: Held({"kind": "edit", "name": "Name", "rect": [0, 0, 9, 9], "password": True}))
    assert readback.cursor(p, {"kind": "edit", "name": "Name", "rect": [0, 0, 9, 9]}) == (readback.NO_BOX, None)
    assert readback.cursor(object(), None) == (readback.UNKNOWN, None)


# -- the ladder (Background, Do it for me) -------------------------------------------------------------------------
def look(value):
    return escalate.Look(controls=[{"kind": "edit", "name": "Search", "rect": [0, 0, 90, 20], "enabled": True,
                                    "path": ["App", "edit:0"], "value": value}], windows=(1,), front=1)


@pytest.mark.parametrize("before,now,done", [
    ("", "tennis", True), ("", "Tennis rackets near me", True), ("", "ten", False), ("", "table tennis", False),
    ("tennis rackets", "tennis rackets", False)])
def test_the_ladder_takes_words_the_box_finished_but_not_what_it_held_before(before, now, done):
    fp = {"role": "edit", "name": "Search", "path": ["App", "edit:0"]}
    c = escalate.judge(look(before), look(before), fp, "set_value", "tennis", now)
    assert (c.result == escalate.DONE) is done


def test_the_ladder_reads_the_box_with_the_cursor(monkeypatch):
    from backend.companion import platform, session

    held = Held({"kind": "edit", "name": "Search", "rect": [0, 60, 90, 20], "value": "tennis"})
    p = SimpleNamespace(hold_focused=lambda: held, value_of=lambda el: "a suggestion")
    monkeypatch.setattr(platform, "get", lambda: p)
    host = session.CompanionHost.__new__(session.CompanionHost)
    box = {"kind": "edit", "name": "Search", "rect": [0, 0, 90, 20]}
    assert host.typed_value(box, 45, 10) == "tennis"
    assert host.typed_value(dict(box, name="Other"), 45, 10) == "a suggestion"  # set without the cursor: at its place


# -- the Mac's own reads, on made-up elements ------------------------------------------------------------------------
def test_the_macs_box_is_read_and_set_by_reference_never_a_private_one(monkeypatch):
    field = {"AXRole": "AXTextField", "AXValue": "words", "AXTitle": "Search", "rect": [1, 2, 3, 4]}
    wrote = []
    pid = [4242]
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXUIElementCreateSystemWide=lambda: "sys", AXUIElementGetPid=lambda el, _: (0, pid[0]),
        AXUIElementSetAttributeValue=lambda el, a, v: wrote.append((a, v)) or 0))
    monkeypatch.setattr(ax, "_attr", lambda el, a: "el")
    monkeypatch.setattr(ax, "_read", lambda el: dict(field))
    info, el = ax.hold_focused()
    assert el == "el" and info["value"] == "words" and info["kind"] == "edit" and ax.value_on(el) == "words"
    assert ax.set_on(el, "new") and wrote == [("AXValue", "new")]
    field["AXSubrole"] = "AXSecureTextField"
    assert ax.value_on(el) is None and not ax.set_on(el, "no") and len(wrote) == 1
    assert ax.hold_focused()[0]["value"] is None and ax.hold_focused()[0]["password"]
    import os

    pid[0] = os.getpid()
    assert ax.hold_focused() is None


def test_an_app_that_only_answers_when_asked_itself_is_asked(monkeypatch):
    """Measured on a real Mac, 24 Dec: the system-wide focus failed with -25204, the front app's own answered."""
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXUIElementCreateSystemWide=lambda: "sys", AXUIElementGetPid=lambda el, _: (0, 4242)))
    monkeypatch.setattr(ax, "_front_pid", lambda: 4242)
    monkeypatch.setattr(ax, "_app", lambda pid: pid)
    monkeypatch.setattr(ax, "_attr", lambda el, a: "el" if el == 4242 else None)
    monkeypatch.setattr(ax, "_read", lambda el: {"AXRole": "AXTextField", "AXValue": "words", "rect": [1, 2, 3, 4]})
    assert ax.hold_focused()[0]["value"] == "words"
    monkeypatch.setattr(ax, "_front_pid", lambda: 0)
    assert ax.hold_focused() is None
