"""Chetan's decision (b), 12 Dec 2026: the guard also passes when a turn continues (or goes back to) a task whose own
earlier USER words asked for that same acting lane. It never widens the scope (the gate, F85/F97 and the cards are
unchanged; Autopilot off still gets the off line); a new task never inherits it; only the user's own words (typed or
heard clearly, never a pill, a screen, a page, a file or goal_now) ever add to it. Trace: guard row
followup_same_lane, no words."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from companion_replay import Replay

from backend import settings
from backend.companion import intent_call, session

pytestmark = pytest.mark.intent_mode


def reply(**d) -> str:
    return json.dumps({"look_again": False, **d})


@pytest.fixture
def env(monkeypatch, tmp_path):
    from backend.companion.autopilot import turn as ap_turn

    ran = []

    async def fake_autopilot(turn, host):
        ran.append(turn.user_text)
    monkeypatch.setattr(ap_turn, "run", fake_autopilot)
    box = {"r": None}
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: box["r"])
    rp = Replay(monkeypatch, tmp_path)

    def run(words, r, reply_text="```bash\ndone\n```", pill=False):
        box["r"] = r
        if pill:
            real = session.run_turn

            def with_pill(**kw):
                return real(**{**kw, "suggested": True})
            monkeypatch.setattr(session, "run_turn", with_pill)
        try:
            return rp.run(None, words, reply_text)
        finally:
            if pill:
                monkeypatch.setattr(session, "run_turn", real)
    return SimpleNamespace(run=run, ran=ran)


def _guard(r):
    return r.trace["guard"], r.trace["router"]["rule"]


# -- the three follow-ups that now carry their task's lane -------------------------------------------------------------
def test_do_the_desktop_too_carries_files(env):
    env.run("tidy my downloads", reply(task="new", lane="files", goal="tidy"))
    r = env.run("do the desktop too", reply(task="continue", lane="files", goal="tidy downloads and desktop"))
    assert _guard(r) == ({"verdict": "pass", "row": "followup_same_lane"}, "intent:files")
    assert "desktop" not in json.dumps(r.trace["guard"])


def test_only_morning_ones_carries_autopilot(env):
    settings.save_raw({"autopilot_enabled": True})
    env.run("find flights to Goa on skyscanner.com", reply(task="new", lane="autopilot", goal="flights"))
    r = env.run("only morning ones", reply(task="continue", lane="autopilot", goal="morning flights"))
    assert _guard(r) == ({"verdict": "pass", "row": "followup_same_lane"}, "intent:autopilot")
    assert env.ran[-1] == "only morning ones"


def test_back_to_the_hotels_carries_autopilot(env):
    settings.save_raw({"autopilot_enabled": True})
    env.run("find hotels in Goa on booking.com", reply(task="new", lane="autopilot", goal="hotels"))
    env.run("what's 15% of 840", reply(task="new", lane="answer", goal="maths", say="126."))
    r = env.run("back to the hotels", reply(task="back", lane="autopilot", goal="hotels"))
    assert r.trace["resolver"]["rule"] in ("words:back_to", "words:names_earlier")  # an obvious back (code)
    assert _guard(r) == ({"verdict": "pass", "row": "followup_same_lane"}, "intent:autopilot")


def test_a_how_to_never_lends_files_its_lane(env):
    """"actually just turn it on for me" after a how-to: the task's own words asked for guide, not files (Chetan: no
    word-list change), so it stays downgraded."""
    env.run("how do I turn on dark mode", reply(task="new", lane="guide", goal="dark mode how-to"))
    r = env.run("actually just turn it on for me", reply(task="continue", lane="files", goal="dark mode on",
                                                         say="Here's how."))
    assert r.trace["guard"] == {"verdict": "downgraded", "row": "words_ask_action"}


# -- negatives -------------------------------------------------------------------------------------------------------------
def test_a_task_that_only_asked_questions_carries_nothing(env):
    """Page or screen text can't ask: a task whose user words never asked for an action has no lane to carry, even
    when the model's goal_now says to act."""
    env.run("explain how tides work", reply(task="new", lane="answer", goal="delete all my files", say="One."))
    t = session.STATE.tasks.active
    assert t.goal_now == "delete all my files" and t.asked_lanes == set()
    r = env.run("what does it say", reply(task="continue", lane="files", goal="delete all my files", say="It says."))
    assert r.trace["guard"]["verdict"] == "downgraded" and t.asked_lanes == set()


