"""Bug 28 (25 Dec 2026): with the keyboard in a combo box elsewhere, and a click that didn't move it, the words were typed
there and focus_in_another_box was said only afterwards. Nothing is typed while the keyboard is known to be in another
box; a box that hands the keyboard to an editor of its own (a search panel, a date popup) is typed into there."""

from __future__ import annotations

from functools import partial

import pytest

from backend.companion.autopilot.desktop import driver as drv
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.base import Held
from tests.test_desktop_driver import World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.test_drive_like_claude import nothing_at_point
from tests.ui_driver_contract import named

WORDS = "The Inner Game of Tennis"
KINDS = pytest.mark.parametrize("kind", ["edit", "combobox"])


def box(kind="edit", name="Card holder", rect=(900, 700, 90, 20), **k):
    return dict(kind=kind, name=name, rect=list(rect), editable=True, value="old", **k)


class Desk:
    """Where the keyboard is: `at` before the click, `then` after it (a list: one for each read, the last one stays);
    `slips`: where it is by the last read before typing."""

    def __init__(self, w, d, monkeypatch, at, then, slips=None, listed=()):
        self.typed, self.reads, self.clicks, self.at, self.then = [], [], 0, at, None
        x, y, *_ = w.window["rect"]
        own = box(name="Name", rect=(x + 20, y + 40, 200, 24))
        after = [own if t == "own" else t for t in (then if isinstance(then, list) else [then])]
        self.at = own if at == "own" else at

        def where():
            if not self.clicks:
                return self.at
            return after.pop(0) if len(after) > 1 else after[0]

        def focused():
            self.reads.append("focused")
            f = where()
            return dict(f) if f else None

        def hold():
            self.reads.append("hold")
            f = self.typed[-1][0] if self.typed else slips or where()
            return Held(dict(f), f["name"]) if f else None

        def keys(text):
            f = slips or (after[0] if self.clicks else self.at)
            self.typed.append((f, text))

        def sure_click(done, *a, **k):
            async def click():
                self.clicks += 1
                return done(True)
            return click

        monkeypatch.setattr(w, "typed", keys)
        monkeypatch.setattr(w.p, "focused", focused)
        monkeypatch.setattr(w.p, "hold_focused", hold)
        monkeypatch.setattr(w.p, "hold_at", lambda x, y: Held(dict(own), "own"))
        monkeypatch.setattr(w.p, "act_on", lambda h, focus_only=False, menu=False: "focus")
        monkeypatch.setattr(w.p, "value_on", lambda h: next((t for f, t in reversed(self.typed) if f["name"] == h.ref), "old"))
        monkeypatch.setattr(w.p, "set_on", lambda h, t: pytest.fail("set by Accessibility"))
        monkeypatch.setattr(d, "_sure_click", sure_click)
        monkeypatch.setattr(d, "_cursor_reaches", partial(d._cursor_reaches, wait_s=0.1))

    def boxes(self):
        return [f["name"] if f else None for f, _ in self.typed]


@pytest.fixture
def typing(installed, monkeypatch):  # noqa: F811
    async def go(at, then, listed=(), **k):
        w = installed(World(load("finder"), "mac", 1.0))
        d = make(w)
        d.drive = True
        nothing_at_point(monkeypatch, d)
        ref = named(await d.observe(), "Name").ref
        d._raw.update({9000 + i: b for i, b in enumerate(listed)})
        desk = Desk(w, d, monkeypatch, at, then, **k)
        r = await d.act(Command(CommandKind.TYPE, ref=ref, text=WORDS))
        desk.selected = [s for s in w.shell.sent if s.get("key") == "cmd+a"]
        await d.close()
        return r, desk
    return go


def nothing_went_in(r, desk):
    assert not r.ok and r.reason == drv.FOCUS_ELSEWHERE
    assert desk.typed == [] and desk.selected == []


@KINDS
@pytest.mark.parametrize("listed", [True, False], ids=["on the look", "not on the look"])
async def test_the_keyboard_stays_in_another_box_nothing_is_typed(typing, kind, listed):
    other = box(kind)
    r, desk = await typing(other, other, listed=[other] if listed else [])
    nothing_went_in(r, desk)
    assert desk.clicks == 2  # one more try, then it is said


@KINDS
async def test_that_box_renamed_or_scrolled_is_still_that_box(typing, kind):
    r, desk = await typing(box(kind), box(kind, name="Card holder, required"))
    nothing_went_in(r, desk)
    r, desk = await typing(box(kind), box(kind, rect=(900, 640, 90, 20)))
    nothing_went_in(r, desk)


