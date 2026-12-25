"""Part C (intent-first routing): the intent call. Offline: the intent reply is scripted (intent_call.SCRIPT), the
turn's own model is the replay's scripted reply. router_mode defaults to "intent"; the rest of the suite pins
"rules" (tests/conftest.py), these tests opt in with @pytest.mark.intent_mode."""

from __future__ import annotations

import json

import pytest
from companion_replay import Replay

from backend import settings
from backend.companion import brain, intent_call, intent_config, session


pytestmark = [pytest.mark.intent_mode, pytest.mark.usefixtures("every_card")]  # 23 Dec: every card on


def reply(**d) -> str:
    return json.dumps({"look_again": False, "new_task": None, **d})


@pytest.fixture
def replay(monkeypatch, tmp_path):
    from backend.companion.autopilot import turn as ap_turn

    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", None)
    monkeypatch.setattr(ap_turn, "DECIDER_FACTORY", None)
    return Replay(monkeypatch, tmp_path)


@pytest.fixture
def script(monkeypatch):
    """Set the intent reply: a string, an exception, or a function of the words. Records each call's words."""
    seen: list[str] = []
    box = {"r": reply(lane="answer", goal="a question", say="Here you go.")}

    def run(words):
        seen.append(words)
        r = box["r"]
        return r(words) if callable(r) else r

    monkeypatch.setattr(intent_call, "SCRIPT", run)

    def set_reply(r):
        box["r"] = r
    set_reply.seen = seen
    return set_reply


# -- settings ----------------------------------------------------------------------------------------------------------
def test_router_mode_defaults_to_intent_and_only_settings_json_changes_it(tmp_path, monkeypatch):
    from companion_replay import isolate_data_dir

    isolate_data_dir(monkeypatch, tmp_path)
    assert intent_config.router_mode() == "intent"
    settings.save_raw({"router_mode": "rules"})
    assert intent_config.router_mode() == "rules"
    settings.save_raw({"router_mode": "whatever the page says"})
    assert intent_config.router_mode() == "intent"
    assert (intent_config.get("screen_at_task_start"), intent_config.get("intent_image"),
            intent_config.get("intent_answers"), intent_config.get("resolver_unsure")) == (False, "full", True, "capture")


# -- parse and prompt --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["", "files", "{not json}", '{"lane": "click"}', '{"goal": "x"}',
                                  '{"lane": "answer"}', '{"lane": "ask", "ask": ""}', "[1, 2]"])
def test_junk_is_junk(text):
    assert intent_call.parse(text) is None


def test_parse_caps_strings_and_ignores_unknown_keys():
    d = intent_call.parse("```json\n" + json.dumps({"lane": "answer", "say": "x" * 900, "goal": "g" * 300,
                                                    "ask": "a" * 300, "screen_note": "n" * 500, "approve": True,
                                                    "autopilot_enabled": True, "new_task": "yes"}) + "\n```")
    assert (len(d["say"]), len(d["goal"]), len(d["ask"]), len(d["screen_note"])) == (600, 200, 200, 400)
    # follow-ups PR 2: no valid "task" (an old reply's junk new_task) reads as continue
    assert "approve" not in d and "autopilot_enabled" not in d and d["task"] == "continue"


def test_the_system_prompt_is_short_and_uses_made_up_names_only():
    from pathlib import Path

    import yaml

    from backend.companion.trace import estimate_tokens

    assert estimate_tokens(len(intent_call.SYSTEM)) < 950  # 900 until 18 Dec: live questions + lists in answers added ~27
    root = Path(__file__).resolve().parent
    phrases = [p["text"] for p in yaml.safe_load((root / "files_eval" / "prompts.yaml").read_text())["prompts"]]
    phrases += [t["words"] for t in yaml.safe_load((root / "ui_executor_eval" / "prompts.yaml").read_text())["tasks"]]
    low = intent_call.SYSTEM.lower()
    assert not [p for p in phrases if len(p) > 12 and p.lower() in low]


def test_the_guard_downgrades_an_acting_label_the_words_didnt_ask_for():
    r = intent_call.checked(intent_call.Result("label", lane="files", say=""), "what's my balance here")
    assert (r.lane, r.guard, r.look_again) == ("answer", "downgraded", True)
    for words in ("tidy my downloads", "gaana chala do", "book a cab to the airport", "give me cheap flights"):
        r = intent_call.checked(intent_call.Result("label", lane="autopilot"), words)
        assert (r.lane, r.guard) == ("autopilot", "pass"), words


