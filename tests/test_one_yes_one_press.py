"""Bug 87: a press that went through but showed nothing yet (a slow page) was made again. Autopilot pressed Enter on the
same button; the ladder (escalate.run_step) tried its next ways even after the user's yes on a card, when the button's name
wasn't one it knows as irreversible: "End call", or Send in Hindi, up to three presses for one yes. Offline."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import escalate, platform, session
from backend.companion.platform import fingerprint
from tests.test_escalate_ways import SEND, Turn, World, fast_checks, ways  # noqa: F401 (fast_checks: autouse)

ASKED = ["Send", "भेजें", "End call", "Pay now", "Place order", "Envoyer", "送信"]


def press(name, confirmed=False, works=(), supports=("press", "focus"), answer="confirm"):
    target = dict(SEND, name=name)
    w = World(target, works=works, supports=supports)
    w.focus_lands_on = target
    prev = platform.install(w.p)
    try:
        turn = Turn(session.prepare(None, (50, 50), False))
        turn.answer = answer
        out = asyncio.run(escalate.run_step(turn, session.HOST, fingerprint.fingerprint(target), "click", label=name,
                                            user_asked=True, profile="guide", confirmed=confirmed))
    finally:
        platform.install(prev)
    return out, turn, w


@pytest.mark.parametrize("name", ASKED + ["Continue", "Zorblax"])
def test_a_yes_given_before_the_step_is_one_press(name):
    out, turn, w = press(name, confirmed=True)
    assert ways(out) == [("press", "failed")] and not w.p.inputs and turn.asked == 0
    assert out.result == "failed" and out.reason in ("irreversible", "confirmed")


@pytest.mark.parametrize("name", ["भेजें", "End call", "Pay now"])
def test_a_yes_on_the_gates_own_card_is_one_press(name):
    out, turn, w = press(name)
    assert turn.asked == 1 and ways(out) == [("press", "failed")] and not w.p.inputs


@pytest.mark.parametrize("name", ["भेजें", "End call"])
def test_a_way_that_never_ran_still_moves_on_with_the_same_yes(name):
    out, turn, w = press(name, confirmed=True, works={"click"}, supports=())
    assert out.result == "done" and ways(out) == [("press", "not_attempted"), ("click", "done")] and turn.asked == 0


def test_a_press_nobody_was_asked_about_keeps_its_other_ways():
    out, turn, w = press("Continue", works={"click"})
    assert out.result == "done" and ways(out) == [("press", "failed"), ("click", "done")] and turn.asked == 0
