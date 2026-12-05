"""Phase 5, step (g): every escalation is a step entry on the task (source
screen or model, as fits) and an item in the trace's "escalation" list,
with no screen text. Offline."""

from __future__ import annotations

import json

import pytest

from backend.companion import escalate, session
from test_companion_act import NEXT, Overlay, _start_walkthrough, replay  # noqa: F401 (fixture)
from test_escalate_ask import OFF, Card
from test_escalate_offer import Offer
from test_escalate_ways import World, run
from test_sensitive import C, _with


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.03))


def _entries(kind=None):
    g = session.STATE.guide
    out = [e for e in g.rec.entries if e.kind == "step" and e.ref.get("kind") in escalate.KINDS]
    return [e for e in out if kind is None or e.ref["kind"] == kind]


def _no_screen_text(blob, snap_names):
    text = json.dumps(blob)
    return [n for n in snap_names if n and len(n) > 3 and n in text]


def _names(snap):
    return {c.get("name") or "" for a in snap["elements"].values() for s in a for c in s}


def test_a_retry_is_in_the_trace_with_its_way():
    from test_escalate_ways import DARK

    w = World(DARK, works={"click"})
    out, turn = run(w)
    assert turn.tr.rec["escalation"] == [{"kind": "retry", "reason": "no_change", "way": "click"}]


def test_a_hand_off_is_a_task_entry_from_the_screen_and_a_trace_item(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "failed")
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    assert r.trace["escalation"] == [{"kind": "handoff", "reason": "not_attempted", "n": 1}]
    [e] = _entries("handoff")
    assert e.source == "screen" and e.by == "guide" and dict(e.ref) == r.trace["escalation"][0]
    assert e.text == "Escalation: handed the step to the user (not_attempted)"
    assert not _no_screen_text([r.trace["escalation"], e.to_dict()], _names(snap))


def test_a_target_the_model_drew_is_recorded_as_from_the_model(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    session.STATE.guide.target = dict(session.STATE.guide.target, snapped=False)
    Overlay(monkeypatch, "ok")
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    assert r.trace["escalation"][0]["reason"] == "not_snapped" and _entries("handoff")[0].source == "model"


def test_a_sign_in_screen_is_recorded_without_its_text(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "ok")
    signin = _with(snap, C("text", "Sign in to Contoso Payroll", 40, 40),
                   C("edit", "Password", 40, 80, 200, 24, password=True))
    r = replay.run(signin, None, NEXT, continue_guide=True, do_it=True)
    assert r.trace["escalation"] == [{"kind": "sensitive", "reason": "sign_in", "n": 1}]
    assert _entries("sensitive")[0].source == "screen"
    assert "Contoso" not in json.dumps(r.trace) and "Contoso" not in json.dumps([e.to_dict() for e in _entries()])


def test_the_stuck_card_and_the_offer_are_recorded_with_their_answers(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "failed")
    replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    Card(monkeypatch, "dismiss")
    Offer(monkeypatch, "no")
    r = replay.run(snap, None, NEXT, continue_guide=True, clicked=OFF)
    assert r.trace["escalation"] == [{"kind": "stuck", "reason": "off_target", "answer": "dismiss"},
                                     {"kind": "offer", "reason": "handovers", "answer": "no", "n": 2}]
    assert [e.ref["kind"] for e in _entries()] == ["handoff", "stuck", "offer"]
    assert {e.source for e in _entries()} == {"screen", "model"}
    assert not _no_screen_text([r.trace["escalation"], [e.to_dict() for e in _entries()]], _names(snap))


def test_only_codes_reach_a_record():
    from types import SimpleNamespace

    from backend.companion import trace

    turn = SimpleNamespace(tr=trace.Trace("t", "type", False), task=None)
    item = escalate.record(turn, SimpleNamespace(state=SimpleNamespace(guide=None)), "retry", "no_change", "screen",
                           way="press", text="Pay £400 to Bob", label="Send", n=2)
    assert item == {"kind": "retry", "reason": "no_change", "way": "press", "n": 2}
    with pytest.raises(ValueError):
        escalate.record(turn, None, "something", "x", "screen")
