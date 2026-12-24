"""Bug 18: with a row removed, the next row's identical button had its place and its number (@N), and a later line of the
same reply pressed it. A control that has twins is known by what its own row says."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind, Control, Lane, Observation
from backend.companion.engine import clip, modes, refind
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost


@pytest.fixture(autouse=True)
def drive(monkeypatch):
    monkeypatch.setattr(clip, "_platform", lambda: None)
    modes.set_consent(Mode.DRIVE, True)
    yield
    modes.set_consent(Mode.DRIVE, False)


def flat(*rows, top=0.0, button="Remove"):
    """Rows as Windows gives them: one list, no tree; told apart only by where they are."""
    out = []
    for i, texts in enumerate(rows):
        y = top + 40.0 * i
        out += [FakeControl("text", t, box=(10.0 + 90 * n, y, 80.0, 20.0)) for n, t in enumerate(texts)]
        out.append(FakeControl("button", button, box=(500.0, y, 60.0, 20.0)))
    return out


def tree(*rows, top=0.0, button="Remove"):
    """Rows as a Mac or a page gives them: each in its own element of the tree."""
    out = []
    for i, texts in enumerate(rows):
        at = ("window:0", "n:2", f"n:{i}")
        y = top + 40.0 * i
        out += [FakeControl("text", t, path=(*at, f"n:{n}"), box=(10.0, y, 80.0, 20.0)) for n, t in enumerate(texts)]
        out.append(FakeControl("button", button, path=(*at, "n:9", "n:0"), box=(500.0, y, 60.0, 20.0)))
    return out


SHAPES = pytest.mark.parametrize("rows", [flat, tree])


async def run(before, after, *replies, first="Open"):
    """`first` is a button whose click turns `before` into `after`."""
    d = FakeDriver([Screen("before", before, title="Files", where="App", on={first: "after"}),
                    Screen("after", after, title="Files", where="App")], lane=Lane.DESKTOP)
    plan = ScriptedPlanner([*replies, 'done "Done."\n'])
    await Engine(goal="remove a.txt from the list", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                 mode=Mode.DRIVE).run()
    return d, plan


def clicked(d):
    return [c[1].ref for c in d.calls if c[0] == "act" and c[1].kind == CommandKind.CLICK]


def refs(controls):
    """The @N of each control on a first look."""
    d = FakeDriver([Screen("s", controls)], lane=Lane.DESKTOP)
    return [c for c, _ in d._visible()]


def remove_button(controls, row):
    return [c for c in refs(controls) if c.name == "Remove"][row].ref


@SHAPES
async def test_a_removed_rows_button_is_never_the_next_rows(rows):
    before = rows(["a.txt"], ["b.txt"])
    n = remove_button(before, 0)
    d, plan = await run(before, rows(["b.txt"]), f"click @{n}\nclick @{n}\n", first="Remove")
    assert clicked(d) == [n]  # once: b.txt's button was not pressed
    assert len(plan.requests) == 2 and f"@{n}" in plan.requests[1].history and "IS GONE" in plan.requests[1].history


@SHAPES
async def test_a_row_that_takes_the_place_of_the_removed_one_changes_nothing(rows):
    """A long list: another row comes in at the bottom, so there are as many as before."""
    before = rows(["a.txt"], ["b.txt"])
    n = remove_button(before, 0)
    d, plan = await run(before, rows(["b.txt"], ["c.txt"]), f"click @{n}\nclick @{n}\n", first="Remove")
    assert clicked(d) == [n] and len(plan.requests) == 2


@SHAPES
async def test_the_other_rows_button_is_still_found_after_a_row_went(rows):
    before = rows(["a.txt"], ["b.txt"], ["c.txt"])
    a, c = remove_button(before, 0), remove_button(before, 2)
    d, plan = await run(before, rows(["b.txt"], ["c.txt"]), f'click @{a}\nclick @{c}\ndone "Done."\n', first="Remove")
    last = [x.ref for x, _ in d._visible() if x.name == "Remove"][1]
    assert clicked(d) == [a, last] and len(plan.requests) == 1


@SHAPES
async def test_a_list_that_only_scrolled_keeps_its_buttons(rows):
    go = FakeControl("button", "Open", box=(500.0, 900.0, 60.0, 20.0), path=("window:0", "n:7"))
    side = [FakeControl("link", t, box=(-200.0, 40.0 * i, 80.0, 20.0), path=("window:0", "n:1", f"n:{i}"))
            for i, t in enumerate(("Inbox", "Sent", "Drafts"))]
    before = [*side, *rows(["a.txt"], ["b.txt"], ["c.txt"]), go]
    after = [*side, *rows(["b.txt"], ["c.txt"], ["d.txt"]), go]
    look = refs(before)
    g, b = next(c.ref for c in look if c.name == "Open"), remove_button(before, 1)
    d, plan = await run(before, after, f'click @{g}\nclick @{b}\ndone "Done."\n')
    want = [x.ref for x, _ in d._visible() if x.name == "Remove"][0]
    assert clicked(d) == [g, want] and len(plan.requests) == 1


# -- the matching itself -------------------------------------------------------------------------------------------
def look(controls, table):
    d = FakeDriver([Screen("s", controls)], lane=Lane.DESKTOP)
    d._refs = table  # one driver's numbering across looks
    return Observation(lane=Lane.DESKTOP, controls=tuple(c for c, _ in d._visible()), window_id="w")


def where_is(before, after, row, button="Remove"):
    """The row on the newer look that holds the planner's button, or None; `still` must agree with `again`."""
    table: dict = {}
    was, now = look(before, table), look(after, table)
    old = [c for c in was.controls if c.name == button][row]
    found = refind.again(old, was, now)
    same = now.control(old.ref)
    if same is not None:
        assert refind.still(old, was, now, same) is (found is same)
    return None if found is None else [c for c in now.controls if c.name == button].index(found)


