"""Bug 49: the engine's check ended "All set." whenever nothing was marked FIX, with "?" rows ("couldn't check") above
it, while Settings didn't say all set for the same permissions. One function decides it for both: every row is OK."""

from __future__ import annotations

import pytest

from backend.companion import platform
from backend.companion.engine import doctor
from test_permission_states import node, settings

GOOD = {"accessibility": True, "screen_recording": True, "microphone": "allowed"}
STATES = [(GOOD, True), ({**GOOD, "accessibility": None}, False), ({**GOOD, "microphone": "unknown"}, False),
          ({**GOOD, "microphone": "undecided"}, False), ({**GOOD, "screen_recording": False}, False), ({}, False)]


def _rows(*oks):
    return [{"check": str(i), "ok": ok, "line": f"line {i}"} for i, ok in enumerate(oks)]


def _last(*oks) -> str:
    rows = _rows(*oks)
    return doctor.text({"ok": False not in oks, "checks": rows}).splitlines()[-1]


def test_the_last_line_says_all_set_only_when_every_row_is_ok():
    assert _last(True, True) == "All set."
    assert _last(True, None) == "Nothing to fix. Read the lines marked ?."
    assert _last(True, None, False) == _last(False) == "Fix the lines marked FIX, then run the doctor again."


@pytest.fixture
def mac(monkeypatch):
    def be(health):
        monkeypatch.setattr(platform, "get", lambda: type("P", (), {"name": "mac", "health": lambda self: health})())
    return be


@pytest.mark.parametrize("health, all_set", STATES)
def test_settings_gets_the_same_answer_as_the_check(mac, health, all_set):
    from backend.companion import routes

    mac(health)
    assert doctor.all_set(doctor.permissions()) is all_set
    assert routes.permissions()["all_set"] is all_set


@node
@pytest.mark.parametrize("health, all_set", STATES)
def test_settings_heading_says_what_the_backend_decided(tmp_path, health, all_set):
    _, head, _ = settings(tmp_path, **health)
    assert ("all set" in head) is all_set


@node
def test_the_page_doesnt_work_it_out_itself(tmp_path):
    _, head, _ = settings(tmp_path, **{**GOOD, "all_set": False})
    assert "all set" not in head
