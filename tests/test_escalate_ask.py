"""Phase 5, step (d): when the hand-off fails, ask. "I'm stuck on <step>:
<reason>" with I did it / Skip / Stop, through the confirm mechanism (card
id, Enter/Esc, voice). I did it: check once, then resume. Skip: the step is
marked skipped and the task goes on. Stop: the task ends as cancelled. Esc
or no answer: the step stays with the user. Offline replays."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.companion import act, intent, loop, platform, session
from test_companion_act import NEXT, Overlay, _start_walkthrough, replay  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]
OFF = {"on_target": False, "x": 5, "y": 5}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    from backend.companion import escalate

    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.03))


class Card:
    """Answers the stuck card (only that card) the way the test says."""

    def __init__(self, monkeypatch, answer):
        self.answer, self.shown = answer, []
        real = act.CONFIRMS.open

        def open_(answers=act.ANSWERS):
            cid, fut = real(answers)
            if answers == act.STUCK_ANSWERS:
                self.shown.append(cid)
                if self.answer is not None:
                    asyncio.get_running_loop().call_later(0.01, act.CONFIRMS.answer, cid, self.answer)
            elif answers == act.OFFER_ANSWERS:  # the Guide-mode offer (step f): No
                asyncio.get_running_loop().call_later(0.01, act.CONFIRMS.answer, cid, "no")
            return cid, fut

        monkeypatch.setattr(act.CONFIRMS, "open", open_)


def _handed(replay, monkeypatch, snap):
    """A walkthrough whose step 1 was handed to the user (every way failed)."""
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "failed")
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    assert r.first("input_unsure")["handoff"] == "guide" and session.STATE.guide.handed_step == 1
    return r


def test_a_click_off_the_handed_step_asks_with_the_three_choices(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _handed(replay, monkeypatch, snap)
    card = Card(monkeypatch, "dismiss")
    r = replay.run(snap, None, NEXT, continue_guide=True, clicked=OFF)

    ev = r.first("confirm")
    assert ev["kind"] == "stuck" and len(card.shown) == 1
    assert ev["summary"] == "I'm stuck on Fill in your email: that click didn't land on it"
    assert [c["label"] for c in ev["choices"]] == ["I did it", "Skip", "Stop"]
    step = next(s for s in r.trace["steps"] if s["cmd"] == "stuck")
    assert step["result"] == "asked:off_target" and step["args"] == {} and "email" not in json.dumps(step).lower()


def test_i_did_it_checks_once_then_resumes_at_the_next_step(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _handed(replay, monkeypatch, snap)
    Card(monkeypatch, "did_it")
    r = replay.run(snap, None, NEXT, continue_guide=True, clicked=OFF)
    assert [s["result"] for s in r.trace["steps"] if s["cmd"] == "check"] in (["target_there"], ["target_gone"])
    assert r.first("step")["n"] == 2 and len(r.calls) == 1
    assert "The user just clicked the target" in r.calls[0]["messages"][-1]["content"]
    assert session.STATE.guide.handed_step is None


def test_skip_marks_the_step_skipped_and_goes_on(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _handed(replay, monkeypatch, snap)
    Card(monkeypatch, "skip")
    r = replay.run(snap, None, NEXT, continue_guide=True, clicked=OFF)
    g = session.STATE.guide
    assert g.rec.steps[0].status == "skipped" and r.first("step")["n"] == 2
    assert "did the manual step" in r.calls[0]["messages"][-1]["content"]


def test_stop_ends_the_task_as_cancelled(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _handed(replay, monkeypatch, snap)
    rec = session.STATE.guide.rec
    Card(monkeypatch, "stop")
    r = replay.run(snap, None, NEXT, continue_guide=True, clicked=OFF)
    assert session.STATE.guide is None and rec.state == "cancelled" and not r.calls
    assert r.first("guide_end") is not None and r.of("end")[-1]["guiding"] is False


@pytest.mark.parametrize("answer", ["dismiss", None])  # Esc, or no answer in time
def test_esc_or_no_answer_leaves_the_step_with_the_user(replay, monkeypatch, answer):
    monkeypatch.setattr(act, "CONFIRM_TIMEOUT_S", 0.2)
    snap = replay.fixture("browser-form")
    _handed(replay, monkeypatch, snap)
    Card(monkeypatch, answer)
    r = replay.run(snap, None, NEXT, continue_guide=True, clicked=OFF)
    g = session.STATE.guide
    assert g is not None and g.rec.state == "active" and g.rec.steps[0].status != "skipped"
    assert r.first("confirm_end")["answer"] == ("dismiss" if answer else "timeout")
    assert not r.calls and r.of("end")[-1]["guiding"] is True and g.target is not None


def test_a_click_on_the_handed_step_carries_on_without_asking(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    _handed(replay, monkeypatch, snap)
    card = Card(monkeypatch, "stop")
    r = replay.run(snap, None, NEXT, continue_guide=True, clicked={"on_target": True})
    assert not card.shown and r.first("step")["n"] == 2 and session.STATE.guide.handed_step is None


def test_nothing_left_to_ring_asks_straight_away(replay, monkeypatch):
    """The click ran, then the control was gone with nothing else to show for
    it: unsure, and nothing to ring, so the card asks."""
    snap = replay.fixture("browser-form")
    _start_walkthrough(replay, snap)
    Overlay(monkeypatch, "ok")
    real = act._click_by_overlay

    async def click_then_vanish(turn, action):
        res = await real(turn, action)
        src = platform.get().src
        for key, answers in src.snap["elements"].items():
            src.snap["elements"][key] = [[c for c in a if "mail" not in (c.get("name") or "").lower()] for a in answers]
        src.snap.pop("focused", None)
        return res

    monkeypatch.setattr(act, "_click_by_overlay", click_then_vanish)
    card = Card(monkeypatch, "did_it")
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    assert len(card.shown) == 1 and r.first("confirm")["summary"].endswith("I can't find that control any more")
    assert r.first("step")["n"] == 2  # I did it: on to the next step


# -- answers ------------------------------------------------------------------------------
def test_the_stuck_card_takes_only_its_own_answers():
    async def go():
        cid, fut = act.CONFIRMS.open(act.STUCK_ANSWERS)
        refused = [act.CONFIRMS.answer(cid, a) for a in ("confirm", "cancel", "garbage")]
        took = act.CONFIRMS.answer(cid, "skip")
        await asyncio.sleep(0)
        cid2, _ = act.CONFIRMS.open()
        wrong = act.CONFIRMS.answer(cid2, "did_it")
        act.CONFIRMS.close(cid2)
        return refused, took, fut.result(), wrong

    refused, took, got, wrong = asyncio.run(go())
    assert refused == [False, False, False] and took and got == "skip" and wrong is False


def test_the_answer_route_carries_a_stuck_answer_by_id():
    from backend.main import app

    async def go():
        cid, fut = act.CONFIRMS.open(act.STUCK_ANSWERS)
        r = await asyncio.to_thread(TestClient(app).post, "/api/companion/input_result",
                                    json={"id": cid, "answer": "did_it"})
        await asyncio.sleep(0.01)
        return r.json(), fut.result()

    body, got = asyncio.run(go())
    assert body == {"ok": True} and got == "did_it"


@pytest.mark.parametrize("text,heard", [
    ("done", "did_it"), ("yes", "did_it"), ("I did it", "did_it"), ("yeah done", "did_it"),
    ("skip", "skip"), ("skip this one", "skip"),
    ("stop", "stop"),
    ("no", "unclear"), ("", "unclear"), ("hmm", "unclear"), ("don't stop", "unclear"),
    ("skip it and stop", "unclear"),
])
def test_a_spoken_answer_to_the_stuck_card(text, heard):
    assert intent.stuck_answer(text) == heard


def test_unclear_asks_once_more_then_leaves_the_step_with_the_user():
    async def go():
        cid, fut = act.CONFIRMS.open(act.STUCK_ANSWERS)
        first = act.CONFIRMS.voice_stuck(cid, intent.stuck_answer("no"))
        second = act.CONFIRMS.voice_stuck(cid, intent.stuck_answer("no"))
        await asyncio.sleep(0)
        return first, second, fut.result()

    assert asyncio.run(go()) == ("again", "dismiss", "dismiss")  # never stop or skip unless said


NODE = r"""
const card = require(process.argv[2]);
function el(tag) {
  return { tag, children: [], listeners: {}, _text: "", attrs: {},
    appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(k, f) { this.listeners[k] = f; },
    set textContent(v) { this._text = String(v); }, get textContent() { return this._text; },
    set innerHTML(v) { throw new Error("innerHTML"); } };
}
const said = [];
const ev = JSON.parse(process.argv[3]);
const c = card.build({ createElement: el }, ev, { confirm() { said.push("confirm"); }, cancel() { said.push("cancel"); },
                                                 answer(a) { said.push(a); } });
const row = c.el.children[c.el.children.length - 1];
row.children.forEach((b) => b.listeners.click({}));
console.log(JSON.stringify({ labels: row.children.map((b) => b._text), said, summary: c.el.children[0]._text,
  enter: card.keyAnswer("Enter", "stuck"), esc: card.keyAnswer("Escape", "stuck"), s: card.keyAnswer("s", "stuck"),
  plainEnter: card.keyAnswer("Enter") }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_card_shows_three_choices_enter_is_i_did_it_and_esc_only_closes(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    ev = {"id": "s1", "kind": "stuck", "summary": "I'm stuck on <b>Save</b>: nothing happened when I tried",
          "choices": loop.STUCK_CHOICES}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["labels"] == ["I did it", "Skip", "Stop"] and got["said"] == ["did_it", "skip", "stop"]
    assert got["summary"] == ev["summary"]  # as text
    assert (got["enter"], got["esc"], got["s"], got["plainEnter"]) == ("did_it", "dismiss", "", "confirm")
