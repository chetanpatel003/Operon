"""F120 step c: the next Guide ring from the plan on the user's own click, with no model call.

The fake model here fails the test if it is called (NEVER) except where a test says one call is expected. Offline
replays; the watch is the test's own stand-in, and the waits are shortened so no test sleeps for real."""

from __future__ import annotations

import pytest

from backend.companion import guide_advance, session
from companion_replay import Replay, acted_on, isolate_data_dir, reset_state

GOAL = "walk me through switching to dark mode with a purple accent"
ON = {"on_target": True, "x": 5, "y": 5}
OFF = {"on_target": False, "x": 5, "y": 5}
BOOM = 'say("the model was asked")'
DONE_REPLY = 'say("That is everything.")' + chr(10) + "done()"
STEP2_REPLY = "step(2, 2)" + chr(10) + 'say("Now pick purple.")'
SAME = {"step": "Click Dark", "name": "Dark", "expected_change": "value_changed"}
PURPLE = {"step": "Click Purple", "name": "Purple", "say": "Now pick purple."}  # step 2's own short line


class NeverCalled(AssertionError):
    pass


def _stop_the_steps_watch() -> None:
    from backend.companion import guide_check

    if session.STATE.guide is not None:
        guide_check.stop(session.STATE.guide)


@pytest.fixture
def replay(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)
    reset_state()
    monkeypatch.setattr(guide_advance, "CAP_S", 0.05)
    monkeypatch.setattr(guide_advance, "CAP_LONG_S", 0.1)
    monkeypatch.setattr(guide_advance, "LOADING_WAIT_S", 0.1)
    monkeypatch.setattr(session.HOST, "SETTLE_AFTER_CLICK_S", 0.0, raising=False)
    monkeypatch.setattr("backend.companion.session.CompanionHost.SETTLE_AFTER_CLICK_S", 0.0, raising=False)
    r = Replay(monkeypatch, tmp_path)
    yield r
    _stop_the_steps_watch()  # F221: reset_state() drops the walkthrough without stopping its watch thread
    reset_state()


@pytest.fixture
def watch(monkeypatch):
    """The step's watch: the test fires events into it."""
    box = {"cbs": []}

    def w(self, kinds, callback, element=None):
        box["cb"] = callback          # the latest step's
        box["cbs"].append(callback)   # every step's, in order
        return lambda: None

    monkeypatch.setattr(session.CompanionHost, "watch", w)
    return box


def _start(replay, snap, first_step=SAME, rest=(PURPLE,)):
    import json

    def first(p):
        c = next(c for c in replay.controls(snap) if c["name"] == "Dark" and c["kind"] == "button")
        steps = json.dumps([first_step, *rest])
        return "\n".join([f"plan({steps})", f"step(1, {1 + len(rest)})", 'say("Click Dark first.")',
                          f'target(#{c["id"]}, "Dark")'])

    r = replay.run(snap, GOAL, first)
    assert session.STATE.guide.plan[0] == first_step["step"] if isinstance(first_step, dict) else True
    return r


def _clicks(replay, snap, clicked=ON, text=None, reply=BOOM, took=True, **kw):
    """The click, on a screen that shows it took (took=False: the screen is as it was: nothing changed)."""
    shown = acted_on(snap, "Dark") if took else snap
    return replay.run(shown, text, reply, continue_guide=text is None, clicked=clicked, **kw)


def _says(r):
    return [e["text"] for e in r.of("line")]


