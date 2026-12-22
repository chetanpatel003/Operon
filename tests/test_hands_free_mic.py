"""Live, 20 Dec 2026 (Windows): a confirm card's hands-free listen never heard anything.

1. HoldRecorder.start() resets _floor to None until the first sound block arrives (on this PC the mic takes ~0.7 s to
   open), and speaking() read getattr(self, "_floor", 0.002): the attribute is there, so None * 3.2 raised.
2. That error skipped rec.stop(): the mic stayed open, so every later card answered "none" at once (rec.active) and
   "Hey Oculiz" stayed paused (it waits while the shared recorder is in use).
"""

from __future__ import annotations

import threading

import pytest

from backend.companion import routes
from backend.companion.recorder import HoldRecorder


def test_speaking_and_level_before_the_first_sound_block():
    r = HoldRecorder()
    r._floor = None  # as start() leaves it
    r._level = 0.0
    assert r.speaking() is False
    assert r.level() == 0.0


class Rec:
    active = False

    def __init__(self):
        self.stopped = 0

    def start(self):
        self.active = True
        return True

    def speaking(self):
        raise RuntimeError("the mic went away")

    def stop(self):
        self.stopped += 1
        self.active = False
        import numpy as np

        return np.array([], dtype="float32")


def test_the_mic_is_closed_whatever_happens_while_listening(monkeypatch):
    rec = Rec()
    monkeypatch.setattr(routes, "shared_recorder", lambda: rec)
    from backend.companion import act

    monkeypatch.setattr(act.CONFIRMS, "pending", lambda cid: True)
    with pytest.raises(RuntimeError):
        routes._hands_free_audio("c1", threading.Event())
    assert rec.stopped == 1 and rec.active is False


# -- what a keyless listen accepts: the room is listening, not only the user (live, 20 Dec: a card confirmed itself) --
from backend.companion import intent  # noqa: E402


@pytest.mark.parametrize("words", ["yes", "Yes.", "confirm", "Confirmed!", "go ahead", "Yes, go ahead.", "yes please",
                                   "Confirm it", "Oculiz, confirm",
                                   # live, 20 Dec (the WhatsApp send): the user said this and it was refused
                                   "Yeah, confirm.", "Okay, confirm", "yes, send it", "send it", "okay go ahead"])
def test_a_keyless_yes_is_only_the_answer_words(words):
    assert intent.hands_free_yes_no(words) == "yes"


@pytest.mark.parametrize("words", ["no", "Cancel.", "don't", "stop", "no no", "cancel that"])
def test_a_keyless_no(words):
    assert intent.hands_free_yes_no(words) == "no"


# 22 Dec: a plain "yeah" said to a card is a yes (live: said four times, the card timed out); "okay" and "sure" aren't
@pytest.mark.parametrize("words", ["Okay.", "okay", "ok", "sure", "correct", "do it", "Thank you.", "you", "",
                                   "yes I think so but let me check", "I said yes to him yesterday", "okay so then",
                                   "yes no", "sure go ahead and send it to everyone",
                                   "Yeah, take a new screenshot of the Amazon page.", "no, confirm"])
def test_room_talk_and_misheard_noise_never_answer_a_keyless_card(words):
    assert intent.hands_free_yes_no(words) == "unclear"


@pytest.mark.parametrize("words", ["Okay.", "sure", "ok"])
async def test_a_casual_word_heard_with_no_key_leaves_the_card_up(monkeypatch, words):
    from backend.companion import act, session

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
            import numpy as np

            self.active = False
            return np.ones(16000, dtype="float32")

    monkeypatch.setattr(routes, "HANDS_FREE_QUIET_S", 0.05)
    monkeypatch.setattr(routes, "shared_recorder", lambda: Rec())
    monkeypatch.setattr(session, "transcribe", lambda audio, *_: words)
    cid, fut = act.CONFIRMS.open()
    try:
        r = await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid))
        assert r == {"answer": "none"} and act.CONFIRMS.pending(cid) and not fut.done()
    finally:
        act.CONFIRMS.close(cid)


def test_the_card_keeps_listening_until_it_is_answered():
    """The user, 20 Dec: "I was screaming confirm but it was never listening": one 8 s listen, then click only."""
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "frontend" / "companion.js").read_text(encoding="utf-8")
    body = js[js.index("async function confirmHandsFree"):js.index("async function confirmHandsFree") + 2600]
    assert "while (confirmCard && confirmCard.id === id && !confirmCard.listening)" in body
    assert 'r.answer === "busy"' in body


async def test_a_busy_mic_is_said_so_and_nothing_heard_is_logged(monkeypatch):
    from backend.companion import act, debug_trace

    class Busy:
        active = True

    monkeypatch.setattr(routes, "shared_recorder", lambda: Busy())
    cid, _ = act.CONFIRMS.open()
    try:
        assert await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)) == {"answer": "busy"}

        class Quiet:
            active = False

            def start(self):
                self.active = True
                return True

            def speaking(self):
                return False

            def stop(self):
                self.active = False
                return None

        logged = []
        monkeypatch.setattr(routes, "HANDS_FREE_MAX_S", 0.1)
        monkeypatch.setattr(routes, "shared_recorder", lambda: Quiet())
        monkeypatch.setattr(debug_trace, "hands_free", lambda c, text, answer, request_id=None: logged.append(answer))
        assert await routes.confirm_hands_free(routes.ConfirmVoiceBody(id=cid)) == {"answer": "none"}
        assert logged == ["no_speech"]
    finally:
        act.CONFIRMS.close(cid)
