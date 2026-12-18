"""Phase 5, step (a): the check before any retry. After an action, a fresh
look says done, failed (nothing changed, the control still there and
enabled) or unsure. Only failed may retry. Offline."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import escalate
from backend.companion.escalate import DONE, FAILED, UNSURE, Look
from backend.companion.platform import fingerprint

BUTTON = {"kind": "button", "name": "Export…", "rect": [100, 100, 80, 24], "enabled": True, "path": ["window", "toolbar"]}
DARK = {"kind": "radio", "name": "Dark", "rect": [300, 200, 80, 60], "enabled": True, "path": ["window", "group"]}
FIELD = {"kind": "edit", "name": "Email", "rect": [100, 300, 200, 24], "enabled": True, "path": ["window", "form"]}
OTHER = {"kind": "button", "name": "Help", "rect": [10, 10, 20, 20], "enabled": True, "path": ["window"]}


def fp(c):
    return fingerprint.fingerprint(c)


def look(*controls, windows=(1,), front=1, focused=None, ok=True):
    return Look(controls=[dict(c) for c in controls], windows=tuple(windows), front=front, focused=focused, ok=ok)


BEFORE = look(BUTTON, DARK, FIELD, OTHER)


def test_done_when_the_target_changes_state():
    after = look(BUTTON, dict(DARK, state=["selected"]), FIELD, OTHER)
    assert escalate.judge(BEFORE, after, fp(DARK), "click").result == DONE


def test_done_when_a_new_window_opens_or_the_front_window_changes():
    assert escalate.judge(BEFORE, look(BUTTON, DARK, FIELD, OTHER, windows=(1, 2)), fp(BUTTON), "click").reason == "window"
    assert escalate.judge(BEFORE, look(BUTTON, DARK, FIELD, OTHER, front=7), fp(BUTTON), "click").result == DONE


def test_a_click_on_export_that_opens_a_sheet_is_done_not_unexpected():
    sheet = [{"kind": "button", "name": "Save", "rect": [400, 400, 80, 24], "enabled": True, "dialog": "sheet"},
             {"kind": "button", "name": "Cancel", "rect": [300, 400, 80, 24], "enabled": True, "dialog": "sheet"}]
    c = escalate.judge(BEFORE, look(BUTTON, DARK, FIELD, OTHER, *sheet), fp(BUTTON), "click")
    assert (c.result, c.reason) == (DONE, "sheet")


def test_an_alert_is_never_our_actions_result():
    alert = {"kind": "button", "name": "OK", "rect": [400, 400, 80, 24], "enabled": True, "dialog": "alert"}
    c = escalate.judge(BEFORE, look(BUTTON, DARK, FIELD, OTHER, alert, windows=(1, 9)), fp(BUTTON), "click")
    assert (c.result, c.reason) == (UNSURE, "alert")


def test_done_when_the_field_holds_the_value():
    c = escalate.judge(BEFORE, look(BUTTON, DARK, FIELD, OTHER), fp(FIELD), "set_value", "a@example.com", "a@example.com")
    assert (c.result, c.reason) == (DONE, "value")
    c = escalate.judge(BEFORE, look(BUTTON, DARK, FIELD, OTHER), fp(FIELD), "set_value", "a@example.com", "")
    assert c.result == FAILED


def test_done_when_focus_moves_onto_the_target():
    after = look(BUTTON, DARK, FIELD, OTHER, focused={k: FIELD[k] for k in ("kind", "name", "rect")})
    assert escalate.judge(BEFORE, after, fp(FIELD), "key").reason == "focus"


def test_failed_when_nothing_changed_and_the_control_is_still_there_and_enabled():
    c = escalate.judge(BEFORE, look(BUTTON, DARK, FIELD, OTHER), fp(BUTTON), "click")
    assert (c.result, c.reason) == (FAILED, "no_change")


@pytest.mark.parametrize("after, reason", [
    (look(DARK, FIELD, OTHER), "target_gone"),                                     # the target vanished, no window change
    (look(dict(BUTTON, enabled=False), DARK, FIELD, OTHER), "disabled"),
    (look(BUTTON, DARK, FIELD, dict(OTHER, name="Help me")), "other_change"),      # something else changed
    (look(ok=False), "unreadable"),
    (look(), "unreadable"),                                                        # nothing could be read
])
def test_unsure_otherwise(after, reason):
    c = escalate.judge(BEFORE, after, fp(BUTTON), "click")
    assert (c.result, c.reason) == (UNSURE, reason)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    async def sleep(self, s):
        self.t += s


def test_check_returns_done_as_soon_as_it_shows():
    clock = Clock()
    looks = iter([look(BUTTON, DARK, FIELD, OTHER), look(BUTTON, dict(DARK, state=["selected"]), FIELD, OTHER)])
    c = asyncio.run(escalate.check(lambda: next(looks), BEFORE, fp(DARK), "click", sleep=clock.sleep, clock=clock))
    assert c.result == DONE and c.ms == 500  # the second look, at 0.5 s


def test_check_never_waits_past_1_5_s_and_gives_the_last_verdict():
    clock = Clock()
    calls = []

    def unchanged():
        calls.append(clock.t)
        return look(BUTTON, DARK, FIELD, OTHER)

    c = asyncio.run(escalate.check(unchanged, BEFORE, fp(BUTTON), "click", sleep=clock.sleep, clock=clock))
    assert c.result == FAILED and calls == [0.2, 0.5, 1.0, 1.5] and c.ms == 1500
    assert escalate.CHECK_WITHIN_S == 1.5


def test_a_look_that_raises_is_unreadable():
    clock = Clock()

    def broken():
        raise RuntimeError("AX timed out")

    c = asyncio.run(escalate.check(broken, BEFORE, fp(BUTTON), "click", sleep=clock.sleep, clock=clock))
    assert (c.result, c.reason) == (UNSURE, "unreadable")


def test_the_host_looks_through_the_platform(monkeypatch):
    """host.look: the step's controls, every window id, the front window and focus."""
    from backend.companion import platform, session
    from backend.companion.platform.fake import FakePlatform

    win = {"hwnd": 1, "title": "Appearance", "process": "System Settings", "rect": [0, 0, 800, 600]}
    other = {"hwnd": 2, "title": "Export", "process": "System Settings", "rect": [100, 100, 300, 200]}
    snap = {"monitor": {"x": 0, "y": 0, "w": 1440, "h": 900}, "cursor": [50, 50], "window": win, "under": win,
            "app_windows": [win, other], "popup_windows": [], "elements": {"1": [[DARK]], "2": [[BUTTON]]},
            "focused": {"kind": "radio", "name": "Dark", "rect": DARK["rect"]}}
    prev = platform.install(FakePlatform(snap))
    try:
        prep = session.prepare(None, (50, 50), False)
        got = session.HOST.look(prep)
    finally:
        platform.install(prev)
    assert got.ok and got.front == 1 and set(got.windows) == {1, 2}
    assert "Dark" in {c["name"] for c in got.controls} and got.focused["name"] == "Dark"


# -- settle: the engine looks again itself, so an answer that waiting can't change is enough (live, 18 Dec) ----------------
def test_settle_stops_at_two_looks_that_agree():
    for after, kind, read, ms in ((look(DARK, FIELD, OTHER), "click", None, 500),                    # the target is gone
                                  (look(BUTTON, DARK, FIELD, OTHER), "set_value", lambda: "", 500),  # the text was ignored
                                  (look(BUTTON, DARK, FIELD, OTHER), "set_value", lambda: None, 1500),  # unreadable: wait
                                  (look(BUTTON, DARK, FIELD, OTHER), "click", None, 1500)):          # a slow app: wait
        clock = Clock()
        c = asyncio.run(escalate.check(lambda: after, BEFORE, fp(BUTTON if kind == "click" else FIELD), kind, "hi", read,
                                       sleep=clock.sleep, clock=clock, settle=True))
        assert (c.result != DONE, c.ms) == (True, ms)
