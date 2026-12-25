"""Bug 53: the desktop driver found a control again by its role, name and place only, so with a row removed between the
engine's look and the press, the next row's identical button was pressed. It now goes by what the row says (refind.py, as
the engine does), from the look the control was chosen on. Fakes only: no real window, no real input."""

from __future__ import annotations

import pytest

from backend.companion import platform
from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine.actor import GateActor
from tests.test_desktop_driver import Turn, fast  # noqa: F401  (fixture)
from tests.test_uix_own_browser import WIN, FakeBrowser

APP = dict(WIN, app="Lister", process="lister", bundle_id="com.example.lister", title="Files")


class Rows(FakeBrowser):
    """A list window: each row its words, then a button. `tree`: rows as a Mac gives them, else one flat list."""

    def __init__(self, tree=True, kind="button", button="Remove"):
        super().__init__()
        self.front, self.tree, self.kind, self.button = dict(APP), tree, kind, button
        self.rows, self.looks, self.pressed, self.top = [], 0, [], 100

    def windows(self, area=None, point=None):
        w = super().windows(area, point)
        return type(w)(front=dict(APP), stack=[dict(APP)], popups=[], displays=self.displays())

    def items(self):
        out = [{"kind": "button", "name": "Done", "rect": [700, 20, 60, 24], "path": ["window:0", "n:0"]}]
        for i, words in enumerate(self.rows):
            y, at = self.top + 40 * i, ["window:0", "n:1", f"n:{i}"]
            out += [{"kind": "text", "name": t, "rect": [20 + 200 * n, y, 180, 24], "path": [*at, f"n:{n}"], "row": i}
                    for n, t in enumerate(words)]
            out.append({"kind": self.kind, "name": self.button, "rect": [700, y, 60, 24], "path": [*at, "n:9"], "row": i})
        for c in out:
            c["enabled"], c["state"] = True, []
            if not self.tree:
                c.pop("path")
        return out

    def snapshot(self, window, area, timeout=0.9, keep_unnamed=False):
        self.looks += 1
        return self.items()

    def _at(self, x, y):
        return next((c for c in self.items() if c["rect"][0] <= x < c["rect"][0] + c["rect"][2]
                     and c["rect"][1] <= y < c["rect"][1] + c["rect"][3]), None)

    def element_at(self, x, y, full=False):
        c = self._at(x, y)
        return dict(c, pid=APP["pid"]) if c else None

    def _press(self, c):
        self.pressed.append((self.rows[c["row"]] or [""])[0] if c and "row" in c else (c or {}).get("name"))

    def input(self, kind, **a):
        if kind == "click" or a.get("what") == "click":
            self._press(self._at(a["x"], a["y"]))
        return super().input(kind, **a)

    def perform(self, element, action, value=None):
        x, y, w, h = element["rect"]
        self._press(self._at(x + w / 2, y + h / 2))
        return True


@pytest.fixture
def world():
    made = []

    def make(*rows, **kw):
        p = Rows(**kw)
        p.rows = [list(r) for r in rows]
        made.append(platform.install(p))
        return p

    yield make
    for prev in reversed(made):
        platform.install(prev)


def _driver(drive=True, turn=None):
    d = DesktopDriver(turn or Turn(), dict(APP), poll=False, watch=False)
    d.drive, d.hand_to_user = drive, False
    return d


def button(obs, row, name="Remove"):
    return [c for c in obs.controls if c.name == name][row]


WAYS = pytest.mark.parametrize("way", ["drive", "background", "right click"])
SHAPES = pytest.mark.parametrize("tree", [True, False], ids=["tree", "flat"])
A, B, C = ["a.txt"], ["b.txt"], ["c.txt"]


async def press(p, way, row, change):
    """Look, choose the button of `row`, let the list change, press."""
    d = _driver(drive=way != "background")
    ref = button(await d.observe(), row).ref
    change()
    r = await d.act(Command(CommandKind.CLICK, ref=ref, **({"button": "right"} if way == "right click" else {})))
    await d.close()
    return r


def to(p, *rows):
    return lambda: setattr(p, "rows", [list(r) for r in rows])


@WAYS
@SHAPES
@pytest.mark.parametrize("after", [[B], [B, C]], ids=["fewer rows", "as many rows"])
async def test_a_removed_rows_button_is_never_the_next_rows(world, way, tree, after):
    p = world(A, B, tree=tree)
    r = await press(p, way, 0, to(p, *after))
    assert p.pressed == [] and not r.ok and r.reason == errors.NO_SUCH_CONTROL


@WAYS
@SHAPES
async def test_a_row_that_moved_up_is_followed(world, way, tree):
    p = world(A, B, C, tree=tree)
    r = await press(p, way, 1, to(p, B, C))
    assert p.pressed[:1] == ["b.txt"] and set(p.pressed) == {"b.txt"}
    assert way == "background" or r.ok


