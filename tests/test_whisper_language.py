"""Bug 47: a saved language code Whisper doesn't know ("xx", "en-IN") made it raise ValueError, in session.heard's fallback
and in the wake word's check: no words at all. Whisper gets the saved code when it knows it, else its language ("en-IN"
is en), else it detects. What is saved, and what Deepgram gets, are as before. A stand-in model: no audio, no network."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from backend import settings
from backend.companion import hearing, session, wake
from backend.voice import cloud_stt, stt

CASES = [("en", "en"), ("fr", "fr"), ("hi", "hi"), ("yue", "yue"), ("auto", None), ("", "en"), (None, "en"),
         ("en-IN", "en"), ("en_IN", "en"), ("pt-BR", "pt"), ("zh-Hant", "zh"), ("FR", "fr"), (" ta ", "ta"),
         ("xx", None), ("xx-Odd", None), ("english", None), ("-", None)]


class Model:
    """Whisper's own check of the language, and one clear segment."""

    def __init__(self, text="open the garden notes"):
        self.asked, self.text = [], text

    def transcribe(self, audio, language=None, **kw):
        from faster_whisper.tokenizer import _LANGUAGE_CODES

        if language is not None and language not in _LANGUAGE_CODES:
            raise ValueError(f"'{language}' is not a valid language code")
        self.asked.append(language)
        return [SimpleNamespace(text=self.text, no_speech_prob=0.0, avg_logprob=-0.1)], None


@pytest.fixture
def model(monkeypatch):
    m = Model()
    monkeypatch.setattr(stt, "_get_model", lambda: m)
    monkeypatch.setattr(session, "_warm_voice", lambda: None)
    monkeypatch.setattr(hearing, "os_locale", lambda: "en_US")
    monkeypatch.setattr(hearing, "os_languages", lambda: ["en-US"])
    m.cloud = []
    monkeypatch.setattr(cloud_stt, "transcribe", lambda a, h=None, language=None: m.cloud.append(language))
    return m


AUDIO = np.full(16000, 0.2, dtype=np.float32)


@pytest.mark.parametrize("saved,want", CASES)
def test_both_places_give_whisper_a_language_it_knows(model, saved, want):
    settings.save_raw({"companion_language": saved})
    assert session.heard(AUDIO, ["Garden"]) == ("open the garden notes", True)
    assert wake._transcribe(model, AUDIO) == "open the garden notes"
    assert model.asked == [want, want]
    assert settings.load()["companion_language"] == saved  # the user's setting is never rewritten


def test_every_language_whisper_knows_goes_as_itself():
    from faster_whisper.tokenizer import _LANGUAGE_CODES

    assert [hearing.whisper_language(c) for c in _LANGUAGE_CODES] == list(_LANGUAGE_CODES)


@pytest.mark.parametrize("saved", ["en", "en-IN", "fr", "hi", "auto", "xx"])
def test_deepgram_is_asked_as_before(model, saved):
    settings.save_raw({"companion_language": saved})
    session.heard(AUDIO)
    assert model.cloud == [hearing.listen_as("en_US", saved)]


@pytest.mark.parametrize("saved", ["en", "en-IN", "fr", "xx"])
def test_words_in_a_script_the_user_does_not_read_are_still_no_words(model, saved):
    settings.save_raw({"companion_language": saved})
    model.text = "\u0c13\u0c2a\u0c46\u0c28\u0c4d \u0c26 \u0c17\u0c3e\u0c30\u0c4d\u0c21\u0c46\u0c28\u0c4d"  # English in Telugu letters (bug 4)
    assert session.heard(AUDIO) == ("", False)


def test_with_no_list_the_saved_code_goes_as_it_is(monkeypatch):
    monkeypatch.setattr(hearing, "_whisper_codes", lambda: frozenset())
    assert hearing.whisper_language("fr") == "fr" and hearing.whisper_language("auto") is None