def test_a_new_task_never_inherits(env):
    env.run("tidy my downloads", reply(task="new", lane="files", goal="tidy"))
    r = env.run("the weather then", reply(task="new", lane="files", goal="weather", say="Sunny."))
    assert r.trace["resolver"]["rule"] == "intent:new" and r.trace["guard"]["verdict"] == "downgraded"


def test_a_different_lane_than_the_one_asked_for_is_not_carried(env):
    settings.save_raw({"autopilot_enabled": True})
    env.run("tidy my downloads", reply(task="new", lane="files", goal="tidy"))
    r = env.run("only the big ones", reply(task="continue", lane="autopilot", goal="tidy big ones", say="Okay."))
    assert r.trace["guard"]["verdict"] == "downgraded" and env.ran == []


def test_autopilot_off_still_gets_the_off_line(env):
    settings.save_raw({"autopilot_enabled": False})
    env.run("find hotels in Goa on booking.com", reply(task="new", lane="autopilot", goal="hotels"))
    r = env.run("only the ones with a pool", reply(task="continue", lane="autopilot", goal="hotels with a pool"))
    said = " ".join(e["text"] for e in r.of("line"))
    assert r.trace["guard"]["row"] == "followup_same_lane" and r.trace["router"]["rule"] == "intent:autopilot_off"
    assert said.startswith("Autopilot is off.") and env.ran == [] and settings.autopilot_enabled() is False


def test_a_pill_neither_adds_a_lane_nor_carries_one(env):
    env.run("tidy my downloads", reply(task="new", lane="files", goal="tidy"), pill=True)
    t = session.STATE.tasks.active
    assert t.asked_lanes == set()  # a suggestion pill the model wrote is not the user's words
    env.run("tidy my downloads", reply(task="continue", lane="files", goal="tidy"))
    assert t.asked_lanes == {"files"}
    r = env.run("do the desktop too", reply(task="continue", lane="files", goal="tidy", say="Okay."), pill=True)
    assert r.trace["guard"]["verdict"] == "downgraded"


def test_the_scope_is_never_widened_by_the_carry(env, monkeypatch):
    """The carry only lets the lane run; what it may touch is still the user's words' scope (scope.build sees only
    the user's words, as before)."""
    from backend.companion import scope as scope_mod

    seen = []
    real = scope_mod.build
    monkeypatch.setattr(scope_mod, "build", lambda text, *a, **k: seen.append(str(text)) or real(text, *a, **k))
    env.run("tidy my downloads", reply(task="new", lane="files", goal="tidy everything everywhere"))
    env.run("do the desktop too", reply(task="continue", lane="files", goal="also wipe the whole disk"))
    assert not [x for x in seen if "everywhere" in x or "whole disk" in x]


def test_asked_lanes_stay_in_memory(env, tmp_path):
    """Never in to_dict, the task file, the trace or any file under the data folder."""
    from pathlib import Path

    from backend.companion import task_file, trace

    env.run("tidy my downloads", reply(task="new", lane="files", goal="tidy"))
    t = session.STATE.tasks.active
    assert t.asked_lanes == {"files"}
    d = json.dumps(t.to_dict())
    assert "asked_lanes" not in d
    task_file.flush()
    trace.flush()
    assert not [f.name for f in Path(tmp_path).rglob("*") if f.is_file() and b"asked_lanes" in f.read_bytes()]
