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


TELUGU = "\u0c13\u0c2a\u0c46\u0c28\u0c4d \u0c26 \u0c15\u0c4d\u0c35\u0c36\u0c4d\u0c1a\u0c28\u0c4d"  # "open the question", live 24 Dec
HINDI = "\u092f\u0942\u091f\u094d\u092f\u0942\u092c \u0916\u094b\u0932\u094b"


@pytest.fixture
def user(monkeypatch):
    """user(choice, locale, OS languages)."""
    from backend.companion import hearing

    def be(choice, loc="en_IN", langs=("en-IN",)):
        monkeypatch.setattr(settings, "load", lambda: {"companion_language": choice})
        monkeypatch.setattr(hearing, "os_locale", lambda: loc)
        monkeypatch.setattr(hearing, "os_languages", lambda: list(langs))
    return be


def sent(net):
    return [dict(c["params"])["language"] for c in net[0]]


@pytest.mark.parametrize("choice,loc,want", [
    ("en", "en_IN", "en-IN"), (None, "en_IN", "en-IN"), ("en", "hi-IN", "en-IN"), ("en", "en_US", "en"),
    ("en", "en-GB", "en-GB"), ("en", "de_DE", "en"), ("en", "", "en"), ("ta", "en_IN", "ta"), ("hi", "en_US", "multi"),
    ("auto", "en_IN", "multi"), ("auto", "en_US", "multi")])
def test_the_chosen_language_decides_and_the_locale_only_the_accent(net, whisper, user, choice, loc, want):
    user(choice, loc)
    session.heard(CLIP)
    assert sent(net) == [want]


def test_words_in_a_script_the_user_does_not_use_are_heard_again_by_whisper_when_english_was_asked(net, whisper, user):
    user("en")
    net[1]["resp"] = Resp(200, {"text": TELUGU, "confidence": 0.99})
    assert session.heard(CLIP) == ("whisper words", True)
    assert sent(net) == ["en-IN", "en"] and whisper[0]["language"] == "en"
    assert session.LAST_HEARD_VIA == "whisper, again after Telugu letters"


def test_the_second_hearing_is_used_when_it_is_right(net, whisper, user):
    user("en")
    answers = [Resp(200, {"text": TELUGU, "confidence": 0.99}), Resp(200, {"text": "open the question", "confidence": 0.9})]
    import httpx

    real = httpx.post
    httpx.post = lambda url, **kw: (real(url, **kw), answers.pop(0))[1]
    assert session.heard(CLIP) == ("open the question", True)
    assert not whisper and session.LAST_HEARD_VIA == "deepgram, again after Telugu letters"


def test_hindi_is_heard_for_a_hindi_user_and_telugu_is_not(net, whisper, user):
    user("hi")
    net[1]["resp"] = Resp(200, {"text": HINDI, "confidence": 0.9})
    assert session.heard(CLIP) == (HINDI, True) and not whisper
    net[1]["resp"] = Resp(200, {"text": TELUGU, "confidence": 0.9})
    assert session.heard(CLIP)[0] == "whisper words" and sent(net)[1:] == ["multi", "hi"]


def test_the_os_languages_and_auto_count_as_the_users(net, whisper, user):
    net[1]["resp"] = Resp(200, {"text": TELUGU, "confidence": 0.9})
    user("en", langs=("en-IN", "te-IN"))
    assert session.heard(CLIP) == (TELUGU, True)
    user("auto")
    assert session.heard(CLIP) == (TELUGU, True) and not whisper


def test_whisper_is_held_to_the_same_rule(net, whisper, user, monkeypatch):
    user("en")
    monkeypatch.setattr(oculiz_account, "get_token", lambda: None)

    class Model:
        def transcribe(self, audio, **kw):
            from types import SimpleNamespace

            return [SimpleNamespace(text=TELUGU, no_speech_prob=0.0, avg_logprob=-0.1)], None

    monkeypatch.setattr(stt, "_get_model", lambda: Model())
    assert session.heard(CLIP) == ("", False)


@pytest.mark.parametrize("text,choice,script", [
    ("open WhatsApp", "ru", ""), ("caf\u00e9 \u00fcber 42!", "en", ""), ("", "en", ""), ("123", "en", ""),
    ("\u043e\u0442\u043a\u0440\u043e\u0439", "ru", ""), ("\u043e\u0442\u043a\u0440\u043e\u0439", "en", "CYRILLIC"),
    ("\u958b\u3044\u3066\u30a2", "ja", ""), ("\u958b\u3044\u3066\u30a2", "zh", "HIRAGANA"),
    ("\uc5f4\uc5b4", "ko", ""), ("open the \u03c0 file", "en", "")])
def test_scripts_come_from_unicode(user, text, choice, script):
    from backend.companion import hearing

    user(choice, "en_US", ("en-US",))
    assert hearing.other_script(text, choice) == script


def test_too_short_a_clip_never_leaves_the_computer(net, whisper):
    session.heard(np.zeros(1000, dtype="float32"))
    assert not net[0]