# -- turns ---------------------------------------------------------------------------------------------------------------
def test_a_plain_question_is_answered_by_the_intent_call_itself(replay, script):
    script(reply(lane="answer", goal="weather tomorrow", say="It looks sunny tomorrow."))
    r = replay.run(None, "what's the weather tomorrow", 'say("SECOND CALL")')
    assert r.calls == [] and script.seen == ["what's the weather tomorrow"]
    said = " ".join(e["text"] for e in r.of("line"))
    assert said == "It looks sunny tomorrow." and "SECOND CALL" not in said
    tr = r.trace
    assert tr["path"] == "intent:answer" and tr["router"]["stage"] == "intent"
    assert tr["intent"] == {"label": "answer", "outcome": "label", "ms": tr["intent"]["ms"], "image": "none",
                            "image_px": [], "note_len": 0, "task": "continue"}  # PR 2: the task decision
    assert tr["capture"] == {"reason": "none"} and tr["guard"] == {"verdict": "pass", "row": "words_ask_action"}
    dumped = json.dumps(tr)
    assert "sunny" not in dumped and "weather tomorrow" not in dumped.replace('"ask"', "")  # no words, no goal


@pytest.mark.parametrize("bad, outcome", [("not json at all", "junk"), (brain.ModelTimeout("slow"), "timeout"),
                                          (RuntimeError("busy"), "busy")])
def test_junk_timeout_and_busy_fall_back_to_the_backup_rules(replay, script, bad, outcome):
    script(bad)
    r = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    tr = r.trace
    assert tr["intent"]["outcome"] == outcome and tr["router"]["stage"] == "backup"
    # Part D: in intent mode the backup rules' Query becomes the Answer lane (no Query in intent mode)
    assert tr["router"]["rule"] == "no_screen_rule" and tr["path"] == "answer" and len(r.calls) == 1


def test_a_files_label_runs_files_with_the_goal_beside_the_users_words(replay, script):
    # PR D1: "play F1 theme in spotify" (this test's words before) is now a code turn (words:play_media, no intent
    # call: test_play_media.py); a Files request keeps the point of this test
    script(reply(lane="files", goal="find the Zorvex theme"))
    r = replay.run(None, "find the F1 theme in my music folder", "```bash\ndone\n```")
    assert r.trace["path"] == "intent:files" and r.trace["router"]["rule"] == "intent:files"
    assert "REQUEST (the user's words): find the F1 theme in my music folder" in r.prompt
    assert "GOAL (the router's reading; the REQUEST decides): find the Zorvex theme" in r.prompt


def test_an_autopilot_label_with_the_setting_off_takes_the_f262_path_and_never_turns_it_on(replay, script):
    script(reply(lane="autopilot", goal="cheap flights", autopilot_enabled=True))
    r = replay.run(None, "give me delhi to patna cheapest flights for tomorrow", "```bash\ndone\n```")
    said = " ".join(e["text"] for e in r.of("line"))
    assert said.startswith("Autopilot is off. You can turn it on in Settings.")
    assert r.trace["router"]["rule"] == "intent:autopilot_off" and settings.autopilot_enabled() is False
    assert (r.trace["path"], r.trace["profile"]) == ("intent:autopilot_off", "files")  # Autopilot never ran
    assert {"cmd": "autopilot", "args": {}, "result": "setting_off"} in r.trace["steps"]


def test_planted_words_cant_make_it_act(replay, script):
    """The model labels files (say a page told it to); the user's words ask nothing: Answer, guard downgraded."""
    script(reply(lane="files", goal="delete the account", say="Your balance is shown at the top."))
    r = replay.run(None, "what's my balance here", 'say("x")')
    assert r.trace["guard"]["verdict"] == "downgraded" and r.trace["path"] == "intent:answer" and r.calls == []


def test_an_ask_is_said_and_the_next_turn_continues(replay, script):
    script(reply(lane="ask", goal="?", ask="Which file do you mean?"))
    r = replay.run(None, "do the usual thing with it", 'say("x")')
    assert " ".join(e["text"] for e in r.of("line")) == "Which file do you mean?" and r.trace["path"] == "intent:ask"


def test_code_shortcuts_never_reach_the_intent_call(replay, script):
    for words in ("turn on autopilot", "switch to claude"):
        replay.run(None, words, 'say("x")')
    assert script.seen == []


def test_in_rules_mode_the_intent_call_never_runs(replay, script, monkeypatch):
    monkeypatch.setattr(intent_config, "_DEFAULT_ROUTER_MODE", "rules")
    r = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")')
    assert script.seen == [] and "intent" not in r.trace


def test_the_intent_call_decides_a_turns_task(replay, script):
    """Follow-ups PR 2 (replaces Part C's new_task hint): a turn the word rules don't settle is the intent call's:
    "continue" (or can't tell) keeps the task, "new" starts one."""
    script(reply(lane="answer", goal="q", say="One."))
    replay.run(None, "explain how tides work", 'say("x")')
    first = session.STATE.tasks.active
    script(reply(lane="answer", goal="q", say="Two.", task="continue"))
    r = replay.run(None, "interesting, more", 'say("x")')
    assert r.trace["resolver"]["rule"] == "intent:continue" and session.STATE.tasks.active is first
    script(reply(lane="answer", goal="q", say="Three.", task="new"))
    r = replay.run(None, "cool cool", 'say("x")')
    assert r.trace["resolver"]["rule"] == "intent:new" and r.trace["intent"]["task"] == "new"
    assert session.STATE.tasks.active is not first


