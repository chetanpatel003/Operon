"""The user, 20 Dec 2026: "if a 'doomsday vs dr. doom' card appears ... I should just be able to say 'dr. doom' and the
page should load." A choice card from a spoken request listens for the choice's name, with no key (strict: almost only
the choice), and with the talk key held (looser). The file picker and a choice that acts by itself ("Empty" the Trash)
stay click-only. Fakes only: no microphone, no speech-to-text model."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from backend.companion import act, intent, routes, session
from backend.companion.autopilot.turn import CHOICE_IDS

DOOM = [("choice_0", "Doctor Doom"), ("choice_1", "Avengers: Doomsday")]
MERCURY = [("choice_0", "The planet Mercury"), ("choice_1", "The chemical element mercury"),
           ("choice_2", "Freddie Mercury, the singer"), ("choice_3", "The Roman god Mercury")]


@pytest.mark.parametrize("said,want", [("Dr. Doom", "choice_0"), ("doctor doom", "choice_0"), ("Doctor Doom, please.", "choice_0"),
                                       ("doom", "choice_0"), ("Doomsday", "choice_1"), ("Avengers", "choice_1"),
                                       ("the Doomsday one", "choice_1"), ("the second one", "choice_1"),
                                       ("first", "choice_0"), ("cancel", "cancel"), ("neither", "cancel")])
def test_saying_the_choice_picks_it(said, want):
    assert intent.pick_choice(said, DOOM, keyless=True) == want


@pytest.mark.parametrize("said,want", [("Freddie", "choice_2"), ("the singer", "choice_2"), ("planet", "choice_0"),
                                       ("the element", "choice_1"), ("Roman god", "choice_3"), ("mercury", "unclear")])
def test_a_word_every_choice_shares_is_not_a_pick(said, want):
    assert intent.pick_choice(said, MERCURY, keyless=True) == want


@pytest.mark.parametrize("said", ["Okay.", "yes", "", "Thank you.", "I was talking about doomsday yesterday with him",
                                  "hmm let me think about the doom thing"])
def test_room_talk_never_picks_with_no_key(said):
    assert intent.pick_choice(said, DOOM, keyless=True) == "unclear"


def test_with_the_key_held_a_longer_answer_still_picks():
    assert intent.pick_choice("I think I want the Doctor Doom page", DOOM) == "choice_0"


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


def _body(cid, pairs):
    return routes.ConfirmVoiceBody(id=cid, choices=[routes.CardChoice(answer=a, label=l) for a, l in pairs])


async def test_saying_dr_doom_answers_the_ask_card_with_no_key(mic, monkeypatch):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "Dr. Doom")
    cid, fut = act.CONFIRMS.open((*CHOICE_IDS[:2], "cancel", "dismiss"))
    r = await routes.confirm_hands_free(_body(cid, DOOM))
    assert r == {"answer": "choice_0"} and (await asyncio.wait_for(fut, 1)) == "choice_0"


async def test_an_unclear_keyless_answer_leaves_the_choice_card_up(mic, monkeypatch):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "Okay.")
    cid, fut = act.CONFIRMS.open((*CHOICE_IDS[:2], "cancel", "dismiss"))
    try:
        assert await routes.confirm_hands_free(_body(cid, DOOM)) == {"answer": "none"}
        assert act.CONFIRMS.pending(cid) and not fut.done()
    finally:
        act.CONFIRMS.close(cid)


async def test_saying_neither_cancels_the_choice_card(mic, monkeypatch):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "neither")
    cid, fut = act.CONFIRMS.open((*CHOICE_IDS[:2], "cancel", "dismiss"))
    assert await routes.confirm_hands_free(_body(cid, DOOM)) == {"answer": "cancel"}
    assert (await asyncio.wait_for(fut, 1)) == "cancel"


async def test_the_talk_key_answers_a_choice_card(monkeypatch):
    class Stopped:
        def stop(self):
            return np.ones(16000, dtype="float32")

    monkeypatch.setattr(routes, "shared_recorder", lambda: Stopped())
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "the doomsday one please")
    cid, fut = act.CONFIRMS.open((*CHOICE_IDS[:2], "cancel", "dismiss"))
    assert await routes.confirm_voice(_body(cid, DOOM)) == {"answer": "choice_1"}
    assert (await asyncio.wait_for(fut, 1)) == "choice_1"


async def test_a_choice_that_acts_by_itself_stays_click_only(mic, monkeypatch):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "Empty")
    cid, fut = act.CONFIRMS.open(("empty", "not_now"))  # the terminal's "Empty the Trash?" card
    try:
        pairs = [("empty", "Empty"), ("not_now", "Not now")]
        assert await routes.confirm_hands_free(_body(cid, pairs)) == {"answer": "skipped"}
        assert await routes.confirm_voice(_body(cid, pairs)) == {"answer": "click_only"}
        assert act.CONFIRMS.pending(cid) and not fut.done()
    finally:
        act.CONFIRMS.close(cid)


async def test_an_answer_the_card_does_not_take_is_never_forced(mic, monkeypatch):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "Dr. Doom")
    cid, fut = act.CONFIRMS.open((*CHOICE_IDS[:2], "cancel", "dismiss"))
    try:  # the overlay sent a made-up answer id: it is matched, and refused
        assert await routes.confirm_hands_free(_body(cid, [("delete_all", "Doctor Doom")])) == {"answer": "none"}
        assert act.CONFIRMS.pending(cid)
    finally:
        act.CONFIRMS.close(cid)


async def test_without_choices_a_choice_card_still_takes_a_click_only(monkeypatch):
    cid, fut = act.CONFIRMS.open((*CHOICE_IDS[:2], "cancel", "dismiss"))
    try:
        assert await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)) == {"answer": "skipped"}
    finally:
        act.CONFIRMS.close(cid)


def test_the_overlay_listens_on_a_choice_card_only_for_a_spoken_request():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert "(spokenTurn || convo.on)" in js and "confirmHandsFree(ev.id, cardChoices(ev))" in js
    assert "spokenTurn = !!body.voice" in js


def test_the_conversation_keeps_going_with_voice_replies_off(monkeypatch):
    from backend import settings as app_settings

    monkeypatch.setattr(app_settings, "load", lambda: {**app_settings.DEFAULTS, "companion_voice_replies": False})
    src = open(routes.__file__, encoding="utf-8").read()
    assert '"conversation": bool(s.get("companion_conversation", True)),' in src


async def test_a_real_recording_is_transcribed_not_crashed(monkeypatch):
    """recorder.stop returns a numpy array: `if audio` raised ValueError, so every talk-key answer to a card failed."""
    class Stopped:
        def stop(self):
            return np.zeros(16000, dtype="float32")

    monkeypatch.setattr(routes, "shared_recorder", lambda: Stopped())
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: "yes")
    cid, fut = act.CONFIRMS.open()
    assert await routes.confirm_voice(routes.ConfirmVoiceBody(id=cid)) == {"answer": "confirm"}
    assert (await asyncio.wait_for(fut, 1)) == "confirm"
