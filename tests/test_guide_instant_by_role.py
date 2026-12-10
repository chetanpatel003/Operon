"""F120b: the model may leave expected_change out of a plan step. When the step's control is a toggle, a radio button
or a checkbox, the click changes that control's value and nothing else, so the instant path treats the step as a
same-window step anyway (guide_advance.derive_expected / value_control). A plain button stays unknown, as before.

Offline replays on the recorded System Settings screen, with the "Dark" control given each role; the fake model
fails the test if it is asked. No credits."""

from __future__ import annotations

import copy
import json

import pytest

from backend.companion import guide_advance, loop, session
from companion_replay import Replay, acted_on, isolate_data_dir, reset_state

GOAL = "walk me through switching to dark mode with a purple accent"
ON = {"on_target": True, "x": 5, "y": 5}
BOOM = 'say("the model was asked")'
NO_CHANGE = {"step": "Click Dark", "name": "Dark"}                          # the model left expected_change out
PURPLE = {"step": "Click Purple", "name": "Purple", "say": "Now pick purple."}

# The roles as the platforms report them: Windows UI Automation and macOS both say "checkbox" and "radio"; a
# Windows 11 toggle switch is a button with the Toggle pattern (state "on" while on); a macOS switch is a checkbox.
ROLES = {
    "toggle": ("button", ["on"]),
    "radio": ("radio", []),
    "checkbox": ("checkbox", []),
}


@pytest.fixture
def replay(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)
    reset_state()
    monkeypatch.setattr(guide_advance, "CAP_S", 0.05)
    monkeypatch.setattr(guide_advance, "CAP_LONG_S", 0.1)
    monkeypatch.setattr(guide_advance, "LOADING_WAIT_S", 0.1)
    monkeypatch.setattr("backend.companion.session.CompanionHost.SETTLE_AFTER_CLICK_S", 0.0, raising=False)
    r = Replay(monkeypatch, tmp_path)
    yield r
    from backend.companion import guide_check

    if session.STATE.guide is not None:
        guide_check.stop(session.STATE.guide)  # F221: reset_state() drops the walkthrough without stopping its watch
    reset_state()


def _with_role(snap: dict, name: str, kind: str, state: list[str]) -> dict:
    out = copy.deepcopy(snap)
    for answers in (out.get("elements") or {}).values():
        for c in answers[-1]:
            if c.get("name") == name:
                c["kind"] = kind
                if state:
                    c["state"] = list(state)
                else:
                    c.pop("state", None)
    return out


def _start(replay, snap, kind, rest=(PURPLE,)):
    def first(p):
        c = next(c for c in replay.controls(snap) if c["name"] == "Dark" and c["kind"] == kind)
        steps = json.dumps([NO_CHANGE, *rest])
        return "\n".join([f"plan({steps})", f"step(1, {1 + len(rest)})", 'say("Click Dark first.")',
                          f'target(#{c["id"]}, "Dark")'])

    return replay.run(snap, GOAL, first)


def _verify(r):
    return next(s for s in r.trace["steps"] if s["cmd"] == "verify")


@pytest.mark.parametrize("role", sorted(ROLES))
def test_a_value_control_without_expected_change_takes_the_same_window_path(replay, role):
    kind, state = ROLES[role]
    snap = _with_role(replay.fixture("system-settings"), "Dark", kind, state)
    _start(replay, snap, kind)
    g = session.STATE.guide
    assert guide_advance.meta_for(g, 1).get("expected_change") == "value_changed"  # inferred from the role
    before = replay.captures
    r = replay.run(acted_on(snap, "Dark"), None, BOOM, continue_guide=True, clicked=ON)
    assert r.calls == []                                   # no model
    assert replay.captures == before                       # no new look: the ring came from the kept screen
    assert r.first("step")["n"] == 2 and r.first("target")["label"] == "Purple"
    gc = r.trace["guide_click"]
    assert gc["path"] == "instant" and gc["model_called"] is False


def test_a_plain_button_without_expected_change_is_unchanged(replay):
    snap = _with_role(replay.fixture("system-settings"), "Dark", "button", [])
    _start(replay, snap, "button")
    g = session.STATE.guide
    assert guide_advance.meta_for(g, 1).get("expected_change") is None        # nothing assumed for a button
    before = replay.captures
    r = replay.run(acted_on(snap, "Dark"), None, BOOM, continue_guide=True, clicked=ON)
    assert r.calls == [] and r.first("step")["n"] == 2
    assert replay.captures == before + 1                   # it waited and looked, as it did before F120b


def test_value_control_reads_the_role_and_the_windows_toggle_state():
    assert guide_advance.value_control({"kind": "checkbox"}) and guide_advance.value_control({"kind": "radio"})
    assert guide_advance.value_control({"kind": "button", "state": ["on"]})   # a Windows toggle switch, on
    assert not guide_advance.value_control({"kind": "button"})                # a button, or a switch that is off
    assert not guide_advance.value_control({"kind": "button", "state": ["selected"]})
    assert not guide_advance.value_control(None)


def test_a_toggle_whose_next_ring_is_in_another_window_retries_then_hands_over_and_never_loops(replay):
    """The toggle step is taken as same-window, and step 2's control ("Group") is in another window, so it is not on
    the kept screen and the ring can't be drawn from it. The click changes nothing: the step's check says it didn't
    take, the same step comes back once, and the next click that changes nothing hands the step to the user (F223),
    with no model call at any point. Clicks are capped, so a loop fails this test instead of hanging it."""
    kind, state = ROLES["toggle"]
    snap = _with_role(replay.fixture("system-settings"), "Dark", kind, state)
    other = {"step": "Click Group", "name": "Group"}
    _start(replay, snap, kind, rest=(other,))
    assert guide_advance.meta_for(session.STATE.guide, 1).get("expected_change") == "value_changed"

    r = replay.run(snap, None, BOOM, continue_guide=True, clicked=ON)       # nothing changed
    assert r.calls == []                                                    # no model
    g = session.STATE.guide
    assert g.current == 1 and g.target["label"] == "Dark"                   # the same step, again
    retries = [e["text"] for e in r.of("line") if "didn't seem to" in e["text"]]
    assert len(retries) == 1 and retries[0].endswith("Click Dark.")         # said once
    assert any(st["cmd"] in ("check", "verify") and st.get("result") in ("failed", "retry") for st in r.trace["steps"])
    assert r.trace["guide_click"]["model_called"] is False

    handed_at = None
    for click in range(2, loop.STEP_REPEATS_HANDOFF + 3):
        r = replay.run(snap, None, BOOM, continue_guide=True, clicked=ON)
        assert r.calls == []
        if session.STATE.guide is None:
            handed_at = click
            break
    assert handed_at == loop.STEP_REPEATS_HANDOFF, f"handed over at click {handed_at}"
    assert any(st.get("cmd") == "step" and st.get("result") == "handed_off" for st in r.trace["steps"])
