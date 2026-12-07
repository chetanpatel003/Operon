"""OCULIZ_TEST_CLOCK (backend/testclock.py): moves Oculiz's clock forward for
the day-long waits (the 30-day trash card, its 7-day snooze, the 30-day undo
journal). Only with the fake brain, never in a packaged build; otherwise
ignored with a warning. No release path sets it."""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from pathlib import Path

import pytest

from backend import testclock

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(testclock, "_warned", False)


def test_with_the_fake_brain_it_moves_the_clock(monkeypatch):
    monkeypatch.setenv(testclock.TEST_SWITCH, "86400")
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    assert abs(testclock.now() - (time.time() + 86400)) < 5


@pytest.mark.parametrize("brain", [None, "0"])
def test_without_the_fake_brain_it_is_ignored(monkeypatch, caplog, brain):
    monkeypatch.setenv(testclock.TEST_SWITCH, "86400")
    if brain is None:
        monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    else:
        monkeypatch.setenv("OCULIZ_FAKE_BRAIN", brain)
    with caplog.at_level(logging.WARNING, logger="oculiz"):
        assert testclock.offset() == 0.0
    assert "without OCULIZ_FAKE_BRAIN=1: ignored" in caplog.text


def test_a_packaged_build_ignores_it(monkeypatch, caplog):
    monkeypatch.setenv(testclock.TEST_SWITCH, "86400")
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with caplog.at_level(logging.WARNING, logger="oculiz"):
        assert testclock.offset() == 0.0
    assert "in a packaged build: ignored" in caplog.text


def test_no_release_path_sets_it():
    out = subprocess.run(["git", "grep", "-l", testclock.TEST_SWITCH, "--", ".", ":!tests/", ":!*.md"],
                         cwd=ROOT, capture_output=True, text=True)
    assert set(out.stdout.split()) <= {"backend/testclock.py"}
    for f in ["build_mac.sh", "build_exe.ps1", "run.sh", "run.ps1", "run_server.py", "oculiz-backend.spec",
              "Oculiz_MacOS/build_mac.sh"]:
        p = ROOT / f
        if p.exists():
            assert testclock.TEST_SWITCH not in p.read_text(encoding="utf-8", errors="ignore"), f
