"""Bug 164: now and then one test asked for a real picture of the screen. A finished task looks for its last window for a
moment on a thread of its own (late_windows). It asked for the platform just after the test had taken its fake one away,
found none, and began to make the real one. The next test installed its own fake meanwhile, and the thread then put the
real platform over it: that test ran on the real computer."""

from __future__ import annotations

import threading
from types import SimpleNamespace as N

import pytest

from backend.companion import platform
from backend.companion.engine import late_windows
from backend.companion.platform.base import NoPlatform, Windows


@pytest.fixture
def none_yet():
    prev = platform.install(None)
    yield
    platform.install(prev)


def test_a_platform_put_in_while_the_default_is_made_stays(none_yet, monkeypatch):
    making, go_on, got = threading.Event(), threading.Event(), []

    def slow():
        making.set()
        go_on.wait(2)
        return NoPlatform()
    monkeypatch.setattr(platform, "_default", slow)
    t = threading.Thread(target=lambda: got.append(platform.get()))
    t.start()
    assert making.wait(2)
    mine = NoPlatform()
    putting = threading.Thread(target=platform.install, args=(mine,))
    putting.start()
    putting.join(0.1)  # it may wait for the default to be made; it is never undone by it
    go_on.set()
    t.join(2)
    putting.join(2)
    assert platform.get() is mine


def test_two_at_once_get_the_same_one(none_yet, monkeypatch):
    both, got = threading.Barrier(2), []
    monkeypatch.setattr(platform, "_default", NoPlatform)

    def ask():
        both.wait(2)
        got.append(platform.get())
    ts = [threading.Thread(target=ask) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(2) for t in ts]
    assert got[0] is got[1] is platform.get()


class Screen(NoPlatform):
    def __init__(self):
        self.looks = 0

    def windows(self, area=None, point=None):
        self.looks += 1
        return Windows(front={}, stack=[], popups=[], displays=[])


def test_a_finished_task_looks_only_at_the_screen_it_worked_on(monkeypatch):
    monkeypatch.setattr(late_windows, "SETTLE_S", 0.3)
    first, second = Screen(), Screen()
    prev = platform.install(first)
    try:
        window = {"hwnd": 1, "pid": 2, "rect": [0, 0, 10, 10]}
        driver = N(scope=N(window=window, already_open=set()), host=None)
        late = late_windows.LateWindows(N(opened_windows=set()), driver, late_windows.time.monotonic())
        platform.install(second)
        late.start()._thread.join(2)
        assert first.looks and not second.looks
    finally:
        platform.install(prev)
