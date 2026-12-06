"""Phase 6 (d): users who do something else mid-walkthrough.

After 3 s in another window the overlay starts an `away` turn. The backend
checks the front app really changed, then asks "Carry on from here" / "Go
back": carry on tells the model where they are now; go back shows the step
again with "Switch back to <app>." (Oculiz never switches apps itself).
A click off the target when the step was done another way moves on with no
card. Offline replays."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.companion import act, intent, loop, session
from companion_replay import Replay, acted_on, isolate_data_dir, reset_state

ROOT = Path(__file__).resolve().parents[1]
GOAL = "walk me through switching to dark mode"
NEVER = 'say("the model was asked")'
AWAY = {"away": True}
FINDER = {"hwnd": 4242, "process": "Finder", "app": "Finder", "title": "Other window"}


@pytest.fixture
def replay(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)
    reset_state()
    r = Replay(monkeypatch, tmp_path)
    yield r
    reset_state()


class Card:
    """Answers the away card with `answer` (None: never answers)."""

    def __init__(self, monkeypatch, answer):
        self.answer, self.shown = answer, []
        real = act.CONFIRMS.open

        def open_(answers=act.ANSWERS):
            cid, fut = real(answers)
            if answers == act.AWAY_ANSWERS:
                self.shown.append(cid)
                if self.answer is not None:
                    asyncio.get_running_loop().call_later(0.01, act.CONFIRMS.answer, cid, self.answer)
            return cid, fut

        monkeypatch.setattr(act.CONFIRMS, "open", open_)


def _start(replay, snap):
    def first(p):
        c = next(x for x in replay.controls(snap) if x["name"] == "Dark")
        return "\n".join(['plan(["Click Dark", "Pick an accent colour"])', "step(1, 2)",
                          'say("Click Dark.")', f'target(#{c["id"]}, "Dark")'])

    replay.run(snap, GOAL, first)
    g = session.STATE.guide
    assert g is not None and g.app
    return g


def _in_finder(monkeypatch):
    monkeypatch.setattr(session.CompanionHost, "front_window", lambda self: dict(FINDER))


def _lines(r) -> list[str]:
    return [e["text"] for e in r.of("line")]


def test_away_in_another_app_asks_carry_on_or_go_back(replay, monkeypatch):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    _in_finder(monkeypatch)
    card = Card(monkeypatch, "dismiss")
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked=AWAY)
    ev = r.first("confirm")
    assert ev["kind"] == "away" and len(card.shown) == 1
    assert [c["label"] for c in ev["choices"]] == ["Carry on from here", "Go back"]
    assert ev["summary"].startswith("You're in Finder now. Carry on from here, or go back to ")
    step = next(s for s in r.trace["steps"] if s["cmd"] == "away")
    assert (step["result"], step["answer"]) == ("asked", "dismiss")


def test_carry_on_tells_the_model_where_they_are_now(replay, monkeypatch):
    snap = replay.fixture("system-settings")
    g = _start(replay, snap)
    _in_finder(monkeypatch)
    Card(monkeypatch, "carry_on")
    r = replay.run(snap, None, 'step(2, 2)\nsay("From here, then.")', continue_guide=True, clicked=AWAY)
    assert len(r.calls) == 1
    assert loop.AWAY_NOTE.format(app="Finder") in r.calls[0]["system"] + r.prompt
    assert session.STATE.guide is g and g.app == "Finder"  # the walkthrough follows them


def test_go_back_shows_the_step_again_without_a_model_call(replay, monkeypatch):
    snap = replay.fixture("system-settings")
    g = _start(replay, snap)
    guided = loop._app_label(g.app)
    _in_finder(monkeypatch)
    Card(monkeypatch, "go_back")
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked=AWAY)
    assert r.calls == []
    assert _lines(r) == [f"Switch back to {guided}. Click Dark."]
    assert r.first("target")["label"] == "Dark" and r.trace["find_path"] == "fingerprint"
    assert g.repeats == 0  # going back isn't a repeat for F24


@pytest.mark.parametrize("answer", ["dismiss", None])
def test_closing_the_card_or_no_answer_keeps_the_step(replay, monkeypatch, answer):
    from backend.companion import act as act_mod

    monkeypatch.setattr(act_mod, "CONFIRM_TIMEOUT_S", 0.2)
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    _in_finder(monkeypatch)
    Card(monkeypatch, answer)
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked=AWAY)
    assert r.calls == [] and _lines(r) == ["Click Dark."] and r.first("target")["label"] == "Dark"


def test_already_back_in_the_guided_app_asks_nothing(replay, monkeypatch):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    card = Card(monkeypatch, "carry_on")
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked=AWAY)
    assert card.shown == [] and r.calls == [] and r.first("target")["label"] == "Dark"
    assert next(s for s in r.trace["steps"] if s["cmd"] == "away")["result"] == "not_away"


def test_a_click_off_the_target_when_the_step_was_done_another_way_moves_on(replay, monkeypatch):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    card = Card(monkeypatch, "carry_on")
    r = replay.run(acted_on(snap, "Dark"), None, 'step(2, 2)\nsay("Now the accent.")', continue_guide=True,
                   clicked={"on_target": False, "x": 5, "y": 5})
    check = next(s for s in r.trace["steps"] if s["cmd"] == "check")
    assert (check["result"], check["reason"], check["another_way"]) == ("done", "state", True)
    assert card.shown == [] and r.first("step")["n"] == 2
    assert "That wasn't it" not in " ".join(_lines(r))


def test_a_click_off_the_target_that_did_nothing_still_points_back(replay):
    snap = replay.fixture("system-settings")
    _start(replay, snap)
    r = replay.run(snap, None, NEVER, continue_guide=True, clicked={"on_target": False, "x": 5, "y": 5})
    assert r.calls == [] and _lines(r) == ["That wasn't it. Click Dark."]


@pytest.mark.parametrize("said,want", [
    ("carry on", "carry_on"), ("continue from here", "carry_on"), ("go back", "go_back"), ("back", "go_back"),
    ("don't go back", "unclear"), ("maybe", "unclear"), ("", "unclear"),
])
def test_spoken_answers(said, want):
    assert intent.away_answer(said) == want


def test_a_stale_or_wrong_answer_is_refused():
    async def go():
        cid, _fut = act.CONFIRMS.open(act.AWAY_ANSWERS)
        try:
            assert act.CONFIRMS.kind(cid) == "away"
            assert act.CONFIRMS.answer(cid, "confirm") is False  # not this card's answer
            assert act.CONFIRMS.answer("nope", "carry_on") is False
            assert act.CONFIRMS.voice_away(cid, "unclear") == "again"
            assert act.CONFIRMS.voice_away(cid, "go_back") == "go_back"
        finally:
            act.CONFIRMS.close(cid)

    asyncio.run(go())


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
const c = card.build({ createElement: el }, ev, { confirm() {}, cancel() {}, answer(a) { said.push(a); } });
const row = c.el.children[c.el.children.length - 1];
row.children.forEach((b) => b.listeners.click({}));
console.log(JSON.stringify({ labels: row.children.map((b) => b._text), said,
  enter: card.keyAnswer("Enter", "away"), esc: card.keyAnswer("Escape", "away") }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_card_has_both_choices_enter_carries_on_and_esc_closes(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    ev = {"id": "a1", "kind": "away", "summary": "You're in Finder now.", "choices": loop.AWAY_CHOICES}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["labels"] == ["Carry on from here", "Go back"] and got["said"] == ["carry_on", "go_back"]
    assert (got["enter"], got["esc"]) == ("carry_on", "dismiss")


def test_the_overlay_asks_after_3_s_away_once_per_step():
    js = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert "const AWAY_ASK_MS = 3000;" in js
    assert "runTurn({ continue_guide: true, away: true }" in js
    assert "awayAskedFor !== awayStepKey()" in js
