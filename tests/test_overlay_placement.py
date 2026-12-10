"""Where a guided step really lands on a scaled Windows display.

The overlay places a mark inside the screenshot it belongs to
(frontend/companion.js, shotPoint): monitor.x + x * monitor.w / shot.w, in
physical pixels. A mark's x/y/w/h are therefore screenshot pixels and must
reach the overlay unchanged; converting them as screen points scaled every
ring a second time, so it appeared far from the control it named.
"""

from __future__ import annotations

import copy

import pytest

from companion_replay import Replay, controls_in_prompt, reset_state
from test_platform_windows import MIXED


@pytest.fixture
def replay(monkeypatch, tmp_path):
    yield Replay(monkeypatch, tmp_path)
    reset_state()  # F221: the last test's walkthrough, and its watch


def _walk(replay, display: int, name: str):
    """One guided turn on that display, as the overlay receives it."""
    snap = copy.deepcopy(MIXED)
    if display == 1:
        snap["monitor"] = snap["monitors"][1]
        snap["cursor"] = [2140, 320]
        snap["window"] = snap["under"] = snap["app_windows"][1]

    def reply(prompt_text):
        c = next(c for c in controls_in_prompt(prompt_text) if c["name"] == name)
        return f'step(1, 1)\nsay("Click {name}.")\ntarget(#{c["id"]}, "{name}")'

    r = replay.run(snap, f"walk me through using the {name} button", reply)
    return [replay.platform.to_overlay(e) for e in r.events]


def _drawn_at(shot, mark):
    """companion.js shotPoint/shotRect, in physical pixels."""
    m = shot["monitor"]
    sx, sy = m["w"] / shot["w"], m["h"] / shot["h"]
    return [m["x"] + mark["x"] * sx, m["y"] + mark["y"] * sy, mark["w"] * sx, mark["h"] * sy]


# The controls' real places in physical pixels: the 150% laptop, then the 100% monitor.
CASES = [(0, "Save", [180, 75, 90, 30]), (1, "Equals", [2100, 300, 80, 40])]


@pytest.mark.parametrize("display,name,real", CASES)
def test_the_ring_is_drawn_on_the_control(replay, display, name, real):
    events = _walk(replay, display, name)
    shot = next(e for e in events if e["type"] == "shot")
    for kind in ("mark", "target"):
        ev = next(e for e in events if e["type"] == kind)
        assert _drawn_at(shot, ev) == pytest.approx(real, abs=2), kind


@pytest.mark.parametrize("display,name,real", CASES)
def test_the_targets_screen_rect_reaches_the_overlay_in_physical_pixels(replay, display, name, real):
    """companion.js compares the user's (physical) click with it."""
    events = _walk(replay, display, name)
    for kind in ("mark", "target"):
        ev = next(e for e in events if e["type"] == kind)
        assert ev["screen"] == pytest.approx(real, abs=2), kind
