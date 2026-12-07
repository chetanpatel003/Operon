"""F30 step 5: the voice models load on first use (backend/voice/preload.py).

With "voice_load_on_use" on (the default) nothing is loaded at start-up when
the wake word is off; Whisper starts loading as the talk key goes down (or a
push-to-talk recording starts), the natural voice as a turn starts, each once.
With the wake word on, Whisper loads at start-up as before. Off: everything
loads at start-up, as before. Fake models throughout."""

from __future__ import annotations

import asyncio
import inspect
import threading
import time

import pytest

from backend import settings as app_settings
from backend.voice import natural, preload, stt


class Counter:
    def __init__(self, delay: float = 0.0) -> None:
        self.n = 0
        self.delay = delay

    def __call__(self, *a, **k):
        self.n += 1
        time.sleep(self.delay)
        return self


@pytest.fixture
def fake(monkeypatch):
    """Fake Whisper and natural voice: count how often each is loaded."""
    whisper, kokoro = Counter(0.2), Counter(0.2)

    class FakeWhisper:
        def transcribe(self, audio, **kw):
            return iter(()), None

    def make_whisper():
        whisper()
        return FakeWhisper()

    monkeypatch.setattr(stt, "_model", None)
    monkeypatch.setattr(stt, "_make", make_whisper)
    monkeypatch.setattr(natural, "_kokoro", None)
    monkeypatch.setattr(natural, "available", lambda: True)

    def load():
        if natural._kokoro is None:
            kokoro()
            natural._kokoro = object()
        return natural._kokoro

    monkeypatch.setattr(natural, "_load", load)
    monkeypatch.setattr(natural, "synth", lambda text: b"")
    monkeypatch.setattr(preload, "_speaks_natural", lambda: True)
    monkeypatch.setattr(preload, "_wake_wanted", lambda: False)
    monkeypatch.setattr(preload, "_threads", {})
    from backend.voice import tts

    monkeypatch.setattr(tts, "_ensure_worker", lambda: None)
    return whisper, kokoro


def test_on_by_default():
    assert app_settings.load()[preload.SETTING] is True
    assert preload.lazy() is True


def test_nothing_loads_at_startup_with_wake_off(fake):
    whisper, kokoro = fake
    preload.startup()
    time.sleep(0.4)
    preload.wait_idle(2)
    assert (whisper.n, kokoro.n) == (0, 0)
    assert preload.loaded() == {"stt": False, "natural": False}


def test_key_down_starts_whisper_without_waiting_for_it(fake, monkeypatch):
    whisper, kokoro = fake
    from backend.companion import routes, session

    class Rec:
        error = None

        def start(self):
            return True

    monkeypatch.setattr(routes, "shared_recorder", lambda: Rec())
    monkeypatch.setattr(session, "prepare", lambda *a, **k: None)
    monkeypatch.setattr(routes.oculiz_conn, "warm", lambda: None)
    t = time.perf_counter()
    out = asyncio.run(routes.listen_start(routes.Where()))
    assert out["ok"] is True
    assert time.perf_counter() - t < 0.15  # the key-down answer doesn't wait for the model
    preload.wait_idle(2)
    assert whisper.n == 1 and kokoro.n == 0


def test_a_second_request_does_not_load_again(fake):
    whisper, kokoro = fake
    import numpy as np

    from backend.companion import session

    for _ in range(2):
        preload.on_key_down()
        session.transcribe(np.zeros(1600, np.float32))  # waits for the load already under way
        preload.on_turn_start()
        preload.wait_idle(2)
    preload.on_key_down()
    preload.on_key_down()
    preload.wait_idle(2)
    assert (whisper.n, kokoro.n) == (1, 1)
    assert preload.loaded() == {"stt": True, "natural": True}


def test_concurrent_first_uses_load_once(fake):
    whisper, _ = fake
    ts = [threading.Thread(target=stt._get_model) for _ in range(4)]
    preload.on_key_down()
    for t in ts:
        t.start()
    for t in ts:
        t.join(3)
    assert whisper.n == 1


def test_the_natural_voice_only_when_it_will_speak(fake, monkeypatch):
    _, kokoro = fake
    monkeypatch.setattr(preload, "_speaks_natural", lambda: False)
    preload.on_turn_start()
    preload.wait_idle(2)
    assert kokoro.n == 0


def test_wake_on_loads_whisper_at_startup_as_before(fake, monkeypatch):
    whisper, kokoro = fake
    monkeypatch.setattr(preload, "_wake_wanted", lambda: True)
    preload.startup()
    preload.wait_idle(2)
    assert (whisper.n, kokoro.n) == (1, 0)


def test_setting_off_loads_everything_at_startup_as_before(fake, monkeypatch):
    whisper, kokoro = fake
    app_settings.save({preload.SETTING: False})
    preload.startup()
    preload.wait_idle(2)
    assert (whisper.n, kokoro.n) == (1, 1)


def test_the_hooks_are_where_the_user_starts():
    from backend import main
    from backend.companion import routes, session, wake

    assert "preload.on_key_down()" in inspect.getsource(routes.listen_start)
    assert "preload.on_turn_start()" in inspect.getsource(session.handle)
    assert "preload.startup()" in inspect.getsource(main._preload_voice_pipeline)
    assert "_get_model()" not in inspect.getsource(main._preload_voice_pipeline)
    # The main window's push-to-talk and live conversation: as the recording starts.
    assert inspect.getsource(main.voice_session).count("preload.on_key_down()") == 1
    assert inspect.getsource(main.live_turn).count("preload.on_key_down()") == 1
    # Wake word switched on later: Whisper loads then, not on the first "Hey".
    assert "preload.stt_soon()" in inspect.getsource(wake.WakeListener.start)
