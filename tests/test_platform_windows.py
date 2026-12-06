"""W1: Windows behind the interface. The OS speaks physical pixels; the
interface speaks logical points, display by display (each keeps its origin,
its size divided by its DPI scale); the overlay keeps speaking physical
pixels, converted at the edge (from_overlay / to_overlay in routes.py).

Offline: RecordedWinSource reports a recording the way Win32 / UI Automation
would (physical pixels), and the real WinPlatform converts it."""

from __future__ import annotations

import copy
import re

import pytest

from backend.companion import session, snapshot
from backend.companion.platform.base import Monitor
from backend.companion.platform.recorded import RecordedWinSource
from backend.companion.platform.win import DpiMap, WinPlatform
from companion_replay import Replay

# Two displays: a laptop panel at 150% (1920x1080 physical, 1280x720 logical)
# and an external monitor at 100% to its right.
MIXED = {
    "platform": "win32",
    "monitor": {"index": 0, "x": 0, "y": 0, "w": 1280, "h": 720, "scale": 1.5, "primary": True},
    "monitors": [{"index": 0, "x": 0, "y": 0, "w": 1280, "h": 720, "scale": 1.5, "primary": True},
                 {"index": 1, "x": 1920, "y": 0, "w": 1920, "h": 1080, "scale": 1.0, "primary": False}],
    "cursor": [110, 60],
    "window": {"title": "Notes", "process": "notepad.exe", "rect": [100, 40, 600, 400], "hwnd": 11},
    "under": {"title": "Notes", "process": "notepad.exe", "rect": [100, 40, 600, 400], "hwnd": 11},
    "app_windows": [{"title": "Notes", "process": "notepad.exe", "rect": [100, 40, 600, 400], "hwnd": 11},
                    {"title": "Calc", "process": "calc.exe", "rect": [2000, 100, 400, 300], "hwnd": 12}],
    "popup_windows": [],
    "elements": {"11": [[{"kind": "button", "name": "Save", "rect": [120, 50, 60, 20], "enabled": True, "state": []}]],
                 "12": [[{"kind": "button", "name": "Equals", "rect": [2100, 300, 80, 40], "enabled": True, "state": []}]]},
    "shot": None,
}


def _plat(snap=MIXED):
    return WinPlatform(RecordedWinSource(copy.deepcopy(snap)))


def test_displays_are_logical_and_never_overlap():
    mons = _plat().displays()
    assert [(m.x, m.y, m.w, m.h, m.scale) for m in mons] == [(0, 0, 1280, 720, 1.5), (1920, 0, 1920, 1080, 1.0)]
    a, b = mons
    assert a.x + a.w <= b.x  # mixed DPI: the 150% panel shrinks toward its own origin


def test_windows_and_controls_come_back_in_logical_points():
    p = _plat()
    wins = p.windows(point=(110, 60))
    assert wins.front["rect"] == [100, 40, 600, 400] and wins.front["display"] == 0
    assert [w["rect"] for w in wins.stack] == [[100, 40, 600, 400], [2000, 100, 400, 300]]
    assert [w["display"] for w in wins.stack] == [0, 1]
    assert wins.under["hwnd"] == 11
    mon = p.displays()[0]
    assert p.snapshot({"hwnd": 11}, (mon.x, mon.y, mon.w, mon.h))[0]["rect"] == [120, 50, 60, 20]
    assert p.snapshot({"hwnd": 12}, (1920, 0, 1920, 1080))[0]["rect"] == [2100, 300, 80, 40]
    assert p.element_at(150, 60)["name"] == "Save"
    assert p.cursor() == (110, 60)


def test_the_source_really_speaks_physical_pixels():
    src = RecordedWinSource(copy.deepcopy(MIXED))
    assert src.foreground()["rect"] == [150, 60, 900, 600]  # x1.5 on the 150% panel
    assert src.elements({"hwnd": 12}, None, 1, False)[0]["rect"] == [2100, 300, 80, 40]  # 100%: unchanged
    assert src.cursor() == (165, 90)


def test_a_click_goes_to_the_shell_in_physical_pixels():
    p = _plat()
    sent = []

    class Shell:
        def input(self, kind, **a):
            sent.append((kind, a["x"], a["y"]))
            return True

    p.shell = Shell()
    assert p.input("click", x=150, y=60) is True
    assert p.input("click", x=2140, y=320) is True
    assert sent == [("click", 225, 90), ("click", 2140, 320)]


def test_the_overlay_edge_converts_both_ways():
    p = _plat()
    # In: the overlay's monitor and cursor are physical.
    mon, cur, clicked = p.from_overlay({"index": 0, "x": 0, "y": 0, "w": 1920, "h": 1080, "scale": 1.5, "primary": True},
                                       [165, 90], {"x": 300, "y": 150, "on_target": False})
    assert (mon["w"], mon["h"], mon["scale"]) == (1280, 720, 1.5) and cur == [110.0, 60.0]
    assert (clicked["x"], clicked["y"], clicked["on_target"]) == (300, 150, False)  # screenshot pixels
    # Out: the click request, the shot and desktop rectangles go back to physical
    # pixels. Marks are screenshot pixels and pass through.
    ring = {"type": "mark", "kind": "ring", "x": 120.0, "y": 50.0, "w": 60.0, "h": 20.0, "line": "a"}
    assert p.to_overlay(ring) == ring
    arrow = {"type": "mark", "kind": "arrow", "x1": 100, "y1": 100, "x2": 1000, "y2": 50}
    assert p.to_overlay(arrow) == arrow
    target = p.to_overlay({"type": "target", "x": 120.0, "y": 50.0, "w": 60.0, "h": 20.0, "screen": [120, 50, 60, 20]})
    assert (target["x"], target["screen"]) == (120.0, [180, 75, 90, 30])
    assert p.to_overlay({"type": "input", "id": "i", "action": "click", "x": 150, "y": 60})["x"] == 225.0
    shot = p.to_overlay({"type": "shot", "w": 1280, "h": 720, "monitor": p.displays()[0].to_dict(),
                         "window": {"hwnd": 11, "rect": [100, 40, 600, 400]}})
    assert (shot["monitor"]["w"], shot["monitor"]["h"]) == (1920, 1080) and shot["window"]["rect"] == [150, 60, 900, 600]
    line = {"type": "line", "id": "a", "text": "hi"}
    assert p.to_overlay(line) is line


