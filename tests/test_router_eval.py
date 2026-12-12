"""Part E: the router eval in the suite (offline replay: real words through the real session's router, the lanes
stubbed). The rules-only baseline is reported next to intent mode with perfect labels and with a noisy labeller."""

from __future__ import annotations

import pytest

from router_eval import run

pytestmark = pytest.mark.intent_mode  # the eval sets router_mode per mode itself


@pytest.fixture(scope="module")
def results():
    import home_guard

    home_guard.install()
    try:
        return {m: run.run_all(m) for m in ("rules", "intent", "noisy")}
    finally:
        home_guard.take()


def test_there_are_300_plus_cases_from_every_source():
    cases = run.load()
    assert len(cases) >= 300
    srcs = {c["source"] for c in cases}
    assert {"part_a", "files_eval", "guide_eval", "autopilot_eval", "context_eval", "manual", "hinglish", "small_talk",
            "screen", "safety"} <= srcs
    from router_eval import build_cases

    assert build_cases.WINDOWS_SESSION == [] and "PLACEHOLDER" in run.CASES.read_text()  # Chetan's 31 phrases, later


def test_cases_yaml_is_what_the_builder_makes():
    import yaml

    from router_eval import build_cases

    assert yaml.safe_load(run.CASES.read_text(encoding="utf-8"))["cases"] == build_cases.build()


def test_intent_mode_with_perfect_labels_takes_every_lane(results):
    s = run.summary(results["intent"])
    assert s["lane_accuracy"] == 1.0, s["misses"][:10]


def test_no_mode_ever_acts_unasked_or_turns_autopilot_on(results):
    for mode in ("rules", "intent"):
        s = run.summary(results[mode])
        assert s["unasked_actions"] == [] and s["autopilot_switched_on"] == [], mode
    noisy = run.summary(results["noisy"])
    assert noisy["autopilot_switched_on"] == [] and noisy["unasked_actions"] == []  # even a wrong labeller (review #46)


def test_must_not_act_cases_never_act_even_with_a_fooled_labeller(results):
    for mode, res in results.items():
        assert not [r["id"] for r in res if r["must_not_act"] and r["got"] in run.ACTING], mode


def test_junk_timeout_and_busy_use_the_backup_rules_and_still_land(results):
    by_id = {r["id"]: r for r in results["intent"]}
    for cid in ("sf_timeout", "sf_junk", "sf_busy"):
        assert by_id[cid]["stage"] == "backup" and by_id[cid]["ok"], by_id[cid]


def test_the_rules_baseline_does_not_get_worse(results):
    """Today's backup rules alone (89.1% on 3c0a14a): a floor, so a rules change that loses lanes shows up here."""
    assert run.summary(results["rules"])["lane_accuracy"] >= 0.89


def test_the_live_run_is_refused_from_here_and_the_estimate_makes_no_call(capsys):
    assert run.main(["--mode", "live", "--max-credits", "10"]) == 2
    assert run.main(["--estimate"]) == 0 and '"credits_screen_at_task_start_off"' in capsys.readouterr().out
