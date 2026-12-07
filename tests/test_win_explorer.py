"""F54: Explorer's front folder on Windows, read only (Shell.Application).
The choice is tested on a HAND-WRITTEN fixture (not recorded on a PC);
the Windows tester checks it on a real one."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.companion.platform import win_explorer

FIX = json.loads((Path(__file__).parent / "fixtures" / "win-explorer-windows.json").read_text(encoding="utf-8"))


def test_the_fixture_says_it_is_hand_written():
    assert FIX["hand_written"] is True and "HAND-WRITTEN" in FIX["about"]


@pytest.mark.parametrize("case", FIX["cases"], ids=[c["id"] for c in FIX["cases"]])
def test_pick(case):
    assert win_explorer.pick(case["windows"], case["z_order"], case["foreground"]) == case["want"]


def test_a_recorded_source_never_reads_the_real_explorer():
    from backend.companion.platform.win import WinPlatform

    class Recorded:
        pass

    assert WinPlatform(src=Recorded()).front_folder() is None


def test_a_failing_read_is_none(monkeypatch):
    def boom():
        raise OSError("no COM here")

    monkeypatch.setattr(win_explorer, "read_windows", boom)
    assert win_explorer.front_folder() is None


def test_the_reader_only_reads():
    """Read only: the reader uses Windows() and each window's HWND, FullName and
    Document.Folder.Self.Path; it never navigates, opens or quits anything."""
    src = Path(win_explorer.__file__).read_text(encoding="utf-8")
    body = src[src.index("def read_windows"):src.index("def z_order")]
    for verb in ("Navigate", "Open", "Quit", "Explore", "ShellExecute", "InvokeVerb", "Refresh"):
        assert f".{verb}" not in body, verb
