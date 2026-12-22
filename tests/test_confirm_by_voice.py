"""Live, 20 Dec: a Send card could not be clicked. A plain confirm card now also listens, with no key held, for
"confirm", "confirmed", "go ahead", "yes" (or "cancel", "no"). Silence or an unclear answer leaves the card as it is.
Fakes only: no microphone, no speech-to-text model."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from backend.companion import act, routes, session


class Rec:
    """A recorder that 'hears' for a moment, then goes quiet."""

    def __init__(self, speak_for=0.15):
        self.active, self.speak_for, self.t0, self.started, self.error = False, speak_for, 0.0, False, None

    def start(self):
        import time

        self.active, self.started, self.t0 = True, True, time.monotonic()
        return True

    def speaking(self):
        import time

        return self.speak_for > 0 and time.monotonic() - self.t0 < self.speak_for

    def stop(self):
        self.active = False
        return np.ones(16000, dtype="float32")


@pytest.fixture
def hf(monkeypatch):
    monkeypatch.setattr(routes, "HANDS_FREE_QUIET_S", 0.1)
    monkeypatch.setattr(routes, "HANDS_FREE_MAX_S", 1.0)
    rec = Rec()
    monkeypatch.setattr(routes, "shared_recorder", lambda: rec)
    return rec


def _said(monkeypatch, words):
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: words)


@pytest.mark.parametrize("words", ["confirm", "confirmed", "go ahead", "yes", "Yes, go ahead."])
async def test_a_spoken_yes_confirms_the_card(hf, monkeypatch, words):
    _said(monkeypatch, words)
    cid, fut = act.CONFIRMS.open()
    r = await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid))
    assert r == {"answer": "confirm"} and (await asyncio.wait_for(fut, 1)) == "confirm"


@pytest.mark.parametrize("words", ["cancel", "no", "don't"])
async def test_a_spoken_no_cancels_the_card(hf, monkeypatch, words):
    _said(monkeypatch, words)
    cid, fut = act.CONFIRMS.open()
    r = await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid))
    assert r == {"answer": "cancel"} and (await asyncio.wait_for(fut, 1)) == "cancel"


@pytest.mark.parametrize("words", ["", "hmm maybe", "send it to Sam and then yes cancel"])
async def test_unclear_or_nothing_never_answers_the_card(hf, monkeypatch, words):
    _said(monkeypatch, words)
    cid, fut = act.CONFIRMS.open()
    r = await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid))
    assert r == {"answer": "none"} and act.CONFIRMS.pending(cid) and not fut.done()
    act.CONFIRMS.close(cid)


async def test_silence_leaves_the_card_up(hf, monkeypatch):
    hf.speak_for = 0
    _said(monkeypatch, "confirm")
    cid, fut = act.CONFIRMS.open()
    r = await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid))
    assert r == {"answer": "none"} and not fut.done()
    act.CONFIRMS.close(cid)


async def test_only_the_plain_card_listens(hf, monkeypatch):
    _said(monkeypatch, "confirm")
    cid, fut = act.CONFIRMS.open(("pick:0", "pick:1"))
    assert (await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)))["answer"] == "skipped"
    assert not hf.started and not fut.done()
    act.CONFIRMS.close(cid)


async def test_a_stale_card_and_the_off_switch(hf, monkeypatch):
    assert (await routes.confirm_hands_free(routes.ConfirmVoiceBody(id="nope")))["answer"] == "stale"
    monkeypatch.setattr(routes.app_settings, "load", lambda: {"confirm_by_voice": False})
    cid, fut = act.CONFIRMS.open()
    assert (await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)))["answer"] == "off"
    assert not hf.started
    act.CONFIRMS.close(cid)


async def test_a_click_while_listening_ends_the_listen_without_a_second_answer(hf, monkeypatch):
    hf.speak_for = 5  # still speaking: it would wait
    _said(monkeypatch, "cancel")
    cid, fut = act.CONFIRMS.open()
    task = asyncio.create_task(routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)))
    await asyncio.sleep(0.2)
    act.CONFIRMS.answer(cid, "confirm")  # the click
    r = await asyncio.wait_for(task, 3)
    assert r == {"answer": "stale"} and (await fut) == "confirm"


async def test_the_talk_key_takes_over_from_a_hands_free_listen(hf, monkeypatch):
    hf.speak_for = 5
    _said(monkeypatch, "confirm")
    cid, fut = act.CONFIRMS.open()
    task = asyncio.create_task(routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)))
    await asyncio.sleep(0.2)
    assert cid in routes._HANDS_FREE
    r = await routes.confirm_listen(routes.ConfirmVoiceBody(id=cid))
    assert r["ok"] is True and cid not in routes._HANDS_FREE
    assert (await asyncio.wait_for(task, 3))["answer"] == "none" and not fut.done()
    act.CONFIRMS.close(cid)