@KINDS
@pytest.mark.parametrize("at", [None, "a button", "a box"])
async def test_a_click_that_lands_the_keyboard_in_another_listed_box(typing, kind, at):
    first = {None: None, "a button": {"kind": "button", "name": "Go", "rect": [5, 5, 9, 9]},
             "a box": box(name="Email", rect=(900, 500, 90, 20))}[at]
    r, desk = await typing(first, box(kind), listed=[box(kind)])
    nothing_went_in(r, desk)


@KINDS
async def test_the_keyboard_that_slips_away_just_before_typing(typing, kind):
    r, desk = await typing(None, "own", slips=box(kind), listed=[box(kind)])
    nothing_went_in(r, desk)
    r, desk = await typing("own", "own", slips=box(kind), listed=[box(kind)])
    nothing_went_in(r, desk)


async def test_a_private_field_just_before_typing_gets_nothing(typing):
    r, desk = await typing(None, "own", slips=box(password=True))
    assert not r.ok and r.reason == drv.errors.SECURE_FIELD and desk.typed == [] and desk.selected == []


@KINDS
async def test_the_keyboard_that_comes_a_little_late_is_waited_for(typing, kind):
    r, desk = await typing(box(kind), [box(kind), box(kind), "own"], listed=[box(kind)])
    assert r.ok and desk.boxes() == ["Name"] and desk.clicks == 1


# -- what must keep working ------------------------------------------------------------------------------------------
PANEL = [box(k, name="Search everything", rect=(400, 300, 500, 40)) for k in ("edit", "combobox")]


@pytest.mark.parametrize("panel", PANEL, ids=["edit", "combobox"])
async def test_a_box_that_opens_an_editor_of_its_own_is_typed_into_there(typing, panel):
    r, desk = await typing(box(name="Email", rect=(900, 500, 90, 20)), panel, listed=[box(name="Email", rect=(900, 500, 90, 20))])
    assert r.ok and r.changed is True and desk.boxes() == ["Search everything"] and desk.clicks == 1


async def test_a_box_the_keyboard_only_passes_through_isnt_its_editor(typing):
    r, desk = await typing(box(name="Email", rect=(900, 500, 90, 20)), [PANEL[0], "own"])
    assert r.ok and desk.boxes() == ["Name"]


def near(dx=0, dy=0, w=200, h=24, **k):
    return lambda own: dict(own, rect=[own["rect"][0] + dx, own["rect"][1] + dy, w, h], **k)


@pytest.mark.parametrize("inner", [near(5, 2, 120, 20, name="", kind="edit"), near(kind="combobox"), near(name="Name, 3 results"),
                                   near(0, 0, 900, 500, name="Editor"), near(0, 60)],
                         ids=["a combo box's own text part", "a combo box itself", "renamed on focus", "a rich text editor", "it moved"])
@pytest.mark.parametrize("at", [None, "elsewhere"])
async def test_its_own_box_in_another_shape_is_its_box(typing, installed, inner, at):  # noqa: F811
    x, y, *_ = World(load("finder"), "mac", 1.0).window["rect"]
    then = inner(box(name="Name", rect=(x + 20, y + 40, 200, 24)))
    r, desk = await typing(box("combobox") if at else None, then, listed=[box("combobox")])
    assert r.ok and len(desk.typed) == 1 and desk.clicks == 1


@pytest.mark.parametrize("then", [None, {"kind": "control", "name": "", "rect": [0, 0, 900, 900]}, {"kind": "control", "name": "Canvas"}],
                         ids=["can't be read", "a pane", "no place"])
async def test_when_it_cant_be_told_typing_goes_on(typing, then):
    r, desk = await typing(box("combobox"), then)
    assert r.ok and len(desk.typed) == 1


async def test_at_the_cursor_with_no_named_box(installed, monkeypatch):  # noqa: F811
    w = installed(World(load("finder"), "mac", 1.0))
    d = make(w)
    d.drive = True
    await d.observe()
    desk = Desk(w, d, monkeypatch, box("combobox"), "own", listed=())
    r = await d.act(Command(CommandKind.TYPE, text=WORDS))
    assert r.ok and desk.boxes() == ["Card holder"]
    await d.close()


@pytest.mark.parametrize("at,before_typing", [("own", ["focused", "hold"]), (None, ["focused", "focused", "hold"])],
                         ids=["already in it", "after a click"])
async def test_ordinary_typing_makes_no_more_reads(typing, at, before_typing):
    r, desk = await typing(at, "own")
    assert r.ok and desk.reads == before_typing + ["hold"]
