"""OCULIZ_TEST_AUDIO_FILE (backend/voice/fake_input.py): the wake listener
hears a file instead of the microphone, for scripts/idle_cost.py and the
wake clips. Only with the fake brain and never in a packaged build;
otherwise ignored with a warning. No release path sets it."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from backend.companion import wake
from backend.voice import fake_input

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def wav(tmp_path):
    """1 s of quiet, 1.2 s of a loud tone (a 'burst'), 1.5 s of quiet."""
    sr = fake_input.SAMPLE_RATE
    t = np.arange(int(1.2 * sr)) / sr
    audio = np.concatenate([np.full(sr, 0.0005, np.float32), (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32),
                            np.full(int(1.5 * sr), 0.0005, np.float32)])
    p = tmp_path / "burst.wav"
    fake_input.write_wav(str(p), audio)
    return str(p)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(fake_input, "_warned", False)


def test_with_the_fake_brain_the_file_is_used(monkeypatch, wav):
    monkeypatch.setenv(fake_input.TEST_SWITCH, wav)
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    assert fake_input.path() == wav


@pytest.mark.parametrize("brain", [None, "0"])
def test_without_the_fake_brain_it_is_ignored_with_a_warning(monkeypatch, caplog, wav, brain):
    monkeypatch.setenv(fake_input.TEST_SWITCH, wav)
    if brain is None:
        monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    else:
        monkeypatch.setenv("OCULIZ_FAKE_BRAIN", brain)
    with caplog.at_level(logging.WARNING, logger="oculiz.voice"):
        assert fake_input.path() is None
    assert "without OCULIZ_FAKE_BRAIN=1: ignored, using the microphone" in caplog.text


def test_a_packaged_build_ignores_it_even_with_the_fake_brain(monkeypatch, caplog, wav):
    monkeypatch.setenv(fake_input.TEST_SWITCH, wav)
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with caplog.at_level(logging.WARNING, logger="oculiz.voice"):
        assert fake_input.path() is None
    assert "in a packaged build: ignored, using the microphone" in caplog.text


def test_off_by_default(monkeypatch):
    monkeypatch.delenv(fake_input.TEST_SWITCH, raising=False)
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    assert fake_input.path() is None


def test_only_16k_mono_16_bit(tmp_path):
    import wave

    p = tmp_path / "stereo.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\0\0" * 200)
    with pytest.raises(ValueError):
        fake_input.read_wav(str(p))


def test_the_stream_plays_in_real_time_and_loops(wav):
    got = []
    s = fake_input.FileStream(wav, lambda d, n, t, st: got.append(d.shape), 480)
    t0 = time.monotonic()
    s.start()
    time.sleep(0.6)
    s.stop()
    elapsed = time.monotonic() - t0
    # 30 ms blocks: about 20 in 0.6 s, not the whole 3.7 s file at once.
    assert 10 <= len(got) <= int(elapsed / 0.03) + 3
    assert got[0] == (480, 1)


def test_the_listener_hears_the_file_without_a_microphone(monkeypatch, wav):
    monkeypatch.setenv(fake_input.TEST_SWITCH, wav)
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    monkeypatch.setitem(sys.modules, "sounddevice", None)  # importing it would fail: never opened
    monkeypatch.setattr(wake.WakeListener, "_paused", lambda self: False)
    # a tone isn't a voice: the speech detector (18 Dec) rightly drops it before the check, and this test is about the file
    monkeypatch.setattr(wake, "has_speech", lambda audio: True)
    heard = []
    done = threading.Event()

    def check(self, audio):
        heard.append(audio.size / fake_input.SAMPLE_RATE)
        done.set()

    monkeypatch.setattr(wake.WakeListener, "_check", check)
    lis = wake.WakeListener()
    lis.start()
    try:
        assert done.wait(8), "the burst never reached the wake check"
        assert lis.running and lis.device == "test audio file" and lis.error is None
    finally:
        lis.stop()
        # Wait for both threads: they must not outlive the patches (or touch the next test).
        lis._thread.join(3)
        for t in threading.enumerate():
            if t.name == "oculiz-wake-stt":
                t.join(3)
    assert not lis._thread.is_alive()
    assert 1.0 <= heard[0] <= 3.0  # the tone, with its pre-roll and trailing quiet


def test_no_release_path_sets_it():
    """Only the switch's module and the idle-cost script may name it; never the
    build scripts, run scripts, the shell, the frontend, CI or the spec."""
    out = subprocess.run(["git", "grep", "-l", fake_input.TEST_SWITCH, "--", ".", ":!tests/", ":!*.md"],
                         cwd=ROOT, capture_output=True, text=True)
    assert set(out.stdout.split()) <= {"backend/voice/fake_input.py", "scripts/idle_cost.py"}
    for f in ["build_exe.ps1", "run.sh", "run.ps1", "run_server.py", "oculiz-backend.spec",
              "Oculiz_MacOS/build_mac.sh", "src-tauri/src/main.rs"]:
        p = ROOT / f
        if p.exists():
            assert fake_input.TEST_SWITCH not in p.read_text(encoding="utf-8", errors="ignore"), f
