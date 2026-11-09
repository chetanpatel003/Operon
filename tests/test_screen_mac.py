"""backend/screen.py — macOS Screen Recording permission preflight.

Without the permission, macOS's `screencapture` (what PIL.ImageGrab shells
out to) silently returns a wallpaper-only image and the OS shows its
"would like to record this computer's screen" alert on every launch. Oculiz
must detect the missing grant up front and say so, instead of nagging and
then sending a blank desktop to the model as "your screen".
"""

import sys

import pytest

from backend import screen

darwin_only = pytest.mark.skipif(sys.platform != "darwin", reason="macOS only — CoreGraphics preflight")


@darwin_only
def test_capture_permitted_reports_a_bool_via_coregraphics():
    assert isinstance(screen.capture_permitted(), bool)


@darwin_only
def test_capture_returns_none_when_not_permitted(monkeypatch):
    monkeypatch.setattr(screen, "capture_permitted", lambda: False)
    assert screen.capture_screenshot_b64() is None


def test_capture_permitted_is_true_off_macos(monkeypatch):
    monkeypatch.setattr(screen.sys, "platform", "win32")
    assert screen.capture_permitted() is True


def test_request_permission_is_a_no_op_off_macos(monkeypatch):
    monkeypatch.setattr(screen.sys, "platform", "win32")
    assert screen.request_permission() is True
