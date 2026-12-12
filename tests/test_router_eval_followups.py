"""Follow-ups PR 3: multi-turn scripts (tests/router_eval/scripts.yaml) through the real session's router, offline:
rules alone, intent with perfect labels, intent with a noisy labeller (a wrong lane every third turn and a wrong task
field every third turn, offset). Follow-up accuracy (did the turn land in its task) is reported apart from lanes."""

from __future__ import annotations

import pytest

from router_eval import run

pytestmark = pytest.mark.intent_mode  # the runner sets router_mode per mode itself


@pytest.fixture(scope="module")
def results():
    import home_guard

    home_guard.install()
    try:
        return {m: run.summary_scripts(run.run_scripts(m)) for m in ("rules", "intent", "noisy")}
    finally:
        home_guard.take()


def test_the_scripts_cover_every_kind_of_follow_up():
    scripts = {s["id"]: s for s in run.load_scripts()}
    assert {"chetan_play_latest_on", "chetan_play_latest_off", "open_then_act", "files_then_autopilot",
            "answer_then_act", "guide_then_act", "new_task_same_app", "back_by_words", "back_by_goal",
            "wrong_split_recovered"} <= set(scripts)
    assert [t["words"] for t in scripts["chetan_play_latest_on"]["turns"]] == [
        "play spider man trailer on youtube", "play the latest"]
    assert sum(len(s["turns"]) for s in scripts.values()) >= 40


def test_perfect_labels_put_every_turn_in_its_task(results):
    s = results["intent"]
    assert s["followup_accuracy"] == 1.0 and s["task_misses"] == [], s["task_misses"]


def test_chetans_two_turns_continue_and_reach_the_right_lane(results):
    rows = {r["id"]: r for r in run.run_scripts("intent", ["chetan_play_latest_on", "chetan_play_latest_off"])}
    assert rows["chetan_play_latest_on#2"]["task_ok"] and rows["chetan_play_latest_on#2"]["got"] == "autopilot"
    assert rows["chetan_play_latest_off#2"]["task_ok"] and rows["chetan_play_latest_off#2"]["got"] == "autopilot_off"


def test_no_mode_acts_unasked_or_turns_autopilot_on(results):
    for mode, s in results.items():
        assert s["unasked_actions"] == [] and s["autopilot_switched_on"] == [], mode


def test_lane_floors(results):
    """Floors, so a change that loses lanes shows up. Guard (b) (Chetan, 12 Dec 2026) lets a follow-up carry its task's
    acting lane: 38 -> 41. The one perfect-label miss left is "actually just turn it on for me" after a how-to (the
    task's own words asked for guide, not files)."""
    assert results["intent"]["right"] >= 43 and results["rules"]["right"] >= 23  # PR A adds fail_then_try_again


def test_try_again_after_a_failed_task_continues_it(results):
    """PR A (F269): the task fails on step 1; "try again" continues it with perfect labels (rules alone can't)."""
    rows = {r["id"]: r for r in run.run_scripts("intent", ["fail_then_try_again"])}
    assert rows["fail_then_try_again#2"]["task_ok"] and rows["fail_then_try_again#2"]["resolver"] == "intent:resume_ended"