@SHAPES
def test_what_every_row_says_does_not_tell_a_row(rows):
    assert where_is(rows(["a.txt", "Share"], ["b.txt", "Share"]), rows(["b.txt", "Share"]), 0) is None
    assert where_is(rows(["a.txt", "Share"], ["b.txt", "Share"]), rows(["b.txt", "Share"]), 1) == 0


@SHAPES
def test_a_row_that_shares_only_some_of_its_words_is_another_row(rows):
    before, after = rows(["a.txt", "3 KB"], ["b.txt", "9 KB"]), rows(["c.txt", "3 KB"], ["b.txt", "9 KB"])
    assert where_is(before, after, 0) is None


@SHAPES
def test_a_row_whose_number_changed_in_place_is_the_same_row(rows):
    before = rows(["Adults", "1"], ["Children", "0"], button="+")
    assert where_is(before, rows(["Adults", "2"], ["Children", "0"], button="+"), 0, "+") == 0
    # the rows around it changed too: not certain
    assert where_is(before, rows(["Adults", "2"], ["Infants", "0"], button="+"), 0, "+") is None


@SHAPES
def test_a_row_told_only_by_a_number_is_another_row_when_it_changes(rows):
    before = rows(["Invoice", "1001"], ["Invoice", "1002"])
    assert where_is(before, rows(["Invoice", "1003"], ["Invoice", "1002"]), 0) is None


@SHAPES
def test_rows_with_nothing_of_their_own_are_told_by_their_place_among_as_many(rows):
    assert where_is(rows([], []), rows([], []), 1) == 1
    assert where_is(rows([], []), rows([]), 0) is None
    assert where_is(rows(["a.txt"], ["a.txt"]), rows(["a.txt"]), 0) is None


@SHAPES
def test_a_row_put_in_above_the_only_one_does_not_take_its_button(rows):
    assert where_is(rows(["b.txt"]), rows(["a.txt"], ["b.txt"]), 0) in (1, None)


def test_a_single_button_that_moved_is_found_as_before():
    old = Control(ref=1, role="button", name="Go", box=(0, 0, 50, 20))
    new = Control(ref=9, role="button", name="Go", box=(0, 90, 50, 20))
    at = lambda c: Observation(lane=Lane.DESKTOP, controls=(c,), window_id="w")  # noqa: E731
    assert refind.again(old, at(old), at(new)) is new
