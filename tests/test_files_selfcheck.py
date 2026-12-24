"""Phase 8: the bundled backend's Files smoke check (`run_server.py --self-check files`): pypdf, Pillow and
psutil each do one real thing in a temp folder and, on a Mac, every permission can be read; exit 0 and one JSON line."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_self_check_runs_from_source():
    r = subprocess.run([sys.executable, "run_server.py", "--self-check", "files"], cwd=ROOT, capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])["files_self_check"]
    assert {"pdf_merge", "image_convert", "memory_read"} <= set(got)
    assert ("permissions_read" in got) is (sys.platform == "darwin")  # only a Mac has permissions to read
    assert {k: v for k, v in got.items() if v is not True} == {}


@pytest.mark.mac_only
@pytest.mark.parametrize("key,state,readable", [
    *((k, s, s is not None) for k in ("accessibility", "screen_recording") for s in (True, False, None)),
    *(("microphone", s, s != "unknown") for s in ("allowed", "denied", "undecided", "unknown")),
])
def test_a_permission_passes_when_it_can_be_read_whatever_it_is_set_to(monkeypatch, capsys, key, state, readable):
    """The check is about the bundle (a missing framework makes a permission unreadable), not the user's settings."""
    from backend.companion import macos
    from backend.companion.platform import selfcheck

    states = {"accessibility": True, "screen_recording": True, "microphone": "allowed", key: state}
    monkeypatch.setattr(macos, "permissions", lambda: states)
    code = selfcheck.files_check()
    got = json.loads(capsys.readouterr().out.splitlines()[-1])["files_self_check"]["permissions_read"]
    assert (code, got) == ((0, True) if readable else (1, f"failed: {key}"))
