"""macOS branch of backend/live.py's foreground-window label."""

import sys

import pytest

from backend import live


def test_parse_lsappinfo_name_strips_key_and_quotes():
    assert live._parse_lsappinfo_name('"LSDisplayName"="iTerm2"') == "iTerm2"


def test_parse_lsappinfo_name_returns_empty_for_unexpected_output():
    assert live._parse_lsappinfo_name("") == ""
    assert live._parse_lsappinfo_name("garbage without an equals sign") == ""


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only — shells out to lsappinfo")
def test_active_window_title_returns_frontmost_app_name_on_macos():
    # Real call, no mocks: whatever app is frontmost while the test runs, the
    # label must be a non-empty human-readable name rather than the "" that
    # the Windows-only ctypes path silently falls back to on this platform.
    assert live._active_window_title() != ""
