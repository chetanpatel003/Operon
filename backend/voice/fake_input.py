"""Test-only: OCULIZ_TEST_AUDIO_FILE=<wav> feeds the "Hey Oculiz" listener a
recorded file, looped in real time, instead of the microphone. No microphone
is opened, so there is no permission prompt: scripts/idle_cost.py measures
always-on cost with it, and the wake clips run through it.

Guarded like the mute test switch (voice/mute.py): it works only together with
OCULIZ_FAKE_BRAIN=1, and never in a packaged build (sys.frozen). Otherwise
it is ignored, with a warning, and the real microphone is used
(tests/test_fake_audio_switch.py).

The file: WAV, 16 kHz, mono, 16-bit PCM.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
import wave

import numpy as np

TEST_SWITCH = "OCULIZ_TEST_AUDIO_FILE"
SAMPLE_RATE = 16000
_warned = False


def _warn(why: str) -> None:
    global _warned
    if not _warned:
        _warned = True
        logging.getLogger("oculiz.voice").warning("%s is set %s: ignored, using the microphone", TEST_SWITCH, why)


def path() -> str | None:
    """The file to listen to instead of the microphone, or None."""
    value = os.environ.get(TEST_SWITCH)
    if not value:
        return None
    if getattr(sys, "frozen", False):
        _warn("in a packaged build")
        return None
    if os.environ.get("OCULIZ_FAKE_BRAIN") != "1":
        _warn("without OCULIZ_FAKE_BRAIN=1")
        return None
    return value


def read_wav(file: str) -> np.ndarray:
    """float32 mono samples at 16 kHz."""
    with wave.open(file, "rb") as w:
        if w.getframerate() != SAMPLE_RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{file}: needs 16 kHz mono 16-bit WAV")
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


def write_wav(file: str, audio: np.ndarray) -> None:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(file, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())


class FileStream:
    """Plays a file into `callback` the way sounddevice.InputStream does:
    (indata[frames, 1], frames, time, status), one block every blocksize /
    16 kHz seconds, looping. start/stop/abort/close like a stream, so
    voice/pa.py opens and closes it like any other."""

    def __init__(self, file: str, callback, blocksize: int, loop: bool = True) -> None:
        self.audio = read_wav(file)
        self.callback = callback
        self.blocksize = blocksize
        self.loop = loop
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.finished = threading.Event()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._play, daemon=True, name="oculiz-test-audio")
        self._thread.start()

    def _play(self) -> None:
        n = self.blocksize
        period = n / SAMPLE_RATE
        pos = 0
        next_at = time.monotonic()
        while not self._stop.is_set():
            if pos + n > self.audio.size:
                if not self.loop:
                    break
                pos = 0
            block = self.audio[pos:pos + n]
            pos += n
            self.callback(block.reshape(-1, 1), n, None, None)
            next_at += period
            delay = next_at - time.monotonic()
            if delay > 0:
                self._stop.wait(delay)
            else:
                next_at = time.monotonic()  # fell behind: don't burst to catch up
        self.finished.set()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)

    abort = stop

    def close(self) -> None:
        self.stop()
