"""Phase 4, step (g), F38: a walkthrough task's app is the guided app (the
app of the control it guides to), not the window under the mouse; other
tasks take the front app. Offline, on the fake platform."""

from __future__ import annotations

import pytest

from backend.companion import session, tasks
from companion_replay import Replay, controls_in_prompt

SETTINGS = {"hwnd": 1, "title": "Appearance", "process": "System Settings", "app": "System Settings",
            "rect": [0, 0, 800, 700]}
CHAT = {"hwnd": 2, "title": "Chat", "process": "Claude", "app": "Claude", "rect": [820, 0, 600, 700]}
# System Settings is in front; the mouse rests over another app's window (Claude).
SNAP = {"platform": "test", "monitor": {"x": 0, "y": 0, "w": 1440, "h": 900, "scale": 1.0},
        "cursor": [1100, 300], "window": SETTINGS, "under": CHAT,
        "app_windows": [SETTINGS, CHAT], "popup_windows": [],
        "elements": {"1": [[{"kind": "radio", "name": "Dark", "rect": [300, 200, 80, 60], "enabled": True},
                            {"kind": "radio", "name": "Light", "rect": [200, 200, 80, 60], "enabled": True}]],
                     "2": [[{"kind": "button", "name": "New chat", "rect": [900, 100, 120, 30], "enabled": True}]]}}


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_a_walkthrough_is_in_the_guided_app_not_the_window_under_the_mouse(replay):
    def first(p):
        c = next(c for c in controls_in_prompt(p) if c["name"] == "Dark")
        return "\n".join(['plan(["Pick Dark"])', "step(1, 1)", 'say("Pick Dark.")', f'target(#{c["id"]}, "Dark")'])

    r = replay.run(SNAP, "walk me through turning on dark mode", first)
    g = session.STATE.guide
    assert g is not None and r.trace["profile"] == "guide"
    assert g.app == "System Settings" and g.rec.app == "System Settings"
    session.STATE.end_guide("done", "guide done")
    assert session.STATE.tasks.recent[-1].startswith('Guide: "walk me through turning on dark mode" in System Settings')


def test_other_tasks_take_the_front_app(replay):
    r = replay.run(SNAP, "what is this window?", 'say("It\'s the Appearance settings.")', look=True)
    assert r.trace["profile"] == "look"
    line = tasks.summary(session.STATE.tasks.active)  # F105: the task is still open after its answer
    assert "in System Settings" in line
    assert "Claude" not in line


def test_every_control_knows_the_app_it_came_from(replay):
    by_name = {c["name"]: c for c in replay.controls(SNAP)}
    assert by_name["Dark"]["app"] == "System Settings" and by_name["New chat"]["app"] == "Claude"
