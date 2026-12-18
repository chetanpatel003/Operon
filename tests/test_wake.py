"""'Hey Oculiz' phrase matching (backend/companion/wake.py)."""

import pytest

from backend.companion.wake import match_wake

CASES = {
    # How Whisper actually writes the name, with and without a question after it.
    "Hey Oculiz.": "",
    "Hey O'Culles!": "",
    "Hey O'Cullis, what is this error on my screen?": "what is this error on my screen?",
    "Hey, Oculus, what is this error?": "what is this error?",
    "Okay Oculiz turn this into a table": "turn this into a table",
    "hey O cool is open my email": "open my email",
    "Oculiz, open my mail": "open my mail",
    "Oculus.": "",
    # Everyday speech that must not wake it.
    "Oh, cool.": None,
    "Okay, cool.": None,
    "Hey, cool.": None,
    "Oculus makes headsets": None,
    "I bought an Oculus headset yesterday": None,
    "Hey Cortana": None,
    "Hey, can you pass me the salt?": None,
    "Thanks for watching!": None,
    "": None,
}


@pytest.mark.parametrize("text,command", CASES.items())
def test_match_wake(text, command):
    matched, rest = match_wake(text)
    if command is None:
        assert not matched
    else:
        assert matched and rest == command


def test_a_sound_without_a_voice_never_reaches_speech_recognition(monkeypatch):
    import numpy as np

    from backend.companion import wake

    rng = np.random.default_rng(5)
    fan = (rng.standard_normal(40000) * 0.02).astype(np.float32)
    assert not wake.has_speech(fan)

    li = wake.WakeListener()
    heard = []
    monkeypatch.setattr(li, "_paused", lambda: False)
    monkeypatch.setattr(li, "_check", lambda a: heard.append(a.size) or False)
    li._bursts.put(fan)
    li._bursts.put(None)
    li._process()
    assert heard == [] and li.not_speech == 1 and li.checks == 0

    monkeypatch.setattr(wake, "has_speech", lambda a: True)
    li._bursts.put(fan)
    li._bursts.put(None)
    li._process()
    assert len(heard) == 1 and li.checks == 1


def test_a_broken_voice_detector_counts_as_speech(monkeypatch):
    import numpy as np
    from faster_whisper import vad

    from backend.companion import wake

    def broken(*a, **k):
        raise RuntimeError("no model")

    monkeypatch.setattr(vad, "get_speech_timestamps", broken)
    assert wake.has_speech(np.zeros(16000, np.float32))
