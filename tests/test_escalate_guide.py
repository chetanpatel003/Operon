"""Phase 5, step (c): a step no way could do goes to Guide. The control
stays ringed, Oculiz says "I couldn't do this one. Click here and I'll
carry on.", the user's click is checked the usual way, and the task
resumes at the next step (a skill's auto-run too). Offline replays."""

from __future__ import annotations

import pytest

from backend.companion import loop, session
from test_companion_act import NEXT, Overlay, _email_on_screen, _start_walkthrough, replay  # noqa: F401 (fixture)

SKILL = {"id": "email", "title": "Fill my email", "steps": [
    {"n": 1, "say": "Click the email box", "action": "click", "value": "",
     "target": {"name": "Email", "kind": "edit"}, "window": {"process": "Safari", "title": "Oculiz test form"}},
    {"n": 2, "say": "Press Submit", "action": "click", "value": "",
     "target": {"name": "Submit", "kind": "button"}, "window": {"process": "Safari", "title": "Oculiz test form"}}]}


def _clicked_on(snap) -> dict:
    x, y, w, h = _email_on_screen(snap)
    return {"on_target": True, "x": x + w / 2, "y": y + h / 2}


def test_a_step_no_way_could_do_is_handed_to_guide_then_resumes_at_the_next_step(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    overlay = Overlay(monkeypatch, "failed")  # the click can't be made; no other way works on a recording
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)

    assert r.first("input_unsure")["handoff"] == "guide" and len(overlay.asked) == 1
    assert r.of("line")[-1]["text"] == loop.HANDOFF_STEP == "I couldn't do this one. Click here and I'll carry on."
    g = session.STATE.guide
    assert g is not None and g.target is not None and g.handovers == 1  # the step stays ringed
    assert r.of("end")[-1]["guiding"] is True and not r.calls

    # The user clicks it: Guide's usual check, then the next step.
    nxt = replay.run(snap, None, NEXT, continue_guide=True, clicked=_clicked_on(snap))
    assert nxt.first("step")["n"] == 2 and len(nxt.calls) == 1
    assert "The user just clicked the target" in nxt.calls[0]["messages"][-1]["content"]


@pytest.mark.usefixtures("skills_on")
def test_a_skill_hand_off_keeps_auto_run_for_the_next_step(replay, monkeypatch):
    from backend import skills as skills_mod

    monkeypatch.setattr(skills_mod, "find", lambda name: SKILL)
    snap = replay.fixture("browser-form")
    first = replay.run(snap, "do my fill my email skill for me", 'say("never asked")')
    assert first.first("skill")["auto"] is True
    Overlay(monkeypatch, "failed")
    r = replay.run(snap, None, 'say("never asked")', continue_guide=True, do_it=True)

    ev = r.first("input_unsure")
    assert ev["handoff"] == "guide" and ev["resume_auto"] is True  # the overlay pauses this step only
    g = session.STATE.guide
    assert g.skill_i == 0 and g.handovers == 1 and g.handed_step == 0

    nxt = replay.run(snap, None, 'say("never asked")', continue_guide=True, clicked=_clicked_on(snap))
    g = session.STATE.guide
    assert g is not None and g.skill_i == 1 and g.skill_auto  # step 2, still auto
    assert nxt.first("target")["label"] == "Submit" and nxt.first("target")["snapped"]  # auto presses it next


def test_the_f23_hand_off_counts_too(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    session.STATE.guide.target = dict(session.STATE.guide.target, snapped=False)
    Overlay(monkeypatch, "ok")
    replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    assert session.STATE.guide.handovers == 1


def test_the_overlay_pauses_auto_run_for_the_handed_step_only():
    """companion.js: resume_auto pauses one auto press; without it auto-run stops."""
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert "if (ev.resume_auto) skillRun.pauseOnce = true;" in js
    assert "skillRun.pauseOnce = false; // this step is the user's" in js
    assert 'retrying: () => "Trying another way…"' in js


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    from backend.companion import escalate

    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.03))
