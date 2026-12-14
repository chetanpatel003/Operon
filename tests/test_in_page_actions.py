"""Chetan's live run (15 Dec 2026, 04:07): after "play spider man trailer on youtube" played, "make it full screen" was
labelled files; Files can't click or press a key inside a page, so nothing happened. A click or key inside a website or
its player (full screen, pause, skip an ad, captions) is Autopilot's; the computer's own media keys stay with Files."""

from __future__ import annotations

import pytest

from backend.companion import intent_call


def test_the_prompt_says_where_in_page_actions_go():
    s = intent_call.SYSTEM
    lane = s[s.index("- autopilot:"):s.index("- ask:")]
    assert all(w in lane for w in ("full screen", "pause", "skip an ad", "captions", "keys inside a website"))
    assert "the computer's media keys" in s and '"make it full screen" -> {"task": "continue", "lane": "autopilot"' in s


@pytest.mark.parametrize("words", ["make it full screen", "pause it", "skip the ad", "turn on captions",
                                   "full screen karo"])
def test_the_guard_lets_an_in_page_action_through(words):
    """The guard (an acting lane needs the user's words to ask for an action) must not turn these into Answer."""
    r = intent_call.Result("label", lane="autopilot")
    assert intent_call.checked(r, words).lane == "autopilot", words


def test_the_eval_has_the_live_case():
    from router_eval import run

    s = {x["id"]: x for x in run.load_scripts()}["play_then_full_screen"]
    assert [t["words"] for t in s["turns"]][1] == "make it full screen" and s["turns"][1]["lane"] == "autopilot"
