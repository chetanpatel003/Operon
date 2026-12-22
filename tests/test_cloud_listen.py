"""22 Dec 2026: the app listens through Deepgram (the server's /ai/listen) and falls back to Whisper on this computer.
Fakes only: no network, no Whisper model."""

from __future__ import annotations

import io
import wave

import numpy as np
import pytest

from backend import oculiz_account, settings
from backend.companion import session
from backend.voice import cloud_stt, stt

CLIP = np.full(16000, 0.1, dtype="float32")  # 1 s


class Resp:
    def __init__(self, status, data=None):
        self.status_code, self._d = status, data or {}

    def json(self):
        return self._d


@pytest.fixture
def net(monkeypatch):
    cloud_stt._reset_for_tests()
    calls = []
    state = {"resp": Resp(200, {"text": "send it to Bitchless Bros", "confidence": 0.95})}

    def post(url, **kw):
        calls.append({"url": url, **kw})
        r = state["resp"]
        if isinstance(r, Exception):
            raise r
        return r

    import httpx

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "tok")
    yield calls, state
    cloud_stt._reset_for_tests()


@pytest.fixture
def whisper(monkeypatch):
    used = []

    class Seg:
        text, no_speech_prob, avg_logprob = " whisper words", 0.0, -0.1

    class Model:
        def transcribe(self, audio, **kw):
            used.append(kw)
            return [Seg()], None

    monkeypatch.setattr(stt, "_get_model", lambda: Model())
    monkeypatch.setattr(session, "_warm_voice", lambda: None)
    return used


def test_deepgram_hears_first_with_the_names_on_screen(net, whisper):
    calls, _ = net
    assert session.heard(CLIP, ["Bitchless Bros", "WhatsApp", "WhatsApp", "x"]) == ("send it to Bitchless Bros", True)
    assert session.LAST_HEARD_VIA == "deepgram" and not whisper
    (c,) = calls
    assert c["url"].endswith("/ai/listen") and c["headers"]["authorization"] == "Bearer tok"
    assert ("keyterm", "Bitchless Bros") in c["params"] and [p for p in c["params"] if p[0] == "keyterm"] == [
        ("keyterm", "Bitchless Bros"), ("keyterm", "WhatsApp")]
    with wave.open(io.BytesIO(c["content"])) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (16000, 1, 2, 16000)


def test_low_confidence_is_not_clear(net, whisper):
    net[1]["resp"] = Resp(200, {"text": "maybe this", "confidence": 0.3})
    assert session.heard(CLIP) == ("maybe this", False)


def test_silence_heard_by_deepgram_is_nothing(net, whisper):
    net[1]["resp"] = Resp(200, {"text": "", "confidence": 0})
    assert session.heard(CLIP) == ("", False) and not whisper


@pytest.mark.parametrize("resp", [Resp(503), Resp(429), Resp(401), OSError("offline")])
def test_any_failure_falls_back_to_whisper(net, whisper, resp):
    net[1]["resp"] = resp
    assert session.heard(CLIP) == ("whisper words", True)
    assert session.LAST_HEARD_VIA == "whisper" and whisper


def test_after_the_server_is_unreachable_whisper_answers_at_once_for_a_while(net, whisper):
    calls, state = net
    state["resp"] = OSError("offline")
    session.heard(CLIP)
    state["resp"] = Resp(200, {"text": "back", "confidence": 0.9})
    assert session.heard(CLIP)[0] == "whisper words" and len(calls) == 1


def test_signed_out_uses_whisper_without_a_call(net, whisper, monkeypatch):
    monkeypatch.setattr(oculiz_account, "get_token", lambda: None)
    assert session.heard(CLIP)[0] == "whisper words" and not net[0]


def test_listen_with_local_keeps_listening_on_this_computer(net, whisper, monkeypatch):
    monkeypatch.setattr(settings, "load", lambda: {"listen_with": "local"})
    assert session.heard(CLIP)[0] == "whisper words" and not net[0]


def test_an_indian_locale_or_auto_uses_deepgrams_multi_language_model(net, whisper, monkeypatch):
    monkeypatch.setattr(settings, "load", lambda: {"companion_language": "auto"})
    session.heard(CLIP)
    assert ("language", "multi") in net[0][-1]["params"]
    monkeypatch.setattr(settings, "load", lambda: {"companion_language": "en"})
    from backend.companion import hearing

    monkeypatch.setattr(hearing, "os_locale", lambda: "en_US")
    session.heard(CLIP)
    assert ("language", "en") in net[0][-1]["params"]


def test_too_short_a_clip_never_leaves_the_computer(net, whisper):
    session.heard(np.zeros(1000, dtype="float32"))
    assert not net[0]
