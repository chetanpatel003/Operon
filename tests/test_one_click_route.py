"""One way to click in the shell. A plain click used to have its own: no click count, and never a look at which app is in
front. Now it is the pointer's click, and says when it wasn't sent because another app was in front. Fakes only."""

from __future__ import annotations

import pytest

from backend.companion import escalate, platform
from backend.companion.autopilot import errors
from backend.companion.platform.base import NotAttempted
from backend.companion.platform.shell import ShellClient


def _shell(monkeypatch, reply):
    s, sent = object.__new__(ShellClient), []
    s._receipt = None
    monkeypatch.setattr(s, "request", lambda op, **a: sent.append((op, a)) or reply)
    return s, sent


def test_the_click_names_its_app_and_an_old_call_without_one_still_works(monkeypatch):
    s, sent = _shell(monkeypatch, {"ok": True})
    assert s.input("click", x=1, y=2, pid=70) and s.input("click", x=1, y=2)
    assert sent == [("click", {"x": 1.0, "y": 2.0, "pid": 70}), ("click", {"x": 1.0, "y": 2.0})]


def test_a_click_that_was_never_posted_is_told_apart_from_one_that_failed(monkeypatch):
    s, _ = _shell(monkeypatch, {"ok": False, "click": {"posted": False}})
    with pytest.raises(NotAttempted):
        s.input("click", x=1, y=2, pid=70)
    s, _ = _shell(monkeypatch, {"ok": False, "error": "no reply"})  # it may have gone: never sent again
    assert s.input("click", x=1, y=2, pid=70) is False


class Shell:
    """The shell: `behind` presses are answered "another app is in front", then the window is there."""

    def __init__(self, behind=0, comes=True):
        self.calls, self.behind, self.comes, self.raised = [], behind, comes, 0

    def input(self, kind, **a):
        self.calls.append(a)
        if a.get("pid") and self.behind:
            raise NotAttempted("another app is in front")
        return True

    def bring(self, P, scope, check):
        self.raised += 1
        if self.comes:
            self.behind = 0
        return self.comes


async def _click(monkeypatch, shell, halted="", **kw):
    from backend.companion.autopilot.desktop.driver import DesktopDriver

    d = object.__new__(DesktopDriver)
    d.scope = type("S", (), {"window": {"pid": 70, "hwnd": 7}})()
    monkeypatch.setattr(d, "_halted", lambda: halted, raising=False)
    monkeypatch.setattr(escalate, "bring_forward", shell.bring)
    return await d._press_at(shell, 10, 20, **kw)


async def test_a_window_in_front_gets_one_press(monkeypatch):
    s = Shell()
    assert await _click(monkeypatch, s) and s.calls == [{"x": 10, "y": 20, "pid": 70}] and not s.raised


async def test_a_window_behind_is_raised_and_pressed_once(monkeypatch):
    s = Shell(behind=1)
    assert await _click(monkeypatch, s) and s.raised == 1 and len(s.calls) == 2  # the first was never posted


async def test_a_window_that_wont_come_forward_is_clicked_as_before(monkeypatch):
    """No new refusal: a click on a window that shows behind another one worked, and still does."""
    s = Shell(behind=1, comes=False)
    assert await _click(monkeypatch, s) and s.calls == [{"x": 10, "y": 20, "pid": 70}, {"x": 10, "y": 20}]


async def test_nothing_is_raised_or_pressed_after_stop(monkeypatch):
    s = Shell(behind=1)
    assert not await _click(monkeypatch, s, halted=errors.STOPPED) and s.raised == 0 and len(s.calls) == 1


async def test_a_click_that_failed_is_never_sent_again(monkeypatch):
    s = Shell()
    s.input = lambda kind, **a: s.calls.append(a) or False
    assert not await _click(monkeypatch, s) and len(s.calls) == 1