def test_capture_is_physical_and_maps_to_logical_points():
    p = _plat()
    mon = p.displays()[0]
    shot = p.capture(mon)
    assert shot.monitor == mon  # logical
    assert shot.to_screen(0, 0) == (0, 0) and tuple(round(v) for v in shot.to_screen(shot.w, shot.h)) == (1280, 720)


def test_round_trips_on_every_display():
    dm = DpiMap([Monitor(0, 0, 0, 1920, 1080, 1.5, True), Monitor(1, 1920, 0, 1920, 1080, 1.0),
                 Monitor(2, -2560, 0, 2560, 1440, 2.0)])
    for px, py in [(10, 10), (1919, 1079), (1920, 5), (3000, 900), (-2560, 0), (-1, 1439)]:
        x, y = dm.to_phys(*dm.to_log(px, py))
        assert abs(x - px) < 1e-6 and abs(y - py) < 1e-6
    for r in ([150, 60, 900, 600], [2000, 100, 400, 300], [-2000, 200, 400, 200]):
        assert dm.rect_to_phys(dm.rect_to_log(r)) == r


# -- a real turn on Windows at 150%: Do it for me clicks physical pixels ---------------------
@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_do_it_for_me_on_a_150_percent_display_clicks_the_physical_centre(replay, monkeypatch):
    from test_companion_act import NEXT, _start_walkthrough

    snap = copy.deepcopy(replay.fixture("browser-form"))
    snap["platform"] = "win32"  # fed through the real WinPlatform, as physical pixels
    for m in [snap["monitor"], *snap.get("monitors", [])]:
        m["scale"] = 1.5
    sent = []

    class Shell:
        def input(self, kind, **a):
            sent.append((a["x"], a["y"]))
            return True

    real_init = WinPlatform.__init__

    def init(self, src=None):
        real_init(self, src)
        self.shell = Shell()

    monkeypatch.setattr(WinPlatform, "__init__", init)
    _start_walkthrough(replay, snap)
    email = next(c for answers in snap["elements"].values() for c in answers[-1]
                 if c.get("kind") == "edit" and re.search(r"e-?mail", c.get("name") or "", re.I))
    r = replay.run(snap, None, NEXT, continue_guide=True, do_it=True)
    click = next(x for x in r.trace["steps"] if x["cmd"] == "click")
    assert click["result"] == "ok" and click["path"] == "socket"
    x, y, w, h = email["rect"]
    assert len(sent) == 1
    assert abs(sent[0][0] - (x + w / 2) * 1.5) <= 2 and abs(sent[0][1] - (y + h / 2) * 1.5) <= 2
    # The trace keeps logical points, like every other platform.
    assert abs(click["args"]["x"] - (x + w / 2)) <= 1


# -- the recorder on Windows ----------------------------------------------------------------
def test_a_windows_home_and_user_are_scrubbed_and_caught():
    home, user = r"C:\Users\Jordan", "Jordan"
    snap = {"window": {"title": r"C:\Users\Jordan\Documents\plan.txt - Notepad", "process": "notepad.exe"},
            "app_windows": [], "elements": {"1": [[{"name": "Jordan's files", "value": "secret"}]]}}
    assert not snapshot.is_clean(snap, home=home, user=user)
    clean = snapshot.scrub(snap, home=home, user=user)
    assert snapshot.is_clean(clean, home=home, user=user)
    assert clean["window"]["title"] == r"C:\Users\demo\Documents\plan.txt - Notepad"
    assert "value" not in clean["elements"]["1"][0][0]
    # json-escaped backslashes are caught too
    assert not snapshot.is_clean({"t": home + r"\x"}, home=home, user="")


def test_a_recording_is_in_logical_points_whatever_the_os(replay, monkeypatch, tmp_path):
    """The recorder saves what the platform answered: logical points on
    Windows too, so a recording replays through RecordedWinSource unchanged."""
    monkeypatch.setenv(snapshot.ENV_FLAG, "1")
    monkeypatch.setenv("OCULIZ_SNAPSHOT_DIR", str(tmp_path / "snaps"))
    snap = copy.deepcopy(MIXED)
    p = _plat(snap)
    prev = session.platform.install(p)
    try:
        prep = session.prepare(None, None)
        rec = snapshot.Recorder()
        session._raw_controls(prep, "", rec)
    finally:
        session.platform.install(prev)
    built = snapshot.build(prep, rec, None, path="test")
    assert built["monitor"]["w"] == 1280 and built["cursor"] == [110, 60]
    assert built["elements"]["11"][0][0]["rect"] == [120, 50, 60, 20]
