"""The user, 22 Dec 2026: "when oculiz wants my input on something, it should be seamless ... it shouldn't ask for
confirmation again and again". Live: the engine's open question ("What is the logo file's name?") came as a card with
only "Done, carry on" and "Stop"; the spoken answer was thrown away as "unclear" and the click asked the same thing
again. Now an open question is a question card: the user's own words, typed or said, are the answer, once.
Also from that session: a new request that shared one word with an old task's file list joined that task (so the
WhatsApp send asked at the chat row), a chat row's time and preview on the card, and a Files line said twice.
Fakes only: no microphone, no speech-to-text model, no AI."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from backend.companion import act, intent, resolve, routes, session, tasks
from backend.companion import loop as agent_loop
from backend.companion.autopilot.translator import BARE_ASK, CARRY_ON, STOP_CHOICE
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine import config as engine_config, entry, modes
from backend.companion.engine.loop import is_open_question
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import card_name
from backend.companion.terminal.engine import once_each
from tests.engine_fakes import mail_driver
from tests.test_desktop_driver import Turn

ROOT = Path(__file__).resolve().parents[1]


# -- which asks are questions --------------------------------------------------------------------------------------
def test_an_ask_with_no_choices_is_an_open_question():
    assert is_open_question(Command(CommandKind.ASK, text="What is the logo file's name?", choices=(CARRY_ON, STOP_CHOICE)))


def test_a_bare_ask_and_an_ask_with_choices_are_not():
    assert not is_open_question(Command(CommandKind.ASK, text=BARE_ASK, choices=(CARRY_ON, STOP_CHOICE)))
    assert not is_open_question(Command(CommandKind.ASK, text="Which account?", choices=("Work", "Home")))


# -- the card's answers ----------------------------------------------------------------------------------------------
async def test_a_question_card_takes_the_users_words():
    cid, fut = act.CONFIRMS.open(act.QUESTION_ANSWERS)
    assert act.CONFIRMS.kind(cid) == "question"
    assert act.CONFIRMS.answer(cid, "reply:  open the latest one  ")
    assert (await asyncio.wait_for(fut, 1)) == "reply:open the latest one"
    assert act.reply_of("reply:open the latest one") == "open the latest one"


async def test_words_are_refused_by_any_other_card_and_an_empty_reply_by_all():
    cid, fut = act.CONFIRMS.open(act.ANSWERS)
    try:
        assert not act.CONFIRMS.answer(cid, "reply:confirm")
        assert act.CONFIRMS.pending(cid)
    finally:
        act.CONFIRMS.close(cid)
    qid, _ = act.CONFIRMS.open(act.QUESTION_ANSWERS)
    try:
        assert not act.CONFIRMS.answer(qid, "reply:   ")
        assert not act.CONFIRMS.answer(qid, "reply")  # the bare id carries no words
    finally:
        act.CONFIRMS.close(qid)


def test_a_long_reply_is_cut():
    assert len(act.reply_of("reply:" + "x" * 1000)) == act.REPLY_MAX


# -- the engine: one card, the answer goes to the model, never asked again -------------------------------------------
@pytest.fixture
def spoken(monkeypatch):
    out: list[str] = []

    async def fake_say(turn, host, msg, wait_s=30):
        out.append(msg)
        turn.emit({"type": "line", "text": msg})

    monkeypatch.setattr(agent_loop, "_say", fake_say)
    return out


def _run_with(monkeypatch, replies, answer):
    planner = ScriptedPlanner(replies)

    async def driver_factory(turn, mode):
        return mail_driver()

    monkeypatch.setattr(entry, "DRIVER_FACTORY", driver_factory)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: planner)
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    t = Turn()
    t.tinfo, t.answer, t.turn_id = {}, answer, "t-q"
    return t, planner


@pytest.mark.engine_routing
async def test_the_engine_asks_once_and_hands_the_answer_to_the_model(monkeypatch, spoken):
    engine_config.set_disclosure_seen()
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    t, planner = _run_with(monkeypatch, ['ask "What is the logo file\'s name?"\n', 'done "Opened it."\n'],
                           answer="reply:open the latest one")
    await entry.run(t, None, "open my logo from downloads")
    cards = [e for e in t.events if e.get("type") == "confirm"]
    assert len(cards) == 1 and cards[0]["kind"] == "question" and "choices" not in cards[0]
    assert cards[0]["summary"] == "What is the logo file's name?"
    assert "THE USER ANSWERED: open the latest one" in json.dumps([vars(r) for r in planner.requests[1:]], default=str)
    assert spoken[0] == "What is the logo file's name?" and len(spoken) >= 2  # asked once, then the task went on


@pytest.mark.engine_routing
async def test_stop_on_the_question_card_stops(monkeypatch, spoken):
    engine_config.set_disclosure_seen()
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    t, planner = _run_with(monkeypatch, ['ask "What is the logo file\'s name?"\n', 'done "Opened it."\n'],
                           answer="cancel")
    await entry.run(t, None, "open my logo from downloads")
    assert len(planner.requests) == 1 and "Opened it." not in spoken


@pytest.mark.engine_routing
async def test_an_ask_with_choices_keeps_its_choice_card(monkeypatch, spoken):
    engine_config.set_disclosure_seen()
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    t, _ = _run_with(monkeypatch, ['ask "Which account?" ["Work", "Home"]\n'], answer="choice_0")
    await entry.run(t, None, "send it")
    card = next(e for e in t.events if e.get("type") == "confirm")
    assert card["kind"] == "choice" and [c["label"] for c in card["choices"]] == ["Work", "Home"]


# -- the answer said out loud ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("said,want", [("Open the latest one I guess.", "Open the latest one I guess."),
                                       ("logo final.png", "logo final.png"), ("Stop.", "stop"),
                                       ("Okay, stop.", "stop"), ("never mind", "stop"), ("cancel that please", "stop"),
                                       ("", ""), ("  ", ""), ("don't stop, it's the blue one", "don't stop, it's the blue one")])
def test_question_answer(said, want):
    assert intent.question_answer(said) == want


class Rec:
    active = False

    def __init__(self):
        self.n = 0

    def start(self):
        self.active = True
        return True

    def speaking(self):
        self.n += 1
        return self.n < 3

    def stop(self):
        self.active = False
        return np.ones(16000, dtype="float32")


@pytest.fixture
def mic(monkeypatch):
    monkeypatch.setattr(routes, "HANDS_FREE_QUIET_S", 0.05)
    monkeypatch.setattr(routes, "HANDS_FREE_MAX_S", 1.0)
    rec = Rec()
    monkeypatch.setattr(routes, "shared_recorder", lambda: rec)
    return rec


async def test_saying_the_answer_with_no_key_answers_the_question_card(mic, monkeypatch):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "Open the latest one I guess.")
    cid, fut = act.CONFIRMS.open(act.QUESTION_ANSWERS)
    assert await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)) == {"answer": "reply"}
    assert (await asyncio.wait_for(fut, 1)) == "reply:Open the latest one I guess."


async def test_saying_stop_cancels_the_question_card(mic, monkeypatch):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "Okay, stop.")
    cid, fut = act.CONFIRMS.open(act.QUESTION_ANSWERS)
    assert await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)) == {"answer": "cancel"}
    assert (await asyncio.wait_for(fut, 1)) == "cancel"


async def test_silence_leaves_the_question_card_up(mic, monkeypatch):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "")
    cid, fut = act.CONFIRMS.open(act.QUESTION_ANSWERS)
    try:
        assert await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)) == {"answer": "none"}
        assert act.CONFIRMS.pending(cid) and not fut.done()
    finally:
        act.CONFIRMS.close(cid)


async def test_the_talk_key_answers_the_question_card(monkeypatch):
    class Stopped:
        def stop(self):
            return np.ones(16000, dtype="float32")

    monkeypatch.setattr(routes, "shared_recorder", lambda: Stopped())
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "the one called oculiz logo")
    cid, fut = act.CONFIRMS.open(act.QUESTION_ANSWERS)
    assert await routes.confirm_voice(routes.ConfirmVoiceBody(id=cid)) == {"answer": "reply"}
    assert (await asyncio.wait_for(fut, 1)) == "reply:the one called oculiz logo"


async def test_a_typed_answer_comes_through_input_result():
    cid, fut = act.CONFIRMS.open(act.QUESTION_ANSWERS)
    assert routes.input_result(routes.InputResultBody(id=cid, answer="reply:logo.png")) == {"ok": True}
    assert (await asyncio.wait_for(fut, 1)) == "reply:logo.png"


# -- the overlay's card (node; Windows and Mac share it) -------------------------------------------------------------
NODE_SCRIPT = r"""
const api = require(process.argv[2]);
function el(tag) {
  return { tag, children: [], listeners: {}, className: "", textContent: "", value: "", attrs: {},
    appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); } };
}
const doc = { createElement: el };
const got = [];
const card = api.build(doc, { id: "q1", kind: "question", summary: "What is the logo file's name?" },
  { confirm() { got.push("confirm"); }, cancel() { got.push("cancel"); }, answer(a) { got.push(a); } });
