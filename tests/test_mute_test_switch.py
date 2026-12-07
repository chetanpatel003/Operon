"""OCULIZ_TEST_MUTE=1 silences spoken lines for headless runs (smoke
checks), but only with the fake brain on; alone it is ignored with a
warning. Lines still start and end in order. No release path sets it."""

from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path

import pytest

from backend.companion import speech
from backend.voice import mute, natural, tts

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def no_sound(monkeypatch):
    """Every way the backend makes sound, recorded instead of played."""
    played = []
    monkeypatch.setattr(speech.LineSpeaker, "_speak_sapi", lambda self, text: played.append(("sapi", text)))
    monkeypatch.setattr(speech.LineSpeaker, "_run_streamed", lambda self: played.append(("stream", "")))
    monkeypatch.setattr(natural, "stream_pcm", lambda text, stop=None: played.append(("natural", text)) or iter(()))
    monkeypatch.setattr(tts, "_ensure_worker", lambda: played.append(("tts", "")))
    monkeypatch.setattr(mute, "_warned", False)
    return played


def speak_two(monkeypatch, provider: str) -> tuple[list, speech.LineSpeaker]:
    monkeypatch.setattr(speech, "provider", lambda: provider)
    events = []
    s = speech.LineSpeaker(lambda kind, line_id: events.append((kind, line_id)))
    s.say("l1", "Hello there.")
    s.say("l2", "Second line.")
    s.finish()
    assert s.wait(5)
    return events, s


@pytest.mark.parametrize("provider", ["system", "natural", "openai"])
def test_with_the_fake_brain_lines_play_silently_in_order(monkeypatch, no_sound, provider):
    monkeypatch.setenv(mute.TEST_SWITCH, "1")
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    events, s = speak_two(monkeypatch, provider)
    assert s.provider == "muted"
    assert events == [("start", "l1"), ("end", "l1"), ("start", "l2"), ("end", "l2")]
    tts.speak("The main window's voice.")
    natural.play("The natural voice.", threading.Event())
    assert no_sound == []


@pytest.mark.parametrize("brain", [None, "0"])
def test_without_the_fake_brain_it_is_ignored_with_a_warning(monkeypatch, no_sound, caplog, brain):
    monkeypatch.setenv(mute.TEST_SWITCH, "1")
    if brain is None:
        monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    else:
        monkeypatch.setenv("OCULIZ_FAKE_BRAIN", brain)
    with caplog.at_level(logging.WARNING, logger="oculiz.voice"):
        events, s = speak_two(monkeypatch, "system")
    assert s.provider == "system" and no_sound == [("sapi", "Hello there."), ("sapi", "Second line.")]
    assert "ignored, speaking as normal" in caplog.text
    tts.speak("x")
    assert no_sound[-1] == ("tts", "")


def test_off_by_default(monkeypatch, no_sound):
    monkeypatch.delenv(mute.TEST_SWITCH, raising=False)
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    assert mute.muted() is False
    assert speak_two(monkeypatch, "system")[1].provider == "system"


def test_no_release_path_sets_it():
    """Only the switch's own module and tests may name it; never the build
    scripts, run scripts, the shell, the frontend, CI or the PyInstaller spec."""
    out = subprocess.run(["git", "grep", "-l", mute.TEST_SWITCH, "--", ".", ":!tests/", ":!*.md"],
                         cwd=ROOT, capture_output=True, text=True)
    named = set(out.stdout.split())
    untracked = ROOT / "backend" / "voice" / "mute.py"
    # scripts/idle_cost.py (F30) starts its own test backend with the fake brain: a test tool, not a release path.
    assert named <= {"backend/voice/mute.py", "scripts/idle_cost.py"} and mute.TEST_SWITCH in untracked.read_text(encoding="utf-8")
    for f in ["build_mac.sh", "build_exe.ps1", "run.sh", "run.ps1", "run_server.py", "oculiz-backend.spec",
              "Oculiz_MacOS/build_mac.sh"]:
        p = ROOT / f
        if p.exists():
            assert mute.TEST_SWITCH not in p.read_text(encoding="utf-8", errors="ignore"), f
