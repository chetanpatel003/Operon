"""Phase 5, step (f): after 2 handovers in one task, offer once: "Want me to
just guide you through the rest?" Yes: the rest are walkthrough steps (no
"Do it for me" auto-run). No: carry on as before. Offline replays."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.companion import act, escalate, loop, session
from companion_replay import reset_state
from test_companion_act import NEXT, Overlay, _start_walkthrough, replay  # noqa: F401 (fixture)
from test_escalate_guide import SKILL

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.03))
    yield
    reset_state()  # F221: the last test's walkthrough, and its watch


class Offer:
    """Answers the Guide-mode offer card the way the test says, and counts it."""

    def __init__(self, monkeypatch, answer):
        self.answer, self.shown = answer, []
        real = act.CONFIRMS.open

        def open_(answers=act.ANSWERS):
            cid, fut = real(answers)
            if answers == act.OFFER_ANSWERS:
                self.shown.append(cid)
                if self.answer is not None:
                    asyncio.get_running_loop().call_later(0.01, act.CONFIRMS.answer, cid, self.answer)
            return cid, fut

        monkeypatch.setattr(act.CONFIRMS, "open", open_)


def _hand_over(replay, snap):
    return replay.run(snap, None, NEXT, continue_guide=True, do_it=True)


def test_one_handover_offers_nothing(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "failed")
    offer = Offer(monkeypatch, "yes")
    r = _hand_over(replay, snap)
    assert session.STATE.guide.handovers == 1 and not offer.shown and not r.of("guide_only")


def test_the_second_handover_offers_guide_mode_and_yes_turns_it_on(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "failed")
    offer = Offer(monkeypatch, "yes")
    _hand_over(replay, snap)
    r = _hand_over(replay, snap)
    assert len(offer.shown) == 1
    ev = r.first("confirm")
    assert ev["kind"] == "offer" and ev["summary"] == loop.OFFER_GUIDE == "Want me to just guide you through the rest?"
    assert [c["label"] for c in ev["choices"]] == ["Yes", "No"]
    g = session.STATE.guide
    assert g.guide_only and not g.skill_auto and r.first("guide_only") == {"type": "guide_only"}
    step = next(s for s in r.trace["steps"] if s["cmd"] == "offer_guide")
    assert step["answer"] == "yes" and step["args"] == {"handovers": 2}


@pytest.mark.parametrize("answer", ["no", "dismiss", None])  # No, Esc, no answer in time
def test_no_carries_on_and_it_is_never_offered_again(replay, monkeypatch, answer):
    monkeypatch.setattr(act, "CONFIRM_TIMEOUT_S", 0.2)
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "failed")
    offer = Offer(monkeypatch, answer)
    _hand_over(replay, snap)
    r = _hand_over(replay, snap)
    g = session.STATE.guide
    assert len(offer.shown) == 1 and not g.guide_only and not r.of("guide_only")
    assert r.of("end")[-1]["guiding"] is True and g.target is not None  # the step is still the user's
    _hand_over(replay, snap)
    assert len(offer.shown) == 1 and session.STATE.guide.handovers == 3  # once per task


@pytest.mark.usefixtures("skills_on")
def test_yes_stops_a_skills_auto_run(replay, monkeypatch):
    from backend import skills as skills_mod

    monkeypatch.setattr(skills_mod, "find", lambda name: SKILL)
    snap = replay.fixture("browser-form")
    first = replay.run(snap, "do my fill my email skill for me", 'say("never asked")')
    assert first.first("skill")["auto"] is True
    Overlay(monkeypatch, "failed")
    Offer(monkeypatch, "yes")
    replay.run(snap, None, 'say("never asked")', continue_guide=True, do_it=True)
    r = replay.run(snap, None, 'say("never asked")', continue_guide=True, do_it=True)
    g = session.STATE.guide
    assert r.first("guide_only") and g.guide_only and g.skill_auto is False
    ev = r.first("input_unsure")
    assert ev["resume_auto"] is True  # emitted before the offer; the overlay's guide_only turns auto off after it


def test_a_new_task_starts_without_the_offer_used_up(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "failed")
    Offer(monkeypatch, "no")
    _hand_over(replay, snap)
    _hand_over(replay, snap)
    assert session.STATE.guide.offered_guide_only
    old = session.STATE.guide
    session.STATE.end_guide("done", "finished")
    _start_walkthrough(replay, snap)  # a new walkthrough: its own task
    g = session.STATE.guide
    assert g is not old and g.handovers == 0 and not g.offered_guide_only and not g.guide_only


def test_a_spoken_answer_to_the_offer():
    async def go(words):
        from backend.companion import intent

        cid, fut = act.CONFIRMS.open(act.OFFER_ANSWERS)
        said = [act.CONFIRMS.voice_offer(cid, intent.yes_no(w)) for w in words]
        await asyncio.sleep(0)
        return said, fut.result()

    assert asyncio.run(go(["yes"])) == (["yes"], "yes")
    assert asyncio.run(go(["no"])) == (["no"], "no")
    assert asyncio.run(go(["hmm", "what"])) == (["again", "dismiss"], "dismiss")  # unclear never turns it on


NODE = r"""
const card = require(process.argv[2]);
function el(tag) {
  return { tag, children: [], listeners: {}, _text: "", attrs: {},
    appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(k, f) { this.listeners[k] = f; },
    set textContent(v) { this._text = String(v); }, get textContent() { return this._text; } };
}
const said = [];
const c = card.build({ createElement: el }, JSON.parse(process.argv[3]), { answer(a) { said.push(a); } });
const row = c.el.children[c.el.children.length - 1];
row.children.forEach((b) => b.listeners.click({}));
console.log(JSON.stringify({ labels: row.children.map((b) => b._text), said,
  enter: card.keyAnswer("Enter", "offer"), esc: card.keyAnswer("Escape", "offer") }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_offer_card_has_yes_and_no_enter_is_yes_esc_is_no(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    ev = {"id": "o1", "kind": "offer", "summary": loop.OFFER_GUIDE, "choices": loop.OFFER_CHOICES}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got == {"labels": ["Yes", "No"], "said": ["yes", "no"], "enter": "yes", "esc": "no"}


def test_the_overlay_hides_do_it_for_me_in_guide_mode():
    js = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert "!guide.noDoit && !guideOnly" in js
    body = js[js.index('case "guide_only":'):js.index('case "guide_end":')]
    assert "guideOnly = true" in body and "skillRun.auto = false" in body