@WAYS
@SHAPES
@pytest.mark.parametrize("before,after", [
    ([["Alice", "0:41"], ["Bob", "1:07"]], [["Alice", "0:42"], ["Bob", "1:08"]]),
    ([["Alice", "2 min ago"], ["Bob", "9 min ago"]], [["Alice", "3 min ago"], ["Bob", "10 min ago"]]),
    ([["Alice", "5 minutes ago"], ["Bob", "2 hours ago"]], [["Alice", "6 minutes ago"], ["Bob", "2 hours ago"]]),
    ([["Alice", "3"], ["Bob", "7"]], [["Alice", "4"], ["Bob", "9"]]),
    ([["Alice", "just now"], ["Bob", "7"]], [["Alice", "1 min ago"], ["Bob", "7"]])],
    ids=["a clock in every row", "ages", "long ages", "unread counts", "just now"])
async def test_words_that_change_by_themselves_do_not_stop_the_press(world, way, tree, before, after):
    p = world(*before, tree=tree)
    await press(p, way, 0, to(p, *after))
    assert set(p.pressed) == {"Alice"}


@WAYS
@pytest.mark.parametrize("after", [["report 2.pdf", "3 KB"], ["Order 13", "3 KB"], ["Bob", "2 min ago"]])
async def test_another_row_in_its_place_is_not_taken_for_a_changed_one(world, way, after):
    first = {"report 2.pdf": "report 1.pdf", "Order 13": "Order 12", "Bob": "Alice"}[after[0]]
    p = world([first, after[1]], ["z.txt", "9 KB"])
    r = await press(p, way, 0, to(p, after, ["z.txt", "9 KB"]))
    assert p.pressed == [] and r.reason == errors.NO_SUCH_CONTROL


async def test_nothing_changed_costs_no_extra_look(world):
    p = world(A, B)
    d = _driver()
    obs = await d.observe()
    seen = p.looks
    assert (await d.act(Command(CommandKind.CLICK, ref=button(obs, 0).ref))).ok and p.pressed == ["a.txt"]
    assert (await d.act(Command(CommandKind.CLICK, ref=button(obs, 0, "Done").ref))).ok  # no twins: not even a check
    assert p.looks == seen
    await d.close()


@SHAPES
async def test_rows_with_nothing_to_tell_them_by_go_by_their_place_among_as_many(world, tree):
    p = world([], [], tree=tree)
    d = _driver()
    obs = await d.observe()
    assert (await d.act(Command(CommandKind.CLICK, ref=button(obs, 1).ref))).ok
    p.rows = [[]]
    assert (await d.act(Command(CommandKind.CLICK, ref=button(obs, 0).ref))).reason == errors.NO_SUCH_CONTROL
    await d.close()


@SHAPES
async def test_the_look_it_was_chosen_on_decides_not_a_newer_one(world, tree):
    """The engine may look again (to check the last step) between choosing a control and pressing it."""
    p = world(A, B, tree=tree)
    d = _driver()
    chosen = await d.observe()
    c = button(chosen, 0)
    p.rows = [B, C]
    await d.observe()
    r = await GateActor(Turn(), None, d)(Command(CommandKind.CLICK, ref=c.ref), c, chosen, True)
    assert p.pressed == [] and r.reason == errors.NO_SUCH_CONTROL
    await d.close()


@WAYS
async def test_a_list_that_changes_while_a_card_is_up(world, way, monkeypatch):
    """The driver's own gate may ask: the row is looked at again after a yes."""
    from backend.companion import commits

    monkeypatch.setattr(commits, "ONLY", False)
    p, turn = world(A, B, button="Delete"), Turn()
    d = _driver(drive=way != "background", turn=turn)
    ref = button(await d.observe(), 0, "Delete").ref
    emit = turn.emit

    def emitted(ev):
        if ev.get("type") == "confirm":
            p.rows = [list(B), list(C)]
        emit(ev)

    turn.emit = emitted
    monkeypatch.setattr("backend.companion.autopilot.desktop.driver.ROW_FRESH_S", 0.0, raising=False)
    await d.act(Command(CommandKind.CLICK, ref=ref, **({"button": "right"} if way == "right click" else {})))
    assert len(turn.of("confirm")) == 1 and p.pressed == []
    await d.close()


@SHAPES
async def test_typing_into_a_rows_box_goes_by_the_row_too(world, tree):
    p = world(["Name"], ["Phone"], kind="edit", button="Value", tree=tree)
    d = _driver()
    ref = button(await d.observe(), 0, "Value").ref
    p.rows = [["Phone"], ["City"]]
    r = await d.act(Command(CommandKind.TYPE, ref=ref, text="Asha"))
    assert r.reason == errors.NO_SUCH_CONTROL and p.pressed == []
    assert not [i for i in p.inputs if i["kind"] == "type"]
    await d.close()
