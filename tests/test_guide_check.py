"""Phase 6 (c), F24: every Guide step is checked before moving on. A click
(or Done) that changed nothing brings the same step back, found by
fingerprint with no model call, "That didn't seem to take."; a step that
took moves on; a control that was already selected never counts as failed;
a window the watch saw opening counts as done. Offline replays."""

from __future__ import annotations

import pytest

from backend.companion import guide_advance, guide_check, session
from companion_replay import Replay, acted_on, isolate_data_dir, reset_state

GOAL = "walk me through switching to dark mode"
NEVER = 'say("the model was asked")'
ON = {"on_target": True}


@pytest.fixture
def replay(monkeypatch, tmp_path):
    # F120: these test the full-turn check, the path the click takes with the instant switch off (and for any click
    # that isn't instant). The instant path's own background check is tests/test_guide_instant_advance.py.
    monkeypatch.setattr(guide_advance, "INSTANT", False)
    isolate_data_dir(monkeypatch, tmp_path)
    reset_state()
    r = Replay(monkeypatch, tmp_path)
    yield r
    reset_state()


def _start(replay, snap, name="Dark", plan=("Click Dark", "Pick an accent colour")):
    def first(p):
        c = next(x for x in replay.controls(snap) if x["name"] == name)
        return "\n".join([f"plan({list(plan)!r})".replace("'", '"'), f"step(1, {len(plan)})",
                          f'say("Click {name}.")', f'target(#{c["id"]}, "{name}")'])

    replay.run(snap, GOAL, first)
    assert session.STATE.guide.step_check is not None  # a look kept and a watch started


def _check(r) -> dict:
    return next(s for s in r.trace["steps"] if s["cmd"] == "check")


def test_a_click_that_changed_nothing_brings_the_step_back_without_a_model_call(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked=ON)
    assert r.calls == []
    c = _check(r)
    assert (c["result"], c["reason"]) == ("failed", "no_change")
    assert r.trace["find_path"] == "fingerprint"
    assert r.first("step")["n"] == 1
    assert [e["text"] for e in r.of("line")] == ["That didn't seem to take. Click Dark."]


def test_done_pressed_with_nothing_changed_is_checked_too(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked=None)
    assert r.calls == [] and _check(r)["result"] == "failed"


def test_a_step_that_took_moves_on(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(acted_on(snap, "Dark"), None, 'step(2, 2)\nsay("Now the accent.")', continue_guide=True,
                   clicked=ON)
    assert len(r.calls) == 1 and _check(r)["result"] == "done" and _check(r)["reason"] == "state"
    assert r.first("step")["n"] == 2


def test_an_already_selected_control_is_never_failed(replay):
    snap = replay.fixture("system-settings")
    _start(replay, acted_on(snap, "Dark"))  # Dark was already selected when it was shown
    r = replay.run(acted_on(snap, "Dark"), None, 'step(2, 2)\nsay("Now the accent.")', continue_guide=True,
                   clicked=ON)
    c = _check(r)
    assert (c["result"], c["reason"]) == ("unsure", "already_selected") and len(r.calls) == 1


def test_a_window_the_watch_saw_open_counts_as_done(replay, monkeypatch):
    seen = []

    def watch(self, kinds, callback, element=None):
        seen.append((tuple(kinds), callback))
        return lambda: None

    monkeypatch.setattr(session.CompanionHost, "watch", watch)
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    (kinds, callback), = seen
    assert set(kinds) == {"window_opened", "focus_changed", "value_changed"}
    callback({"kind": "window_opened", "window": {"hwnd": 1}})
    r = replay.run(snap, None, 'step(2, 2)\nsay("Now the accent.")', continue_guide=True, clicked=ON)
    assert _check(r)["reason"] == "watch:window_opened" and len(r.calls) == 1


def test_a_step_that_never_takes_goes_to_the_user(replay):
    """F24's limit still holds: the same step twice in a row is handed over."""
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    replay.run(snap, None, NEVER, continue_guide=True, clicked=ON)
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked=ON)
    assert r.calls == [] and r.first("wait_user")["handoff"] is True
    assert session.STATE.guide is None


def test_the_watch_stops_when_the_walkthrough_ends(replay, monkeypatch):
    stopped = []
    monkeypatch.setattr(session.CompanionHost, "watch",
                        lambda self, kinds, cb, element=None: (lambda: stopped.append(1)))
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    session.STATE.end_guide("cancelled", "test")
    assert stopped == [1]


def test_a_click_off_the_target_is_not_judged(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked={"on_target": False, "x": 5, "y": 5})
    assert not any(s["cmd"] == "check" for s in r.trace["steps"])
    assert guide_check.NOT_TAKEN not in " ".join(e["text"] for e in r.of("line"))
