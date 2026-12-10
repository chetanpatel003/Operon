"""F120: every Guide turn after a click records how long the click took to get its next ring."""

from __future__ import annotations

import time

import guide_click_timing as T
import guide_eval as G
from backend.companion import session, trace

# What the helper patches, as they are before any test runs (F220).
ORIGINALS = (session.run_turn, G.Sim.turn, G.Sim._install_brain)

FIELDS = {"path", "click_to_detect_ms", "detect_to_ring_ms", "verify_ms", "model_called", "click_to_ring_ms"}


def test_the_five_timings_are_filled_in_as_a_click_turn_goes():
    tr = trace.Trace("r1", "companion", False)
    tr.start_click_timing({"x": 1, "y": 2, "on_target": True, "detect_ms": 3.4, "sent_at": time.time() * 1000 - 40})
    tr.click_timing(verify_ms=120, model_called=True)
    tr.ring_drawn()
    g = tr.rec["guide_click"]
    assert set(g) == FIELDS
    assert g["click_to_detect_ms"] == 3 and g["verify_ms"] == 120 and g["model_called"] is True
    assert 35 <= g["detect_to_ring_ms"] <= 400 and g["click_to_ring_ms"] == g["detect_to_ring_ms"] + 3
    tr.ring_drawn()  # the first ring only
    assert tr.rec["guide_click"] == g


def test_a_turn_with_no_click_records_nothing():
    tr = trace.Trace("r2", "companion", False)
    tr.click_timing(model_called=True)
    tr.ring_drawn()
    assert "guide_click" not in tr.rec


def test_a_replayed_click_turn_carries_the_timings(monkeypatch):
    T.ROWS.clear()
    T._install(0.0, monkeypatch)  # undone when this test ends (F220)
    runs = G.run_tasks("replay", ids=["ss-dark-red"])
    assert [r.status for r in runs] == ["ok"]
    rows = [r for r in T.ROWS if r["task"] == "ss-dark-red"]
    assert rows, "the task has click turns"
    for r in rows:
        g = r["trace"]
        assert set(g) == FIELDS and g["path"] in ("turn", "instant")
        assert g["model_called"] is r["model_called"]
        if r["first_target_ms"] is None:  # the last click: nothing to ring next
            assert g["detect_to_ring_ms"] is None and g["click_to_ring_ms"] is None
        else:
            assert g["click_to_ring_ms"] >= g["detect_to_ring_ms"] >= 0
    assert any(r["first_target_ms"] is not None for r in rows)


def test_the_helper_leaves_nothing_patched_after_the_test_that_used_it():
    """F220: guide_click_timing._install used to assign session.run_turn, Sim.turn and Sim._install_brain for good
    (monkeypatch.undo() restored nothing), so every later test in the run went through the click-timing wrappers. This
    runs right after the replay test above, which calls _install: the three must be the originals again."""
    assert session.run_turn is ORIGINALS[0]
    assert G.Sim.turn is ORIGINALS[1]
    assert G.Sim._install_brain is ORIGINALS[2]