# -- T1: the same screen, no model, no new look ----------------------------------------------------------------
def test_t1_a_click_that_leaves_the_screen_as_it_is_draws_the_next_ring_with_no_look_and_no_model(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    before = replay.captures
    r = _clicks(replay, snap)
    assert r.calls == []                              # the model was never asked
    assert replay.captures == before                  # and nothing was captured: the ring came from the kept screen
    assert r.first("step")["n"] == 2 and r.first("target")["label"] == "Purple"
    assert _says(r) == ["Now pick purple."]           # the plan's own short line
    g = session.STATE.guide
    assert g.current == 2 and g.target["label"] == "Purple" and g.target_fp["name"] == "Purple"
    gc = r.trace["guide_click"]
    assert gc["path"] == "instant" and gc["model_called"] is False and r.trace["find_path"] == "name"
    assert gc["detect_to_ring_ms"] is not None


def test_t1_the_kept_screen_is_geometry_and_controls_only(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    look = session.STATE.guide.look
    assert look.shot.b64 == "" and look.shot.full is None and look.controls


def test_done_pressed_takes_the_same_instant_path(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = _clicks(replay, snap, clicked=None)
    assert r.calls == [] and r.first("step")["n"] == 2 and r.trace["guide_click"]["path"] == "instant"


@pytest.mark.parametrize("words", ["continue", "next", "done", "Done.", "next step", "I'm done", "go on"])
def test_typed_or_spoken_continue_next_done_take_the_same_instant_path(replay, words):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(acted_on(snap, "Dark"), words, BOOM)
    assert r.calls == [] and r.first("step")["n"] == 2 and r.trace["guide_click"]["path"] == "instant"
    assert r.trace["path"] == "guide_continue"


@pytest.mark.parametrize("words", ["next, but first what does dark mode do?", "continue with the purple one please",
                                   "done with the whole thing", ""])
def test_longer_or_unclear_words_do_not_take_the_instant_path(replay, words):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(snap, words, 'say("Dark mode changes the colours.")') if words else None
    if r is not None:
        assert "guide_click" not in (r.trace or {})
    assert guide_advance.advance_words(words) is False


# -- T2: a step that changes the screen waits for the change, then draws, no model --------------------------------
def test_t2_a_screen_changing_step_waits_for_the_watch_then_draws_without_the_model(replay, watch):
    snap = replay.fixture("system-settings")
    _start(replay, snap, {"step": "Click Dark", "name": "Dark", "expected_change": "window_opened"})
    watch["cb"]({"kind": "window_opened", "window": {"hwnd": 1}})  # the change was seen
    before = replay.captures
    r = _clicks(replay, snap)
    assert r.calls == [] and replay.captures == before + 1       # one fresh look, no model
    assert r.first("step")["n"] == 2 and r.first("target")["label"] == "Purple"
    wait = next(s for s in r.trace["steps"] if s["cmd"] == "wait")
    assert wait["result"] == "event"
    assert r.trace["guide_click"]["path"] == "instant"


def test_t2_a_silent_watch_gives_up_waiting_and_looks_anyway(replay, watch):
    snap = replay.fixture("system-settings")
    _start(replay, snap, {"step": "Click Dark", "name": "Dark", "expected_change": "page_changed"})
    r = _clicks(replay, snap)  # nothing fired
    assert r.calls == [] and r.first("step")["n"] == 2
    assert next(s for s in r.trace["steps"] if s["cmd"] == "wait")["result"] == "cap"


def test_t2_with_nothing_watching_there_is_nothing_to_wait_for(replay, monkeypatch):
    monkeypatch.setattr(session.CompanionHost, "watch", lambda self, kinds, cb, element=None: None)
    snap = replay.fixture("system-settings")
    _start(replay, snap, {"step": "Click Dark", "name": "Dark", "expected_change": "page_changed"})
    r = _clicks(replay, snap)
    assert r.calls == [] and next(s for s in r.trace["steps"] if s["cmd"] == "wait")["result"] == "none"


# -- T3: a click outside the ring never advances ----------------------------------------------------------------
def test_t3_a_click_outside_the_ring_does_not_advance(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = _clicks(replay, snap, clicked=OFF, took=False)
    g = session.STATE.guide
    assert g.current == 1 and g.target["label"] == "Dark"
    assert r.calls == [] and r.first("step")["n"] == 1
    assert "guide_click" not in r.trace or r.trace["guide_click"]["path"] == "turn"
    assert _says(r)[0].startswith("That wasn't it.")


def test_t3_an_off_ring_click_after_the_step_was_done_another_way_keeps_todays_rule(replay):
    """Phase 6 (d), unchanged: the screen shows the step done (say, from the keyboard), so the walkthrough moves on.
    That is the check seeing the result, never the click advancing it: the instant path isn't used."""
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(acted_on(snap, "Dark"), None, STEP2_REPLY, continue_guide=True, clicked=OFF)
    assert r.trace["guide_click"]["path"] == "turn" and not any(s["cmd"] == "verify" for s in r.trace["steps"])
    assert next(s for s in r.trace["steps"] if s["cmd"] == "check").get("another_way") is True


@pytest.mark.parametrize("clicked", [{"scrolled": True}, {"away": True}])
def test_a_scroll_or_an_away_turn_is_not_instant(replay, clicked):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    from backend.companion import loop

    turn = loop.Turn.__new__(loop.Turn)
    turn.__dict__.update(present=False, do_it=False, continue_guide=True, sg=None, skill_script=None, clicked=clicked)
    assert guide_advance.plan_instant(turn, session.STATE.guide) is None


# -- T5: the model is the last resort, and then exactly one call ---------------------------------------------------
def test_t5_a_plan_that_is_used_up_asks_the_model_once(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap, {"step": "Click Dark", "name": "Dark", "expected_change": "value_changed"}, rest=())
    r = replay.run(acted_on(snap, "Dark"), None, DONE_REPLY, continue_guide=True, clicked=ON)
    assert len(r.calls) == 1
    assert "guide_click" not in r.trace or r.trace["guide_click"]["path"] == "turn"


def test_t5_a_next_step_that_names_nothing_on_screen_asks_the_model_once(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap, rest=("Click the Magenta swatch",))
    r = replay.run(acted_on(snap, "Dark"), None, 'say("I do not see it. Try the other swatches.")',
                   continue_guide=True, clicked=ON)
    assert len(r.calls) == 1 and r.trace["find_path"] == "model"
    assert r.trace["guide_click"]["model_called"] is True and r.trace["guide_click"]["path"] == "turn"


# -- step e: the model as the last resort says so in one line ------------------------------------------------------
def test_e_when_the_instant_path_finds_nothing_one_line_comes_before_the_model(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap, rest=("Click the Magenta swatch",))
    r = replay.run(acted_on(snap, "Dark"), None, 'say("I do not see it. Try the other swatches.")',
                   continue_guide=True, clicked=ON)
    said = _says(r)
    assert said.count(guide_advance.LOOK_AGAIN) == 1 and said[0] == guide_advance.LOOK_AGAIN
    assert said[-1] == "I do not see it. Try the other swatches." and len(r.calls) == 1


def test_e_a_click_that_draws_the_next_ring_never_says_it(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = _clicks(replay, snap)
    assert r.calls == [] and guide_advance.LOOK_AGAIN not in _says(r)


def test_e_a_plan_that_is_used_up_goes_to_the_model_without_it(replay):
    """No instant attempt was made, so there is nothing to look at again."""
    snap = replay.fixture("system-settings")
    _start(replay, snap, {"step": "Click Dark", "name": "Dark", "expected_change": "value_changed"}, rest=())
    r = replay.run(acted_on(snap, "Dark"), None, DONE_REPLY, continue_guide=True, clicked=ON)
    assert len(r.calls) == 1 and guide_advance.LOOK_AGAIN not in _says(r)


def test_e_with_the_switch_off_today_s_turn_runs_and_says_nothing_extra(replay, monkeypatch):
    monkeypatch.setattr(guide_advance, "INSTANT", False)
    snap = replay.fixture("system-settings")
    _start(replay, snap, rest=("Click the Magenta swatch",))
    r = replay.run(acted_on(snap, "Dark"), None, 'say("I do not see it. Try the other swatches.")',
                   continue_guide=True, clicked=ON)
    assert len(r.calls) == 1 and guide_advance.LOOK_AGAIN not in _says(r)


# -- the wait before the model: today's 0.45 s for a plain-sentence plan, the longer one only for the object form ------
def _waits(r):
    return [s for s in r.trace["steps"] if s["cmd"] == "wait"]


def _missing_next_step(replay, watch, monkeypatch, first_step):
    """A silent watch and a next step that names nothing on screen: the instant path finds nothing, and the model
    is next. CAP_S is 0.2 s and CAP_LONG_S 0.6 s here, so a retry is clearly longer than a single wait."""
    monkeypatch.setattr(guide_advance, "CAP_S", 0.2)
    monkeypatch.setattr(guide_advance, "CAP_LONG_S", 0.6)
    snap = replay.fixture("system-settings")
    _start(replay, snap, first_step, rest=("Click the Magenta swatch",))
    import time

    t0 = time.monotonic()
    r = replay.run(acted_on(snap, "Dark"), None, 'say("I do not see it. Try the other swatches.")',
                   continue_guide=True, clicked=ON)
    return r, time.monotonic() - t0


def test_a_plain_sentence_plan_waits_once_before_the_model_as_it_did_before(replay, watch, monkeypatch):
    r, took = _missing_next_step(replay, watch, monkeypatch, "Click Dark")
    assert len(r.calls) == 1 and r.trace["find_path"] == "model"
    assert [w["result"] for w in _waits(r)] == ["cap"]     # one wait, no second one
    assert took < 0.55                                      # today's short wait (0.2 s here), not the long one (0.6 s)
    assert guide_advance.LOOK_AGAIN in _says(r)


def test_an_object_plan_gets_the_longer_wait_once_before_the_model(replay, watch, monkeypatch):
    r, took = _missing_next_step(replay, watch, monkeypatch,
                                 {"step": "Click Dark", "name": "Dark", "expected_change": "window_opened"})
    assert len(r.calls) == 1 and r.trace["find_path"] == "model"
    assert [w["result"] for w in _waits(r)] == ["cap", "cap"]  # the second, longer look
    assert took >= 0.55                                         # 0.2 s, then up to 0.6 s in all
    assert guide_advance.LOOK_AGAIN in _says(r)


def test_the_plan_form_is_remembered_from_the_plan_not_from_what_the_loop_adds(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap, "Click Dark", rest=("Click Purple",))
    g = session.STATE.guide
    assert g.plan_structured is False and guide_advance.meta_for(g, 1) is not None  # the loop added a target, not a form
    _start(replay, snap, {"step": "Click Dark", "name": "Dark"}, rest=("Click Purple",))
    assert session.STATE.guide.plan_structured is True


# -- T6: an old plan (strings only) runs through the current path ---------------------------------------------------
def test_t6_an_old_string_plan_still_runs_and_never_takes_the_same_window_shortcut(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap, {"step": "Click Dark"}, rest=("Click Purple",))
    g = session.STATE.guide
    assert guide_advance.meta_for(g, 1).get("expected_change") is None  # nothing was promised
    before = replay.captures
    r = _clicks(replay, snap)
    assert r.calls == [] and r.first("step")["n"] == 2
    assert replay.captures == before + 1                # unknown: it looked, as it always did


# -- the switch -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("on", [True, False])
def test_the_switch_turns_the_instant_path_off_and_back_to_todays_full_turn(replay, monkeypatch, on):
    monkeypatch.setattr(guide_advance, "INSTANT", on)
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    before = replay.captures
    r = replay.run(acted_on(snap, "Dark"), None, STEP2_REPLY, continue_guide=True, clicked=ON)
    assert r.first("step")["n"] == 2
    if on:
        assert r.calls == [] and replay.captures == before and r.trace["guide_click"]["path"] == "instant"
    else:
        assert replay.captures == before + 1 and r.trace["guide_click"]["path"] == "turn"
        assert any(s["cmd"] == "check" for s in r.trace["steps"])  # today's blocking check ran


def test_the_typed_words_follow_the_switch_too(replay, monkeypatch):
    monkeypatch.setattr(guide_advance, "INSTANT", False)
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(snap, "next", 'step(2, 2)\nsay("Now pick purple.")')
    assert r.trace["guide_click"]["path"] == "turn"


# -- T8: "Do it for me" is not an advance -----------------------------------------------------------------------------
def test_t8_do_it_for_me_never_takes_the_instant_path(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    from backend.companion import loop

    turn = loop.Turn.__new__(loop.Turn)
    turn.__dict__.update(present=False, do_it=True, continue_guide=True, sg=None, skill_script=None, clicked=None)
    assert guide_advance.plan_instant(turn, session.STATE.guide) is None


# -- T4: the background check, by rule, with no model ------------------------------------------------------------------
FINDER = {"hwnd": 4242, "process": "Finder", "app": "Finder", "title": "Other window"}


def _verify(r):
    return next(s for s in r.trace["steps"] if s["cmd"] == "verify")


def test_t4_a_step_that_took_is_checked_in_silence(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(acted_on(snap, "Dark"), None, BOOM, continue_guide=True, clicked=ON)  # the screen shows it took
    assert r.calls == [] and _verify(r)["result"] == "matched"
    assert session.STATE.guide.current == 2 and [e["n"] for e in r.of("step")] == [2]
    assert r.trace["guide_click"]["verify_ms"] is not None and r.trace["guide_click"]["path"] == "instant"


def test_t4_still_loading_waits_then_matches_and_stays_on_the_next_step(replay, watch, monkeypatch):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    real = guide_advance._until

    async def until(cond, cap):  # the change arrives while it waits
        watch["cbs"][0]({"kind": "value_changed"})  # the step the user did
        return await real(cond, cap)

    monkeypatch.setattr(guide_advance, "_until", until)
    r = _clicks(replay, snap, took=False)  # the first look shows nothing yet
    assert r.calls == [] and _verify(r)["result"] == "matched"
    assert session.STATE.guide.current == 2 and [e["n"] for e in r.of("step")] == [2]


def test_t4_the_same_screen_keeps_the_ring_and_says_try_again(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = _clicks(replay, snap, took=False)  # nothing ever changes
    assert r.calls == [] and _verify(r)["result"] == "retry"
    g = session.STATE.guide
    assert g.current == 1 and g.target["label"] == "Dark" and g.target_fp["name"] == "Dark"
    assert [e["n"] for e in r.of("step")] == [2, 1]                  # the next ring, then back to this one
    assert _says(r)[-1] == "That didn't seem to work. Try again. Click Dark."
    assert r.of("target")[-1]["label"] == "Dark"
    assert r.trace["guide_click"]["path"] == "turn" and r.trace["find_path"] == "fingerprint"


def test_f223_a_step_that_keeps_coming_back_after_instant_clicks_is_handed_to_the_user(replay):
    """F223: the click that changes nothing, twice in a row, hands the step to the user, as on the full path. The
    instant draw of step n+1 used to reset g.repeats and revert() didn't give it back, so the count never got past
    1 and the same ring came back for ever (the fi-search replay in test_guide_stop_at_goal hung on it). The clicks
    are capped here so a repeat of the bug fails this test instead of hanging it."""
    from backend.companion import loop

    snap = replay.fixture("system-settings")
    _start(replay, snap)
    handed_at = None
    for click in range(1, loop.STEP_REPEATS_HANDOFF + 3):
        r = _clicks(replay, snap, took=False)  # nothing ever changes
        assert r.calls == []                    # no model, all along
        if session.STATE.guide is None:
            handed_at = click
            break
    assert handed_at == loop.STEP_REPEATS_HANDOFF, f"handed over at click {handed_at}"
    assert any(st.get("cmd") == "step" and st.get("result") == "handed_off" for st in r.trace["steps"])


def _watch_threads() -> int:
    import threading

    return sum(1 for t in threading.enumerate() if t.name == "oculiz-watch" and t.is_alive())


def _settles_at(n: int, seconds: float = 3.0) -> int:
    """The number of live step watches once a stopped one has had a moment to leave (stop() only sets its event)."""
    import time

    end = time.monotonic() + seconds
    while _watch_threads() != n and time.monotonic() < end:
        time.sleep(0.02)
    return _watch_threads()


def test_f221_an_instant_click_leaves_only_the_new_steps_watch_and_the_end_stops_it(replay):
    """F221: the real watch (platform/watch.py) of the step just done is stopped when the click is checked, and the
    next ring has its own: one watch per walkthrough at any time, none after it ends. Counted against what was
    already running, so a leftover from another test doesn't matter."""
    base = _watch_threads()
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    assert _settles_at(base + 1) == base + 1          # step 1's watch
    r = _clicks(replay, snap, took=True)              # one instant click that took: step 2's ring, step 1's check
    assert r.calls == [] and session.STATE.guide.current == 2
    assert _settles_at(base + 1) == base + 1          # the step just done was stopped; the new step has one
    session.STATE.end_guide("cancelled", "test")
    assert _settles_at(base) == base                  # the walkthrough ended: nothing left running


def test_t4_a_different_app_in_front_pauses_and_offers_carry_on_or_go_back(replay, monkeypatch):
    from backend.companion import act

    shown = []
    real = act.CONFIRMS.open

    def open_(answers=act.ANSWERS):
        cid, fut = real(answers)
        if answers == act.AWAY_ANSWERS:
            shown.append(cid)
            import asyncio

            asyncio.get_running_loop().call_later(0.01, act.CONFIRMS.answer, cid, "go_back")
        return cid, fut

    monkeypatch.setattr(act.CONFIRMS, "open", open_)
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    monkeypatch.setattr(session.CompanionHost, "front_window", lambda self: dict(FINDER))
    r = _clicks(replay, snap, took=False)
    assert r.calls == [] and _verify(r)["result"] == "away" and len(shown) == 1
    card = r.first("confirm")
    assert card["kind"] == "away" and [c["answer"] for c in card["choices"]] == ["carry_on", "go_back"]
    assert session.STATE.guide.current == 1                          # still on the step, waiting for them


def test_t4_a_step_that_expects_no_change_is_not_checked(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap, {"step": "Click Dark", "name": "Dark", "expected_change": "none"})
    r = _clicks(replay, snap)
    assert r.calls == [] and _verify(r)["result"] == "skipped" and r.trace["guide_click"]["verify_ms"] is None
    assert session.STATE.guide.current == 2


def test_t4_a_check_that_takes_too_long_says_nothing_and_trusts_the_ring(replay, monkeypatch):
    import time

    monkeypatch.setattr(guide_advance, "VERIFY_S", 0.05)
    real_look = session.CompanionHost.look

    def slow(self, prep):
        time.sleep(0.3)  # the look takes longer than the check may
        return real_look(self, prep)

    snap = replay.fixture("system-settings")
    _start(replay, snap)
    monkeypatch.setattr(session.CompanionHost, "look", slow)
    r = _clicks(replay, snap, took=False)
    assert r.calls == [] and _verify(r)["result"] == "matched" and session.STATE.guide.current == 2