const row = card.el.children.find((c) => c.className.includes("cc-question"));
const [input, send, stop] = row.children;
send.listeners.click[0]({});             // empty: nothing sent
input.value = "  logo final.png ";
input.listeners.keydown[0]({ key: "Enter", preventDefault() {} });
stop.listeners.click[0]({});
console.log(JSON.stringify({ got, tags: row.children.map((c) => c.tag), send: send.textContent, stop: stop.textContent,
  focus: card.confirmButton === input, esc: api.keyAnswer("Escape", "question"), enter: api.keyAnswer("Enter", "question") }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_question_card_has_an_answer_box_send_and_stop(tmp_path):
    script = tmp_path / "q.js"
    script.write_text(NODE_SCRIPT, encoding="utf-8")
    out = subprocess.run(["node", str(script), str(ROOT / "frontend" / "confirm-card.js")], capture_output=True,
                         text=True, timeout=30, check=True).stdout
    r = json.loads(out)
    assert r["got"] == ["reply:logo final.png", "cancel"]
    assert r["tags"] == ["input", "button", "button"] and (r["send"], r["stop"]) == ("Send", "Stop")
    assert r["focus"] and r["esc"] == "cancel" and r["enter"] == ""


def test_the_orb_listens_for_a_spoken_answer_on_a_question_card():
    src = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert 'confirmCard.kind === "question") confirmHandsFree(ev.id, null, true)' in src


# -- a new request is not an old task's because of one shared file word ----------------------------------------------
class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_one_word_from_an_old_file_list_does_not_pull_a_new_request_back():
    store = tasks.Store(Clock())
    logo = store.start("somewhere in my downloads folder there is a picture of the oculiz logo, open it", "files")
    logo.add_list("listing", ["/h/Downloads/Screenshot 2026-12-20 at 10.11.png", "/h/Downloads/IMG-20261222-WA0001.jpg"])
    store.end(logo, "cancelled")
    d = resolve.decide("Can you take a screenshot of this screen, the second display, just the PDF1, and send that "
                       "screenshot on bitchless bros in WhatsApp and send the message along with it, saying send by "
                       "Oculus.", store)
    assert d.action == "new" and d.task_id != logo.id, d


def test_naming_an_old_tasks_file_still_goes_back_to_it():
    store = tasks.Store(Clock())
    a = store.start("show my pdfs in downloads", "files")
    a.add_list("listing", ["/h/Downloads/Invoice 4417.pdf"])
    store.start("how do I change my wallpaper", "guide")
    d = resolve.decide("open the invoice", store)
    assert (d.action, d.rule, d.task_id) == ("back", "words:names_earlier", a.id)


# -- card wording and repeated lines ---------------------------------------------------------------------------------
@pytest.mark.parametrize("name,want", [("Bitchless Bros 17:32 You : Confirmation card ka issue solve", "Bitchless Bros"),
                                       ("Chetan De Gea Yesterday Photo", "Chetan De Gea"),
                                       ("Sam 9:05 PM see you", "Sam"), ("Send", "Send"),
                                       ("Meeting at 10:30", "Meeting at 10:30")])
def test_a_chat_row_is_named_without_its_time_and_preview(name, want):
    assert card_name(name) == want


def test_a_long_name_ends_with_an_ellipsis():
    assert card_name("x" * 80).endswith("…") and len(card_name("x" * 80)) == 40


def test_a_files_line_says_each_sentence_once():
    assert once_each("No matching files found in Downloads. No oculus found in Downloads. No oculus found in "
                     "Downloads.") == "No matching files found in Downloads. No oculus found in Downloads."


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_bubble_shows_a_repeated_line_once(tmp_path):
    script = tmp_path / "a.js"
    script.write_text("const a = require(process.argv[2]); const s = a.create();"
                      "a.add(s, 1, 'What is the name?'); a.add(s, 2, 'Okay.'); console.log(a.add(s, 3, 'What is the  name?'));",
                      encoding="utf-8")
    out = subprocess.run(["node", str(script), str(ROOT / "frontend" / "answer-text.js")], capture_output=True,
                         text=True, timeout=30, check=True).stdout.strip()
    assert out == "What is the name? Okay."
