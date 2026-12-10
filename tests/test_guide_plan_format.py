"""F120 step b: a plan step may carry the control's name and what the click should change; plain strings still work."""

from __future__ import annotations

import pytest

from backend.companion import guide_advance, script, session
from companion_replay import Replay, isolate_data_dir, reset_state


def _plan(arg: str):
    name, args, kwargs = script.parse_call(arg)
    return script.build(name, args, kwargs, script.Canvas(1000, 800))


def test_an_old_plan_of_strings_has_no_meta():
    cmd = _plan('plan(["Open the Insert tab", "Click PivotTable"])')
    assert cmd.cmd == "plan" and cmd.args == {"steps": ["Open the Insert tab", "Click PivotTable"]}


def test_steps_can_be_objects_and_strings_mixed():
    cmd = _plan('plan([{"step": "Open the Insert tab", "name": "Insert", "expected_change": "page_changed", '
                '"say": "It is up in the ribbon."}, "Click PivotTable"])')
    assert cmd.args["steps"] == ["Open the Insert tab", "Click PivotTable"]
    assert cmd.args["meta"] == [{"name": "Insert", "expected_change": "page_changed", "say": "It is up in the ribbon."}, None]


def test_an_unknown_expected_change_is_dropped_not_guessed():
    cmd = _plan('plan([{"step": "Click Save", "name": "Save", "expected_change": "teleports"}])')
    assert cmd.args["steps"] == ["Click Save"] and cmd.args["meta"] == [{"name": "Save"}]
    assert guide_advance.expected_change("Window Opened") == "window_opened"
    assert guide_advance.expected_change("window-opened") == "window_opened"
    assert guide_advance.expected_change(None) == ""


def test_an_object_without_a_sentence_is_skipped_and_the_cap_holds():
    texts, metas = guide_advance.normalize([{"name": "x"}, "", {"text": "Click OK", "name": "OK"}] + [f"s{i}" for i in range(20)])
    assert texts[0] == "Click OK" and len(texts) == len(metas) == guide_advance.MAX_STEPS


def test_a_plan_of_nothing_usable_is_refused():
    assert _plan('plan([{"name": "x"}])') is None
    assert guide_advance.normalize(7) == ([], [])


@pytest.mark.parametrize("ec,stays", [("none", True), ("value_changed", True), ("window_opened", False),
                                      ("page_changed", False), ("", False)])
def test_only_none_and_value_changed_stay_in_the_window(ec, stays):
    assert guide_advance.stays_in_window({"expected_change": ec} if ec else {"name": "x"}) is stays
    assert guide_advance.stays_in_window(None) is False


def test_the_guide_keeps_the_meta_and_remembers_each_drawn_target():
    from backend.companion import session

    g = session.Guide(plan=["a", "b"], current=1)
    g.plan_meta = [{"name": "A"}]
    guide_advance.remember_target(g, 1, {"role": "button", "name": "A", "path": []}, "A", [10.4, 20, 30, 40])
    guide_advance.remember_target(g, 2, {"role": "button", "name": "B", "path": []}, "B", None)
    assert g.plan_meta[0]["name"] == "A" and g.plan_meta[0]["target"]["box"] == [10.4, 20.0, 30.0, 40.0]
    assert g.plan_meta[1]["target"]["fingerprint"]["name"] == "B" and g.plan_meta[1]["target"]["box"] is None
    guide_advance.remember_target(g, 9, {"x": 1}, "late", None)  # past the plan: ignored
    assert len(g.plan_meta) == 2


@pytest.fixture
def replay(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)
    reset_state()
    r = Replay(monkeypatch, tmp_path)
    yield r
    from backend.companion import guide_check, session

    if session.STATE.guide is not None:  # F221: reset_state() drops the walkthrough without stopping its watch thread
        guide_check.stop(session.STATE.guide)
    reset_state()


def _first(replay, snap, plan_line):
    def first(p):
        c = next(c for c in replay.controls(snap) if c["name"] == "Dark" and c["kind"] == "button")
        return "\n".join([plan_line, "step(1, 2)", 'say("Click Dark first.")', f'target(#{c["id"]}, "Dark")'])

    return replay.run(snap, "walk me through switching to dark mode with a purple accent", first)


def test_a_turn_with_an_object_plan_keeps_the_meta_and_remembers_the_first_target(replay):
    snap = replay.fixture("system-settings")
    _first(replay, snap, 'plan([{"step": "Click Dark", "name": "Dark", "expected_change": "value_changed"}, "Click Purple"])')
    g = session.STATE.guide
    assert g.plan == ["Click Dark", "Click Purple"]
    assert g.plan_meta[0]["expected_change"] == "value_changed" and g.plan_meta[0]["name"] == "Dark"
    t = g.plan_meta[0]["target"]
    assert t["fingerprint"]["name"] == "Dark" and len(t["box"]) == 4
    assert g.plan_meta[1] is None if len(g.plan_meta) > 1 else True


def test_a_turn_with_an_old_string_plan_still_runs_and_has_no_meta_but_the_target(replay):
    snap = replay.fixture("system-settings")
    _first(replay, snap, 'plan(["Click Dark", "Click Purple"])')
    g = session.STATE.guide
    assert g.plan == ["Click Dark", "Click Purple"]
    assert set(g.plan_meta[0]) == {"target"}  # nothing the model wrote, just where step 1 was drawn
