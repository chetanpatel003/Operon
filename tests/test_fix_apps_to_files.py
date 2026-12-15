"""PR A (fix/apps-to-files, F268, F269; Chetan, 12 Dec 2026): Autopilot never opens apps; a refused command goes back
to the model once; code opens a named site on a blank window; Files asks to open the website when an app isn't
installed; a just-failed task stays 5 minutes so a follow-up continues it. Offline: fake drivers, scripted models."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from backend.companion.autopilot import decide, loop as L
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind
from tests.ui_executor.uix_loop_helpers import FakeHost, ScriptDecider, make

YT = "https://www.youtube.com"


def _blank_then_youtube():
    return FakeDriver([Screen("blank", [], where=""),
                       Screen("yt", [FakeControl("link", "Spider-Man trailer"), FakeControl("button", "Search")],
                              data_text="YouTube", where=YT)], start="blank")


# -- 1, 2: no open app; a refused command goes back to the model once --------------------------------------------------
def test_decide_no_longer_offers_open_app():
    assert "open app" not in decide.SYSTEM and "open url" in decide.SYSTEM


@pytest.mark.asyncio
async def test_open_app_is_refused_and_goes_back_to_the_model_once():
    d = ScriptDecider(['open app "YouTube"', 'done "Found it."'])
    ap, host, trace, _, _ = make(_blank_then_youtube(), d, goal="watch something")  # no site named: no step 0
    res = await ap.run()
    assert res.state == "done" and d.calls == 2 and host.guides == []
    assert any("That command isn't available here: open_app. Use another command." in h for h in d.requests[1].history)
    assert any(r.get("reason") == "not_supported" and r.get("outcome") == "refused" for r in trace.rows)


@pytest.mark.asyncio
async def test_a_second_refusal_takes_todays_hand_over():
    d = ScriptDecider(['open app "YouTube"', 'open app "Safari"'])
    ap, host, _, _, _ = make(_blank_then_youtube(), d, goal="watch something")
    res = await ap.run()
    assert d.calls == 2 and res.state == L.TO_GUIDE and len(host.guides) == 1


# -- 3: a blank window --------------------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_named_site_opens_as_step_0_with_no_model_call():
    d = ScriptDecider(['done "Opened it."'])
    ap, _, trace, _, _ = make(_blank_then_youtube(), d, goal="play spider man trailer on youtube")
    res = await ap.run()
    assert res.state == "done" and d.calls == 1
    assert d.requests[0].observation.where == YT  # the model first sees the site, never the blank window
    assert trace.rows[0].get("model_called") in (False, None)


@pytest.mark.asyncio
async def test_no_site_named_tells_decide_to_start_there():
    d = ScriptDecider(['ask "Which site should I use?"'])
    ap, *_ = make(_blank_then_youtube(), d, goal="buy the lamp", host=FakeHost(ask="Stop"))
    await ap.run()
    assert L.NO_PAGE_LINE in d.requests[0].history


def test_start_url():
    assert L.start_url("play spider man trailer on youtube") == YT
    assert L.start_url("log in on http://127.0.0.1:7852/login.html") == "http://127.0.0.1:7852/login.html"
    assert L.start_url("find flights on skyscanner.com") == "https://skyscanner.com"
    assert L.start_url("buy the lamp") == ""


# -- 4: Files and an app that isn't installed ---------------------------------------------------------------------------
@pytest.mark.parametrize("os_name", ["mac", "win"])
def test_an_app_that_isnt_installed_with_a_website_asks_first(monkeypatch, os_name):
    from backend.companion.platform import apps
    from backend.companion.terminal import run as run_mod
    from backend.companion.terminal.command import ASK_FIRST

    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: None)
    o = run_mod.Outcome(cmd=SimpleNamespace(verb="launch_app"))
    run_mod._x_launch(SimpleNamespace(args={"app": "Spotify"}), SimpleNamespace(os_name=os_name), o)
    s = o.steps[0]
    assert (s.op, s.tier, s.args["url"]) == ("open_url", ASK_FIRST, "https://open.spotify.com")
    assert s.card == "Spotify isn't installed as an app. Open open.spotify.com in your browser instead?"
    assert o.notes == []  # nothing said as if it had opened


def test_an_app_that_isnt_installed_with_no_website_says_so(monkeypatch):
    from backend.companion.platform import apps
    from backend.companion.platform.files import FilesError
    from backend.companion.terminal import run as run_mod

    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: None)
    with pytest.raises(FilesError, match=r"^Quokkapad isn't installed\.$"):
        run_mod._x_launch(SimpleNamespace(args={"app": "Quokkapad"}), SimpleNamespace(os_name="mac"),
                          run_mod.Outcome(cmd=SimpleNamespace(verb="launch_app")))


# -- 5: F269, a task that just ended --------------------------------------------------------------------------------------
def _store():
    from backend.companion import tasks

    now = [1000.0]
    return tasks.Store(clock=lambda: now[0]), now


def test_a_cancelled_task_is_just_ended_for_5_minutes_then_not():
    store, now = _store()
    t = store.start("play spider man trailer on youtube", "autopilot")
    store.end(t, "cancelled", "handed_to_guide")
    assert store.just_ended()[0] is t and store.just_ended()[1] == "handed_to_guide"
    now[0] += 299
    assert store.just_ended() is not None
    now[0] += 2
    assert store.just_ended() is None and store.revive(t) is None


def test_a_done_task_is_never_just_ended():
    store, _ = _store()
    t = store.start("tidy my downloads", "files")
    store.end(t, "done")
    assert store.just_ended() is None


def test_revive_brings_it_back_with_its_own_scope():
    from backend.companion import tasks

    store, _ = _store()
    t = store.start("play spider man trailer on youtube", "autopilot")
    t.set_scope(tasks.Scope(rules=(), set_at=1.0))
    store.end(t, "cancelled", "handed_to_guide")
    assert store.revive(t) is t and t.state == "paused" and t.scope.set_at == 1.0
    assert store.resume(t) is t and store.active is t and store.just_ended() is None


def test_the_data_block_shows_the_just_ended_task():
    from backend.companion import intent_call

    store, _ = _store()
    t = store.start("play spider man trailer on youtube", "autopilot")
    store.end(t, "cancelled", "handed_to_guide")
    text, _ = intent_call.context_block(store, None)
    assert f'JUST ENDED: {t.id} "{t.title}", ended handed_to_guide' in text and "CURRENT TASK: none" in text


# -- F269 through the session (intent mode) ------------------------------------------------------------------------------
@pytest.fixture
def failing_env(monkeypatch, tmp_path, play_stub):  # PR D1: turn 1 is a play turn (a miss here)
    from companion_replay import Replay

    from backend import settings
    from backend.companion import intent_call, session
    from backend.companion.autopilot import turn as ap_turn

    async def fails(turn, host):  # the live case: handed to Guide on step 1, the turn ends without an answer
        turn.tinfo["outcome"] = "error"
    monkeypatch.setattr(ap_turn, "run", fails)
    seen = {"ctx": []}
    real = intent_call.context_block

    def spy(*a, **k):
        out = real(*a, **k)
        seen["ctx"].append(out[0])
        return out
    monkeypatch.setattr(intent_call, "context_block", spy)
    box = {"r": None}
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: box["r"])
    rp = Replay(monkeypatch, tmp_path)
    settings.save_raw({"autopilot_enabled": True})  # after Replay: it points the data folder at tmp_path

    def run(words, r):
        box["r"] = r
        return rp.run(None, words, 'say("ok")')
    return SimpleNamespace(run=run, seen=seen, session=session)


def _r(**d):
    return json.dumps({"look_again": False, **d})


@pytest.mark.intent_mode
def test_try_again_after_a_failed_task_continues_it(failing_env):
    e = failing_env
    e.run("play spider man trailer on youtube", _r(task="new", lane="autopilot", goal="play the trailer"))
    store = e.session.STATE.tasks
    failed = store.just_ended()[0]
    assert store.active is None and failed.state == "cancelled"
    r = e.run("try again", _r(task="continue", lane="autopilot", goal="play the trailer"))
    assert r.trace["resolver"]["rule"] == "intent:resume_ended" and store.active is failed
    assert f"JUST ENDED: {failed.id}" in e.seen["ctx"][-1]


@pytest.mark.intent_mode
def test_a_new_task_leaves_the_just_ended_one(failing_env):
    e = failing_env
    e.run("play spider man trailer on youtube", _r(task="new", lane="autopilot", goal="play the trailer"))
    failed = e.session.STATE.tasks.just_ended()[0]
    r = e.run("what's 15% of 840", _r(task="new", lane="answer", goal="maths", say="126."))
    assert r.trace["resolver"]["rule"] == "intent:new" and e.session.STATE.tasks.active is not failed
    assert failed.state == "cancelled"


@pytest.mark.intent_mode
def test_a_failed_intent_call_falls_back_to_the_rules_new_task(failing_env):
    e = failing_env
    e.run("play spider man trailer on youtube", _r(task="new", lane="autopilot", goal="play the trailer"))
    r = e.run("try again", "not json")
    assert r.trace["resolver"]["rule"] == "no_active" and r.trace["resolver"].get("stage") == "backup"


def test_rules_mode_is_unchanged(failing_env):
    e = failing_env
    e.run("play spider man trailer on youtube", None)
    r = e.run("try again", None)
    assert not r.trace["resolver"]["rule"].startswith("intent:")  # the word rules alone, as before
