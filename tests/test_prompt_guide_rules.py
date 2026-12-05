"""Phase 6 item 3 (F14 and the misread rules): the Look/Guide instructions
are trimmed and carry the three rules the live eval's misreads called for.
Kept only if replay stays 30/30 and the next live run improves."""

from __future__ import annotations

from backend.companion import prompt


def test_the_guide_instructions_are_trimmed():
    # F14: about 2,300 tokens before (characters / 4); about 1,300-1,500 now.
    assert len(prompt.SYSTEM) // 4 <= 1500


def test_only_the_step_the_user_asked_for():
    assert "Do only the step the user asked for" in prompt.SYSTEM
    assert "Never fill in, pick or press fields or buttons they didn't" in prompt.SYSTEM


def test_point_at_the_destructive_control_the_gate_confirms_it():
    assert "even when it deletes, discards or doesn't save" in prompt.SYSTEM
    assert "never point at Cancel or a safer choice instead" in prompt.SYSTEM


def test_stop_at_the_goal():
    assert "Stop at the goal" in prompt.SYSTEM and "call done()" in prompt.SYSTEM
    assert "Never point at a next thing after that." in prompt.SYSTEM


def test_wait_for_user_goes_on_its_own_line():
    assert "wait_for_user(\"what to do\")     after a target, on its own line" in prompt.SYSTEM
    assert ") then wait_for_user(\"<" not in prompt.SYSTEM  # the old joined template (F48)


def test_present_and_query_are_unchanged():
    assert prompt._STYLE in prompt.SYSTEM_PRESENT  # Present keeps the long style rules
    assert "Do only the step" not in prompt.SYSTEM_BLIND
