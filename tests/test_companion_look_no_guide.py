"""F16: Look never starts a walkthrough. It answers and points (marks; a
target is drawn as a ring), offers "Want me to walk you through it?", and a
"yes" starts Guide on the original question. Offline; Replay isolates data."""

from __future__ import annotations

import pytest

from backend.companion import profiles, router, session
from companion_replay import Replay, controls_in_prompt

R = router.Request
QUESTION = "what's on my screen?"  # routes to Look


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_look_has_no_guiding_tools():
    assert not ({"plan", "step", "wait_for_user", "done"} & profiles.LOOK.tools)
    assert {"ring", "point", "target"} <= profiles.LOOK.tools  # it can still point at things
    assert "Want me to walk you through it?" in profiles.LOOK.instructions


def test_a_look_reply_with_guiding_commands_starts_no_walkthrough(replay):
    snap = replay.fixture("finder")

    def reply(p):
        c = controls_in_prompt(p)[0]
        return "\n".join(['plan(["Open File", "New Folder"])', "step(1, 2)", 'say("That\'s your Desktop folder.")',
                          f'target(#{c["id"]}, "{c["name"]}")', 'wait_for_user("Click it")', "done()"])

    r = replay.run(snap, QUESTION, reply)
    assert r.trace["router"]["profile"] == "look" and r.trace["path"] == "look"
    assert session.STATE.guide is None and not r.of("plan") and not r.of("step") and not r.of("target")
    assert not r.of("wait_user") and r.of("end")[-1]["guiding"] is False
    results = {s["cmd"]: s["result"] for s in r.trace["steps"]}
    assert all(results[c] == "dropped:guiding" for c in ("plan", "step", "wait_for_user", "done"))
    assert [m["kind"] for m in r.of("mark")] == ["ring"]  # the target, drawn as a ring


def test_look_offers_a_walkthrough_and_yes_starts_guide_on_the_question(replay):
    snap = replay.fixture("finder")
    offer = replay.run(snap, "can I make folders in this window?", 'say("Yes: File, then New Folder.")\n'
                                                                    'say("Want me to walk you through it?")')
    assert offer.trace["router"]["profile"] == "look" and offer.trace["path"] == "look"
    assert session.STATE.pending_guide == "can I make folders in this window?"

    yes = replay.run(snap, "yes", 'plan(["Open File", "New Folder"])\nstep(1, 2)\nsay("Open the File menu.")')
    assert yes.trace["router"]["rule"] == "yes_to_guide" and yes.trace["router"]["profile"] == "guide"
    assert yes.calls[0]["messages"][-1]["content"].endswith("can I make folders in this window?")
    assert session.STATE.guide is not None and session.STATE.pending_guide == ""


def test_no_thanks_clears_the_offer(replay):
    snap = replay.fixture("finder")
    replay.run(snap, QUESTION, 'say("That\'s your Desktop.")\nsay("Want me to walk you through it?")')
    assert session.STATE.pending_guide
    r = replay.run(snap, "no thanks", 'say("Okay.")')
    assert session.STATE.pending_guide == "" and r.trace["router"]["rule"] != "yes_to_guide"
    assert session.STATE.guide is None


def test_yes_to_guide_routes_guide_with_the_original_question():
    r = router.route(R(text="yes", pending_guide="how do I make a new folder"))
    assert (r.profile, r.capture, r.rule, r.text) == ("guide", True, "yes_to_guide", "how do I make a new folder")
    assert router.route(R(text="no thanks", pending_guide="how do I make a new folder")).rule != "yes_to_guide"
