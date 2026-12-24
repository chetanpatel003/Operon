"""Bug 15: the engine's doctor read the microphone its own way and called "macOS hasn't asked yet" missing. Every
permission has one reader, macos.permissions(), and the doctor says each state as Settings → Companion does."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend import screen
from backend.companion import macos, platform
from backend.companion.engine import doctor
from backend.companion.platform import diag
from permission_guard import other_readers

GOOD = {"accessibility": True, "screen_recording": True, "microphone": "allowed"}


def rows(monkeypatch, health) -> dict:
    def read():
        if isinstance(health, Exception):
            raise health
        return health

    monkeypatch.setattr(platform, "get", lambda: SimpleNamespace(name="mac", health=read))
    return {c["check"]: c for c in doctor.permissions()}


@pytest.mark.parametrize("state,ok,has,hasnt", [
    ("allowed", True, "allowed", "System Settings"),
    ("denied", False, "System Settings → Privacy & Security → Microphone", "Ask macOS now"),
    ("undecided", None, "Ask macOS now", "System Settings"),
    ("unknown", None, "couldn't check", "Turn on"),
])
def test_each_microphone_state_has_its_own_row(monkeypatch, state, ok, has, hasnt):
    row = rows(monkeypatch, {**GOOD, "microphone": state})["microphone"]
    assert row["ok"] is ok and has in row["line"] and hasnt not in row["line"]
    assert ("missing" in row["line"]) is (state == "denied")


@pytest.mark.parametrize("key", ["accessibility", "screen_recording", "microphone"])
@pytest.mark.parametrize("health", [None, {}, RuntimeError("no")])
def test_a_permission_that_cannot_be_read_is_couldnt_check_never_missing(monkeypatch, key, health):
    row = rows(monkeypatch, health)[key]
    assert row["ok"] is None and "couldn't check" in row["line"] and "missing" not in row["line"]


@pytest.mark.parametrize("key", ["accessibility", "screen_recording"])
def test_one_unread_permission_leaves_the_others_alone(monkeypatch, key):
    r = rows(monkeypatch, {**GOOD, key: None})
    assert r.pop(key)["ok"] is None and all(x["ok"] is True for x in r.values())


def test_the_doctor_never_asks_macos(monkeypatch):
    monkeypatch.setattr(macos, "request_microphone", lambda: pytest.fail("the doctor asked for the microphone"))
    rows(monkeypatch, {**GOOD, "microphone": "undecided"})


def test_the_button_the_doctor_names_is_the_one_settings_shows():
    from pathlib import Path

    js = (Path(__file__).resolve().parent.parent / "frontend" / "extras.js").read_text(encoding="utf-8")
    assert f">{doctor.ASK_BUTTON}</button>" in js


@pytest.mark.parametrize("read,permitted", [(True, True), (False, False), (None, True)])
def test_screen_capture_asks_the_one_reader(monkeypatch, read, permitted):
    monkeypatch.setattr(screen.sys, "platform", "darwin")
    monkeypatch.setattr(macos, "screen_recording_allowed", lambda: read)
    assert screen.capture_permitted() is permitted


@pytest.mark.parametrize("read,code", [(False, 2), (None, 1), (True, 1)])
def test_the_diagnostic_stops_only_when_accessibility_is_off(monkeypatch, read, code):
    monkeypatch.setattr(macos, "accessibility_allowed", lambda: read)
    monkeypatch.setattr(macos, "_list_windows", lambda: [])
    assert diag.dump("Nothing") == code  # 1: it went on to look for the window


def test_only_macos_py_reads_a_permission():
    assert other_readers() == [], "Read permissions through macos.permissions() (P.health()):\n" + "\n".join(
        other_readers())


def test_the_guard_names_a_planted_reader(tmp_path):
    d = tmp_path / "backend"
    d.mkdir()
    (d / "bad.py").write_text('"""AVFoundation is only mentioned here."""\nfrom AVFoundation import AVMediaTypeAudio\n'
                              'import Quartz\nQuartz.CGPreflightScreenCaptureAccess()\n'
                              'getattr(x, "AXIsProcessTrusted")()\n', encoding="utf-8")
    assert other_readers(tmp_path) == ["backend/bad.py:2: AVFoundation",
                                       "backend/bad.py:4: CGPreflightScreenCaptureAccess",
                                       "backend/bad.py:5: AXIsProcessTrusted"]
