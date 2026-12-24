"""P6: sleep, restart, shut down, sign out and lock. Only after the card and
its countdown (act.py), and never in a test or with the fake brain: the real
functions refuse there (T13).

macOS asks System Events to restart, shut down or sign out, so apps can still
stop it to save work; sleep is `pmset sleepnow`. Windows is `shutdown`
without /f, for the same reason."""

from __future__ import annotations

import os
import sys

from ...same_name import fold
from ... import testclock
from . import proc
from .files import FilesError

ACTIONS = ("sleep", "restart", "shut_down", "sign_out")
_MAC_SCRIPTS = {"restart": 'tell application "System Events" to restart',
                "shut_down": 'tell application "System Events" to shut down',
                "sign_out": 'tell application "System Events" to log out'}
_WIN_FLAGS = {"restart": ["/r", "/t", "0"], "shut_down": ["/s", "/t", "0"], "sign_out": ["/l"]}


def _fence() -> None:
    if "pytest" in sys.modules or os.environ.get("OCULIZ_FAKE_BRAIN") == "1" or os.environ.get(testclock.TEST_SWITCH):
        raise FilesError("refused", "Power actions are switched off in a test run.")


def _do(action: str, os_name: str) -> None:
    _fence()
    from ..terminal import programs

    if action not in ACTIONS:
        raise FilesError("refused", "I don't do that.")
    if os_name == "win":
        if action == "sleep":
            import ctypes

            if not ctypes.windll.powrprof.SetSuspendState(0, 0, 0):
                raise FilesError("failed", "Windows didn't go to sleep.")
            return
        r = proc.run([programs.path("shutdown", win=True), *_WIN_FLAGS[action]], timeout=20)
        if r.returncode != 0:
            raise FilesError("failed", "Windows didn't do it.")
        return
    if action == "sleep":
        if proc.run([programs.path("pmset"), "sleepnow"], timeout=20).returncode != 0:
            raise FilesError("failed", "Your Mac didn't go to sleep.")
        return
    from . import recipes

    try:
        recipes._osa(_MAC_SCRIPTS[action], timeout=20)
    except recipes.RecipeError as e:
        raise FilesError("failed", e.message) from e


def _lock(os_name: str) -> None:
    _fence()
    import ctypes

    if os_name == "win":
        if not ctypes.windll.user32.LockWorkStation():
            raise FilesError("failed", "Windows didn't lock the screen.")
        return
    try:
        login = ctypes.CDLL("/System/Library/PrivateFrameworks/login.framework/Versions/Current/login")
        login.SACLockScreenImmediate()
    except (OSError, AttributeError) as e:
        raise FilesError("failed", "I couldn't lock the screen: use Control-Command-Q.") from e


def _open_apps(os_name: str) -> list[str]:
    """The apps with a window or a Dock icon, by name."""
    if os_name == "win":
        from .win_explorer import window_apps

        return window_apps()
    from AppKit import NSWorkspace

    return [str(a.localizedName() or "") for a in NSWorkspace.sharedWorkspace().runningApplications()
            if a.activationPolicy() == 0]


def open_apps(os_name: str) -> list[str] | None:
    """For the card; None when they can't be listed (the card then says nothing about them)."""
    try:
        names = _open_apps(os_name)
    except Exception:  # noqa: BLE001: a card must still show
        return None
    skip = {"finder", "oculiz", "explorer", ""}
    return sorted({n for n in names if fold(n) not in skip}, key=str.lower)


def act(action: str, os_name: str) -> dict:
    _do(action, os_name)
    return {"op": "none", "action": action}
