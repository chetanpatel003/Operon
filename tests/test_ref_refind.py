"""Bug 2 (live, 24 Dec, eng-0d11c8df5c): a click changed the page around a box (a dropdown opened), so the box had
another number on the next look and the type after it was thrown away as ref_moved. The planner's control is found
again by what it is. When it can't be told for sure, the planner looks again, as before."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind, Control, Lane, Observation
from backend.companion.engine import clip, modes, refind
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost

FOCUSED = frozenset({"focused"})
BOX = (100.0, 100.0, 400.0, 30.0)


@pytest.fixture(autouse=True)
def drive(monkeypatch):
    monkeypatch.setattr(clip, "_platform", lambda: None)  # never this computer's own focus
    modes.set_consent(Mode.DRIVE, True)
    yield
    modes.set_consent(Mode.DRIVE, False)


def box(name="Search", at=BOX, **kw):
    return FakeControl("textbox", name, box=at, **kw)


def button(name, at=(600.0, 100.0, 60.0, 30.0), **kw):
    return FakeControl("button", name, box=at, **kw)


async def run(before, after, *replies, clicked="Search"):
    d = FakeDriver([Screen("before", before, title="Page", where="App", on={clicked: "after"}),
                    Screen("after", after, title="Page", where="App")], lane=Lane.DESKTOP)
    plan = ScriptedPlanner(list(replies))
    res = await Engine(goal='type "tennis" in the search box and click Go', driver=d, planner=plan, host=RecHost(),
                       actor=DirectActor(d), mode=Mode.DRIVE).run()
    assert res.outcome == "done", res
    return d, len(plan.requests)


def typed(d):
    return {c.name: c.value for c in d.screens["after"].controls if c.value}


def looks_again(planned):  # the first reply is thrown away at the line that can't be placed
    return planned == 2


SUGGESTION = box("Suggestion", (100.0, 130.0, 400.0, 30.0))


async def test_a_click_that_puts_new_controls_before_the_box_still_types_into_it():
    d, planned = await run([box(), button("Go")], [SUGGESTION, box(), button("Go")],
                           'click @1\ntype @1 "tennis"\ndone "Typed it."\n')
    assert typed(d) == {"Search": "tennis"} and planned == 1


async def test_the_lines_after_it_still_mean_the_controls_the_planner_saw():
    d, planned = await run([box(), button("Go")], [SUGGESTION, button("Clear"), box(), button("Go")],
                           'click @1\ntype @1 "tennis"\nclick @2\ndone "Done."\n')
    clicks = [c[1].ref for c in d.calls if c[0] == "act" and c[1].kind == CommandKind.CLICK]
    go = next(c.ref for c, _ in d._visible() if c.name == "Go")
    assert planned == 1 and clicks[-1] == go and typed(d) == {"Search": "tennis"}


async def test_a_box_whose_name_changes_when_it_gets_the_cursor_is_the_same_box():
    d, planned = await run([box("Ask or search")], [SUGGESTION, box("Type a web address", state=FOCUSED)],
                           'click @1\nkey "cmd+a"\ntype @1 "tennis"\ndone "Typed it."\n', clicked="Ask or search")
    assert typed(d) == {"Type a web address": "tennis"} and planned == 1


async def test_the_cursor_is_asked_of_the_computer_when_the_look_does_not_mark_it(monkeypatch):
    here = {"kind": "edit", "name": "x", "rect": list(BOX), "password": False}
    monkeypatch.setattr(clip, "_platform", lambda: SimpleNamespace(focused=lambda: dict(here)))
    d, planned = await run([box("Ask or search")], [SUGGESTION, box("Type a web address")],
                           'click @1\ntype @1 "tennis"\ndone "Typed it."\n', clicked="Ask or search")
    assert typed(d) == {"Type a web address": "tennis"} and planned == 1
    here["password"] = True
    d, planned = await run([box("Ask or search")], [SUGGESTION, box("Type a web address")],
                           'click @1\ntype @1 "tennis"\n', clicked="Ask or search")
    assert typed(d) == {} and looks_again(planned)


@pytest.mark.parametrize("after", [
    [SUGGESTION, button("Go")],                                          # really gone
    [SUGGESTION, box(at=(0.0, 300.0, 90.0, 20.0)), box(at=(0.0, 400.0, 90.0, 20.0))],  # two that match equally
    [SUGGESTION, box(secure=True)],                                      # it is a private field now
    [SUGGESTION, box("Password", secure=True, state=FOCUSED)],           # a private field where the box was
    [SUGGESTION, box("Message", (100.0, 400.0, 400.0, 30.0), state=FOCUSED)],  # the cursor is in another box
], ids=["gone", "two", "secure", "secure-in-place", "other-box"])
async def test_nothing_is_typed_when_the_box_cannot_be_told_for_sure(after):
    after = [FakeControl(**vars(c)) for c in after]
    d, planned = await run([box(), button("Go")], after, 'click @1\ntype @1 "tennis"\n')
    assert typed(d) == {} and looks_again(planned)


async def test_a_found_again_control_still_goes_through_the_safety_checks():
    d, _ = await run([box(), button("Go")], [button("New"), box(), button("Go", state=frozenset({"disabled"}))],
                     'click @1\nclick @2\n')
    assert sum(1 for c in d.calls if c[0] == "act") == 1  # greyed out: refused, never pressed


# -- the matching itself -------------------------------------------------------------------------------------------
def obs(*controls, window="w"):
    return Observation(lane=Lane.DESKTOP, controls=tuple(controls), window_id=window)


def c(ref, role, name, at=None, **kw):
    return Control(ref=ref, role=role, name=name, box=at, **kw)


def test_a_button_is_never_matched_by_a_name_that_is_only_close():
    """Follow becomes Following, Mute becomes Unmute, in the same place: pressing it would undo the step."""
    for was, now in (("Follow", "Following"), ("Mute", "Unmute"), ("Row 1", "Row 2")):
        old = c(1, "button", was, BOX)
        assert refind.again(old, obs(old), obs(c(9, "button", now, BOX))) is None


def test_one_of_several_with_the_same_name_is_never_guessed():
    a, b = c(1, "button", "Delete", (0, 0, 50, 20)), c(2, "button", "Delete", (0, 30, 50, 20))
    assert refind.again(a, obs(a, b), obs(c(9, "button", "Delete", (0, 0, 50, 20)))) is None


def test_two_boxes_with_one_name_are_told_apart_by_the_cursor():
    a, b = c(1, "textbox", "Search", (0, 0, 90, 20)), c(2, "textbox", "Search", (0, 90, 90, 20))
    now = obs(c(8, "textbox", "Search", (0, 50, 90, 20)), c(9, "textbox", "Search", (0, 140, 90, 20)))
    assert refind.again(a, obs(a, b), now) is None
    assert refind.again(a, obs(a, b), now, cursor=now.controls[0], clicked=True).ref == 8
    assert refind.again(a, obs(a, b), now, cursor=now.controls[0], clicked=False) is None


def test_another_window_never_holds_the_planners_control():
    a = c(1, "textbox", "Search", BOX)
    assert refind.again(a, obs(a), obs(c(9, "textbox", "Search", BOX), window="other")) is None