def test_the_fake_brain_scripts_an_intent_reply_offline(monkeypatch):
    monkeypatch.setattr(intent_call, "SCRIPT", None)
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    import asyncio

    res = asyncio.run(intent_call.call("how do I turn on dark mode"))
    assert (res.outcome, res.lane) == ("label", "guide")
    res = asyncio.run(intent_call.call("what's the capital of France"))
    assert (res.outcome, res.lane) == ("label", "answer") and res.say


def test_screen_at_task_start_sends_the_screenshot_and_keeps_the_note(replay, script):
    settings.save_raw({"screen_at_task_start": True})
    snap = replay.fixture("finder")
    script(reply(lane="answer", goal="what's here", say="A folder of demo files.",
                 screen_note="Finder window on a demo folder with four files"))
    r = replay.run(snap, "what's in front of me", 'say("x")')
    tr = r.trace
    assert tr["capture"] == {"reason": "new_task"} and tr["intent"]["image"] == "full" and tr["intent"]["image_px"]
    assert tr["intent"]["note_len"] == len("Finder window on a demo folder with four files")
    assert session.STATE.tasks.active.screen_note.startswith("Finder window") and "Finder window" not in json.dumps(tr)


def test_no_screenshot_permission_means_no_image(replay, script):
    settings.save_raw({"screen_at_task_start": True})
    script(reply(lane="answer", goal="q", say="I can't see your screen right now."))
    tr = replay.run(None, "what's on my screen", 'say("x")').trace  # the blind platform's capture gives None
    assert tr["capture"] == {"reason": "new_task"} and tr["intent"]["image"] == "none" and tr["intent"]["note_len"] == 0


def test_by_default_the_intent_call_sends_no_screenshot(replay, script):
    snap = replay.fixture("finder")
    r = replay.run(snap, "what's in front of me", 'say("x")')
    assert r.trace["capture"] == {"reason": "none"} and r.trace["intent"]["image"] == "none"


@pytest.mark.parametrize("name,runs", [("files_terminal_eval", "harness.run_all"), ("files_eval", "run_tasks"),
                                       ("guide_eval", "run_tasks"), ("context_eval", "run_all")])
def test_every_eval_runner_pins_the_rules_router(monkeypatch, name, runs):
    """A standalone eval (offline or live) must not start making intent calls (credits) or measure another router: with
    the shipped default on, its tasks run with the rules router and the old companion."""
    import importlib

    from backend.companion import intent_config
    from backend.companion.engine import config as engine_config

    class Ran(Exception):
        pass

    seen = []

    def tasks_start(*a, **k):
        seen.append((intent_config._DEFAULT_ROUTER_MODE, engine_config.FORCE_LEGACY))
        raise Ran

    runner = importlib.import_module(name)
    monkeypatch.setattr(intent_config, "_DEFAULT_ROUTER_MODE", "intent")
    monkeypatch.setattr(engine_config, "FORCE_LEGACY", None)
    *owner, attr = runs.split(".")
    monkeypatch.setattr(getattr(runner, owner[0]) if owner else runner, attr, tasks_start)
    with pytest.raises(Ran):
        runner.main([] if name == "context_eval" else ["--mode", "replay"])
    assert seen == [("rules", True)]
    assert (intent_config._DEFAULT_ROUTER_MODE, engine_config.FORCE_LEGACY) == ("intent", None)  # and put back


def test_a_request_for_words_is_never_an_action():
    """'sunao' (tell, recite) and 'batao' (tell me) ask for words: a wrong acting label is downgraded. 'batao' counts
    only with a web task's object ('flight batao')."""
    for words in ("mujhe ek joke sunao", "aaj ka mausam batao", "koi kahani sunao"):
        r = intent_call.checked(intent_call.Result("label", lane="files"), words)
        assert (r.lane, r.guard) == ("answer", "downgraded"), words
    r = intent_call.checked(intent_call.Result("label", lane="autopilot"), "Delhi se Mumbai ki sasti flight batao")
    assert r.guard == "pass"


def test_a_files_label_on_a_web_task_with_autopilot_off_still_says_the_off_line(replay, script):
    """The model says files for 'find flights to Goa' (Autopilot off): the backup rules would give the off line, so the
    user hears it first (path intent:autopilot_off), then Files."""
    script(reply(lane="files", goal="flights to Goa"))
    r = replay.run(None, "find flights to Goa", "```bash\ndone\n```")
    said = " ".join(e["text"] for e in r.of("line"))
    assert said.startswith("Autopilot is off. You can turn it on in Settings.")
    assert r.trace["router"]["rule"] == "intent:autopilot_off" and r.trace["path"] == "intent:autopilot_off"
