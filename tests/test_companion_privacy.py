"""The companion only looks at the screen when the question is about it."""

import asyncio

import pytest

from backend.companion import intent, session
from backend.companion import platform as platform_mod
from backend.companion.platform.base import NoPlatform
from companion_replay import isolate_data_dir


class _Speaker:
    def __init__(self, on_event):
        self.on_event = on_event

    def say(self, line_id, text):
        self.on_event("start", line_id)
        self.on_event("end", line_id)

    def finish(self):
        pass

    def wait(self, timeout=None):
        return True

    def stop(self):
        pass


@pytest.fixture
def turn_env(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)  # companion.log, Activity, trace: never the repo's data/
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    monkeypatch.setattr(session.speech, "LineSpeaker", _Speaker)
    shots = []

    class Counting(NoPlatform):
        def capture(self, mon):
            shots.append(mon)
            return None  # pretend capture failed: we only care whether it was attempted

    monkeypatch.setattr(platform_mod, "_current", Counting())
    monkeypatch.setattr(session, "prepare", lambda *a, **k: session.Prepared(window={}, monitor=None, cursor=(0, 0)))
    session.STATE.history.clear()
    session.STATE.guide = None
    session.STATE.pending_look = ""
    session.STATE.last_look_at = 0.0
    return shots


def _run(**kw):
    async def go():
        return [ev async for ev in session.run_turn(voice=False, monitor=None, cursor=None, **kw)]
    return asyncio.run(go())


def test_ordinary_question_never_captures(turn_env):
    evs = _run(text="who is rohit sharma?")
    assert turn_env == []
    assert any(e["type"] in ("look_now", "line") for e in evs)


def test_ai_needing_the_screen_looks_straight_away(turn_env):
    # The word patterns miss it; the AI says it needs the screen. Instead of
    # asking "can I look?", the turn hands back the question to re-ask with a
    # screenshot (the overlay does that at once), saying nothing blind.
    evs = _run(text="what's the total of column B?")
    assert turn_env == []
    look = [e for e in evs if e["type"] == "look_now"]
    assert look and look[0]["question"] == "what's the total of column B?"
    assert not any(e["type"] in ("need_screen", "line") for e in evs)
    assert evs[-1]["type"] == "end"
    assert session.STATE.history == []  # the blind try isn't remembered

    _run(text="what's the total of column B?", look=True)
    assert len(turn_env) == 1


def test_commands_on_screen_look():
    for q in ("Search for a song on YouTube.", "search for a romantic song", "can you play the next video",
              "hey, open my downloads"):
        assert intent.needs_screen(q), q
    for q in ("stop", "who sang tum hi ho", "write a poem about rain"):
        assert not intent.needs_screen(q), q


def test_follow_up_after_a_look_looks_again(turn_env):
    _run(text="where is the search box?")
    assert len(turn_env) == 1
    now = __import__("time").time()
    session.STATE.last_look_at = session.STATE.last_turn_at = now  # capture is faked to fail; pretend it worked
    session.STATE.history.append({"role": "user", "content": "x"})
    _run(text="do it for me")
    assert len(turn_env) == 2


def test_screen_question_looks(turn_env):
    _run(text="where is the export button?")
    assert len(turn_env) == 1


def test_intent_examples():
    assert not intent.needs_screen("who is rohit sharma?")
    assert intent.needs_screen("guide me through this page")
    assert intent.is_yes_look("sure, go ahead")
    assert not intent.is_yes_look("no thanks")


def test_how_tos_on_the_computer_look():
    # Without a look these got generic steps, even Windows steps on a Mac.
    for q in ("help me create a folder", "hey, help me create google developer account",
              "how do i change my wallpaper", "how to turn on dark mode"):
        assert intent.needs_screen(q), q
    for q in ("what's 15% of 80", "tell me a joke", "what is the capital of france"):
        assert not intent.needs_screen(q), q


# --- precise pointing --------------------------------------------------------
from backend.companion import script as _script

_CTL = [{"id": 1, "kind": "button", "name": "Settings", "rect": [1020, 70, 40, 40]},
        {"id": 2, "kind": "edit", "name": "What would you like to get done?", "rect": [100, 925, 800, 70]}]


def _marks(line):
    return [c.to_dict() for c in _script.ScriptParser(1100, 1050, _CTL).feed(line + "\n")]


def test_point_by_control_number():
    m = _marks('target(#1, "Settings")')[0]
    assert (m["x"], m["y"], m["w"], m["h"]) == (1020, 70, 40, 40) and m["snapped"]


def test_wrong_position_rescued_by_label():
    m = _marks('ring(960, 80, "Settings")')[0]
    assert m["control"] == 1


def test_spot_inside_a_control_snaps_to_it():
    m = _marks('target(400, 950, 120, 40, "text box")')[0]
    assert m["control"] == 2


def test_unknown_number_draws_nothing():
    assert _marks("ring(#9)") == []


def test_a_question_mid_walkthrough_keeps_the_step():
    from backend.companion import prompt

    ctx = prompt.context_block(
        shot_w=1280, shot_h=720, cursor=None, window={"app": "Google Chrome", "title": "Play Console"},
        controls=[], monitor_count=1,
        guide={"task": "create a Google developer account", "steps": ["Developer name"], "plan": ["a", "b"],
               "current": 2},
        clicked=None, asked="suggest a developer name",
    )
    assert "asked you something in the middle of the current step" in ctx
    assert "SAME step again" in ctx
    assert "did the manual step" not in ctx
    assert "Active app: Google Chrome" in ctx


# -- Part D: intent mode (router_mode = intent). A screenshot only for the triggers: a new task with
# screen_at_task_start on, the front app changed, the resolver unsure, a look asked for again, the Look button. Never on
# a follow-up whose front app is unchanged. (The tests above run the rules router: today's assertions still hold.)
@pytest.mark.intent_mode
def test_intent_mode_an_ordinary_question_never_captures(turn_env):
    evs = _run(text="who is rohit sharma?")
    assert turn_env == [] and any(e["type"] == "line" for e in evs)


@pytest.mark.intent_mode
def test_intent_mode_captures_at_a_new_task_only_with_the_setting_and_never_on_an_unchanged_follow_up(turn_env):
    from backend import settings

    settings.save_raw({"screen_at_task_start": True})
    session.STATE.tasks = session.tasks.Store()  # no task left by an earlier test: this one starts a new task
    _run(text="who is rohit sharma?")
    assert len(turn_env) == 1  # the new task's trigger
    _run(text="go on")  # the same task, the same front app (none readable here): no new screenshot
    assert len(turn_env) == 1


@pytest.mark.intent_mode
def test_intent_mode_the_look_button_captures(turn_env):
    _run(text="what is this", look=True)
    assert len(turn_env) == 1
