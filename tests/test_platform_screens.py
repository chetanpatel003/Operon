"""Step (d): full screen (F17) and two displays (F18).

The fixture tests skip with "fixture ... not recorded yet" until
`fullscreen-safari` and `two-displays-settings` are recorded (CLAUDE.md,
Companion replay tests); they are never faked. The other tests check the
pure logic (no snapshot)."""

from __future__ import annotations

import pytest

from backend.companion import prompt, session
from backend.companion.platform.base import Monitor, Windows, is_full_screen, mark_menu_bar_hidden
from companion_replay import Replay, controls_in_prompt


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


MON = Monitor(0, 0, 0, 1470, 956, 2.0, True)


# -- logic ---------------------------------------------------------------------------
def test_full_screen_means_the_window_covers_the_menu_bar_strip():
    assert is_full_screen([0, 0, 1470, 956], MON)
    assert not is_full_screen([0, 37, 1470, 919], MON)      # a maximised window, menu bar showing
    assert not is_full_screen([200, 100, 800, 600], MON)


def test_menu_bar_items_are_marked_hidden():
    els = [{"kind": "menuitem", "name": "File", "rect": [106, 0, 42, 36], "state": ["closed"]},
           {"kind": "menuitem", "name": "Bookmarks", "rect": [300, 0, 80, 36], "path": ["menubar:0", "n:4"]},
           {"kind": "menuitem", "name": "Open in tab", "rect": [300, 400, 120, 22], "path": ["menu:0", "n:2"]},
           {"kind": "button", "name": "Back", "rect": [10, 10, 30, 30]}]
    mark_menu_bar_hidden(els, MON)
    assert [("hidden" in (e.get("state") or [])) for e in els] == [True, True, False, False]
    assert "hidden" in prompt.control_line({**els[0], "id": 1})


def test_guide_is_told_how_to_handle_a_hidden_menu_bar():
    assert "Move the pointer to the top to show the menu bar." in prompt.SYSTEM


def test_the_guided_apps_display_is_picked():
    left, right = Monitor(0, 0, 0, 1470, 956, 2.0, True), Monitor(1, 1470, 0, 1920, 1080, 1.0, False)
    ss = {"app": "System Settings", "process": "system-settings", "rect": [1600, 100, 715, 839], "hwnd": 5, "display": 1}
    finder = {"app": "Finder", "process": "finder", "rect": [100, 100, 900, 500], "hwnd": 6, "display": 0}
    wins = Windows(front=finder, stack=[finder, ss], popups=[], displays=[left, right])
    assert session.pick_display(wins, "system-settings") is right
    assert session.pick_display(wins, "finder") is left
    assert session.pick_display(wins, "excel") is None


# -- F17: full-screen Safari (recorded) ----------------------------------------------
def test_full_screen_safari_hides_the_menu_bar(replay):
    snap = replay.fixture("fullscreen-safari")
    r = replay.run(snap, "how do I open a new tab", 'say("Press Command T.")')
    menu = [c for c in controls_in_prompt(r.prompt) if c["kind"] == "menuitem" and c["rect"][1] < 20]
    assert menu, "no menu-bar items in the recording"
    lines = [ln for ln in r.prompt.splitlines() if ln.startswith("[")]
    assert all("hidden" in ln for ln in lines if any(f'"{c["name"]}"' in ln and ln.startswith(f'[{c["id"]}]')
                                                      for c in menu))
    assert "Move the pointer to the top to show the menu bar." in r.calls[0]["system"]


# -- F18: System Settings opens on the second display (recorded) ----------------------
def test_guide_follows_the_window_to_the_other_display(replay):
    snap = replay.fixture("two-displays-settings")
    assert len(snap.get("monitors") or []) >= 2, "re-record with two displays"
    session.STATE.guide = session.Guide(task="turn on dark mode", app="system-settings",
                                        plan=["Open System Settings", "Pick Dark"], current=1)
    r = replay.run(snap, None, lambda p: 'step(2, 2)\nsay("Click Dark.")', continue_guide=True)
    follow = next((s for s in r.trace["steps"] if s["cmd"] == "follow"), None)
    assert follow is not None and follow["result"] == "moved"
    shot = r.first("shot")
    ss = next(w for w in snap["all_windows"] if w.get("app") == "System Settings")
    m = shot["monitor"]
    assert m["x"] <= ss["rect"][0] < m["x"] + m["w"]  # the look was taken on System Settings' display
