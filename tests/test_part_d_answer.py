"""Part D (intent-first routing): the Answer lane. In intent mode Query is never chosen and Look becomes Answer
(Look with an optional image); the rules router is unchanged."""

from __future__ import annotations

import json

import pytest
from companion_replay import Replay

from backend import settings
from backend.companion import context_windows, intent_call, profiles, prompt, session


def reply(**d) -> str:
    return json.dumps({"look_again": False, "new_task": None, **d})


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_answer_is_look_with_an_optional_image():
    a = profiles.ANSWER
    assert a.name == "answer" and profiles.PROFILES["answer"] is a
    assert a.instructions == profiles.LOOK.instructions and a.tools == profiles.LOOK.tools | {"need_screen"}
    assert a.looks_at_screen and context_windows.ceiling("answer") > 0
    assert "need_screen" in profiles.ANSWER_BLIND_TOOLS and not (profiles.ANSWER_BLIND_TOOLS & profiles.MARKS)


@pytest.mark.intent_mode
def test_in_intent_mode_the_backup_rules_query_is_the_answer_lane_with_the_blind_prompt(replay, monkeypatch):
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: "junk")
    r = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    assert (r.trace["path"], r.trace["profile"], r.trace["router"]["profile"]) == ("answer", "answer", "answer")
    assert r.trace["router"]["rule"] == "no_screen_rule" and len(r.calls) == 1
    assert prompt.SYSTEM_BLIND[:60] in r.calls[-1]["system"] and r.calls[-1].get("image") in (None, "")


@pytest.mark.intent_mode
def test_an_answer_label_without_say_runs_the_answer_lane(replay, monkeypatch):
    settings.save_raw({"intent_answers": False})
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: reply(lane="answer", goal="q", say="unused"))
    r = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    assert r.trace["path"] == "intent:answer" and r.trace["profile"] == "answer" and len(r.calls) == 1


def test_in_rules_mode_query_and_look_are_unchanged(replay):
    r = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    assert r.trace["path"] == "query" and r.trace["profile"] == "query"


@pytest.mark.intent_mode
def test_the_look_button_is_answer_with_a_capture(replay, monkeypatch):
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: (_ for _ in ()).throw(AssertionError("no intent call")))
    snap = replay.fixture("finder")
    r = replay.run(snap, "what is this", 'say("A folder.")', look=True)
    assert r.trace["profile"] == "answer" and r.trace["capture"] == {"reason": "look_button"} and r.captured


@pytest.mark.intent_mode
def test_a_screen_question_from_the_backup_rules_is_answer_with_a_capture(replay, monkeypatch):
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: "junk")
    snap = replay.fixture("finder")
    r = replay.run(snap, "what does this button do", 'say("It makes a folder.")')
    assert r.trace["profile"] == "answer" and r.trace["path"] == "answer" and r.captured


@pytest.mark.intent_mode
def test_do_it_with_no_screenshot_and_no_note_still_asks(replay, monkeypatch):
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: "junk")  # the backup rules' ask:vague
    r = replay.run(None, "do it", 'say("x")')
    assert r.trace["router"]["rule"] == "ask:vague"


@pytest.mark.intent_mode
def test_do_it_with_a_screen_note_is_answered_not_asked(replay, monkeypatch):
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: "junk")
    from companion_replay import reset_state

    reset_state()
    task = session.tasks.TaskRecord("check the report", "answer")
    session.STATE.tasks.active = task
    task.set_screen_note("A report open in a spreadsheet", {"app_id": "a", "window_title": "x"})
    r = replay.run(None, "do it", 'say("Done reading it.")')
    assert r.trace["router"]["rule"] == "intent:answer_from_screen" and r.trace["profile"] == "answer"
