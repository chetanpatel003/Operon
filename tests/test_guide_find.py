"""Phase 6 (b): a Guide step found without a model call. The same step comes
back by fingerprint after the user clicked off it, even when the control
moved; the next plan step is shown when its text names exactly one control
on screen; anything ambiguous still asks the model. The trace says which:
find_path fingerprint, name or model. Offline replays."""

from __future__ import annotations

import copy

import pytest

from backend.companion import guide_find, session
from companion_replay import Replay, acted_on, isolate_data_dir, reset_state

GOAL = "walk me through switching to dark mode with a purple accent"
OFF = {"on_target": False, "x": 5, "y": 5}
NEVER = 'say("the model was asked")'


@pytest.fixture
def replay(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)
    reset_state()
    r = Replay(monkeypatch, tmp_path)
    yield r
    reset_state()


def _ctl(replay, snap, name, kind="button"):
    return next(c for c in replay.controls(snap) if c["name"] == name and c["kind"] == kind)


def _start(replay, snap, plan=("Click Dark", "Click Purple")):
    def first(p):
        c = _ctl(replay, snap, "Dark")
        return "\n".join([f"plan({list(plan)!r})".replace("'", '"'), f"step(1, {len(plan)})",
                          'say("Click Dark first.")', f'target(#{c["id"]}, "Dark")'])

    r = replay.run(snap, GOAL, first)
    assert r.trace["find_path"] == "model" and len(r.calls) == 1
    return r


def _moved(snap: dict, name: str, dx: float) -> dict:
    out = copy.deepcopy(snap)
    for answers in out["elements"].values():
        for c in answers[-1]:
            if c.get("name") == name and c.get("kind") == "button":
                c["rect"] = [c["rect"][0] + dx, *c["rect"][1:]]
    return out


# -- the same step again, by fingerprint ----------------------------------------------------
def test_a_moved_control_is_found_again_without_a_model_call(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    before = session.STATE.guide.target
    moved = _moved(snap, "Dark", 40)

    r = replay.run(moved, None, NEVER, continue_guide=True, clicked=OFF)

    assert r.calls == []                                    # no model call
    assert r.trace["find_path"] == "fingerprint" and r.trace["tool"] == "local"
    t = r.first("target")
    assert round(t["screen"][0]) == round(before["screen"][0]) + 40  # where it is now (logical points)
    assert r.first("step")["n"] == 1
    assert [e["text"] for e in r.of("line")] == ["That wasn't it. Click Dark."]
    find = next(s for s in r.trace["steps"] if s["cmd"] == "find")
    assert find["result"] == "found" and find["args"]["score"] >= find["args"]["threshold"]


def test_a_step_that_is_gone_asks_the_model(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    gone = copy.deepcopy(snap)
    for answers in gone["elements"].values():
        answers[-1][:] = [c for c in answers[-1] if c.get("name") != "Dark"]
    r = replay.run(gone, None, 'say("Let me look again.")', continue_guide=True, clicked=OFF)
    assert len(r.calls) == 1 and r.trace["find_path"] == "model"


# -- the next plan step, by name -------------------------------------------------------------
def test_the_next_plan_step_is_shown_by_name_without_a_model_call(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(acted_on(snap, "Dark"), None, NEVER, continue_guide=True, clicked={"on_target": True})
    assert r.calls == [] and r.trace["find_path"] == "name"
    assert r.first("target")["control"] == _ctl(replay, snap, "Purple")["id"]
    assert r.first("step") == {"type": "step", "n": 2, "total": 2}
    assert [e["text"] for e in r.of("line")] == ["Click Purple."]  # the plan's own words
    assert session.STATE.guide.current == 2


def test_after_the_last_plan_step_the_model_says_whether_it_is_done(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    dark = acted_on(snap, "Dark")
    replay.run(dark, None, NEVER, continue_guide=True, clicked={"on_target": True})
    r = replay.run(acted_on(dark, "Purple"), None, 'say("All done.")\ndone()', continue_guide=True,
                   clicked={"on_target": True})
    assert len(r.calls) == 1 and r.trace["find_path"] == "model" and r.first("guide_done")


@pytest.mark.parametrize("step", [
    "Click Help",                 # a menu and a button share the name
    "Pick Purple or Pink",        # two names
    "Choose a colour",            # no name
    "Type a name in the field",   # a text field: the model says what to type
])
def test_an_ambiguous_or_unnamed_plan_step_asks_the_model(replay, step):
    snap = replay.fixture("system-settings")
    _start(replay, snap, plan=("Click Dark", step))
    r = replay.run(acted_on(snap, "Dark"), None, 'say("Next.")', continue_guide=True, clicked={"on_target": True})
    assert len(r.calls) == 1 and r.trace["find_path"] == "model"


def test_the_plan_step_match_can_be_switched_off(replay, monkeypatch):
    monkeypatch.setattr(guide_find, "PLAN_STEP_MATCH", False)
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(acted_on(snap, "Dark"), None, 'say("Next.")', continue_guide=True, clicked={"on_target": True})
    assert len(r.calls) == 1 and r.trace["find_path"] == "model"


# -- the name match itself ---------------------------------------------------------------------
C = lambda i, kind, name, **kw: {"id": i, "kind": kind, "name": name, "rect": [0, 0, 9, 9], **kw}  # noqa: E731


@pytest.mark.parametrize("text,controls,want", [
    ("Click Dark", [C(1, "button", "Dark"), C(2, "button", "Light")], 1),
    ("Open the Chart Style menu", [C(1, "button", "Chart"), C(2, "button", "Chart Style")], 2),  # the longer name
    ("Click Dark", [C(1, "button", "Dark"), C(2, "menuitem", "Dark")], None),                  # two controls
    ("Click Dark", [C(1, "button", "Dark", enabled=False)], None),
    ("Click Dark", [C(1, "button", "Dark", state=["selected"])], None),   # already done: the model decides
    ("Click File", [C(1, "menuitem", "File", state=["hidden"])], None),   # full-screen menu bar
    ("Type in Email", [C(1, "edit", "Email")], None),
    ("Click Darker", [C(1, "button", "Dark")], None),                     # whole words only
])
def test_plan_step_control(text, controls, want):
    c = guide_find.plan_step_control(text, controls)
    assert (c["id"] if c else None) == want
