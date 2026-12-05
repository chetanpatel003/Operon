"""C3: one conformance suite for every platform backend, on recorded
snapshots. All coordinates at the interface are logical points; each
backend converts inside. Each case runs at 1x, 2x and 1.5x display scaling.

Backends: the fake (serves the fixture directly), the real MacPlatform fed
from the recording (RecordedMacSource) and the real WinPlatform fed from it
as physical pixels (RecordedWinSource, W1). WinPlatform runs on the Mac
recordings too (as if Windows had reported them), so its conversion is
checked before the Windows fixtures exist; those skip until recorded
(docs/windows-fixtures.md)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.companion import platform
from backend.companion.platform.base import Monitor, Platform, Shot, Windows, to_device, to_logical
from backend.companion.platform.fake import FakePlatform

FIXTURES = Path(__file__).parent / "fixtures" / "snapshots"
MAC_FIXTURES = ["finder", "browser-form", "system-settings", "spreadsheet", "dialog"]
WIN_FIXTURES = ["win-explorer", "win-browser-form", "win-settings", "win-spreadsheet", "win-dialog", "win-scaled-150"]
SCALES = [1.0, 2.0, 1.5]

def _mac(snap, scale):
    from backend.companion.platform.mac import MacPlatform
    from backend.companion.platform.recorded import RecordedMacSource

    return MacPlatform(RecordedMacSource(snap, scale=scale))


def _win(snap, scale):
    from backend.companion.platform.recorded import RecordedWinSource
    from backend.companion.platform.win import WinPlatform

    return WinPlatform(RecordedWinSource(snap, scale=scale))


BACKENDS = {"fake": lambda snap, scale: FakePlatform(snap, scale=scale), "mac": _mac, "win": _win}


def _load(name: str) -> dict:
    p = FIXTURES / f"{name}.json"
    if not p.exists():
        if name in WIN_FIXTURES:
            pytest.skip("Windows fixtures not recorded yet (docs/windows-fixtures.md)")
        pytest.skip(f"fixture {name!r} not recorded yet")
    return json.loads(p.read_text(encoding="utf-8"))


def _cases():
    mac = [pytest.param(b, f, s, id=f"{b}-{f}-{s}x") for b in BACKENDS for f in MAC_FIXTURES for s in SCALES]
    win = [pytest.param("win", f, s, id=f"win-{f}-{s}x") for f in WIN_FIXTURES for s in SCALES]
    return mac + win


def _recorded(snap: dict) -> list[dict]:
    return [c for answers in (snap.get("elements") or {}).values() for c in (answers[-1] if answers else [])]


def _close(a, b, tol=1):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


@pytest.mark.parametrize("backend,fixture,scale", _cases())
def test_backend_implements_the_interface(backend, fixture, scale):
    p = BACKENDS[backend](_load(fixture), scale)
    assert isinstance(p, Platform)


@pytest.mark.parametrize("backend,fixture,scale", _cases())
def test_snapshot_shape_and_logical_points(backend, fixture, scale):
    snap = _load(fixture)
    p = BACKENDS[backend](snap, scale)
    wins = p.windows()
    assert isinstance(wins, Windows) and wins.displays
    mon = wins.displays[0]
    assert (mon.w, mon.h) == (snap["monitor"]["w"], snap["monitor"]["h"])  # logical, whatever the scale
    for hwnd, answers in (snap.get("elements") or {}).items():
        els = p.snapshot({"hwnd": int(hwnd)}, (mon.x, mon.y, mon.w, mon.h))
        assert len(els) == len(answers[0])
        for e, rec in zip(els, answers[0]):
            assert isinstance(e["kind"], str) and e["kind"] and isinstance(e["name"], str)
            assert isinstance(e["enabled"], bool) and isinstance(e.get("state", []), list)
            assert len(e["rect"]) == 4 and _close(e["rect"], rec["rect"])


@pytest.mark.parametrize("backend,fixture,scale", _cases())
def test_windows_front_first_with_their_display(backend, fixture, scale):
    snap = _load(fixture)
    wins = BACKENDS[backend](snap, scale).windows()
    # The front window is a real window (or none), on a known display; which
    # one is backend logic (F10/F21, tests/test_platform_mac.py).
    assert {"title", "app", "process", "rect", "hwnd"} <= set(wins.front)
    if wins.front.get("rect"):
        assert wins.front["display"] in [m.index for m in wins.displays]
    for w in wins.stack:
        assert w["display"] in [m.index for m in wins.displays]
    if snap.get("under") and snap["under"].get("rect"):
        cx, cy = snap["cursor"]
        assert wins.at(cx, cy)["hwnd"] == snap["under"]["hwnd"]


@pytest.mark.parametrize("backend,fixture,scale", _cases())
def test_element_at_finds_the_smallest_control_under_a_point(backend, fixture, scale):
    snap = _load(fixture)
    p = BACKENDS[backend](snap, scale)
    els = [c for c in _recorded(snap) if c["rect"][2] >= 8 and c["rect"][3] >= 8]
    assert els, "fixture has no controls"
    for c in els[:25]:
        x, y, w, h = c["rect"]
        hit = p.element_at(x + w / 2, y + h / 2)
        assert hit is not None
        hx, hy, hw, hh = hit["rect"]
        assert hx <= x + w / 2 < hx + hw + 1 and hy <= y + h / 2 < hy + hh + 1
        assert hw * hh <= (w + 1) * (h + 1)  # never a bigger control than the one there
    assert p.element_at(-500, -500) is None


@pytest.mark.parametrize("backend,fixture,scale", _cases())
def test_capture_maps_screenshot_pixels_to_logical_points(backend, fixture, scale):
    snap = _load(fixture)
    p = BACKENDS[backend](snap, scale)
    mon = p.displays()[0]
    shot = p.capture(mon)
    assert isinstance(shot, Shot)
    # The screenshot's corners are the display's logical corners, at any scale.
    assert _close(shot.to_screen(0, 0), (mon.x, mon.y))
    assert _close(shot.to_screen(shot.w, shot.h), (mon.x + mon.w, mon.y + mon.h))
    assert _close(shot.to_shot(*shot.to_screen(100, 50)), (100, 50))


@pytest.mark.parametrize("scale", [2.0, 1.5])
def test_conversion_round_trips(scale):
    for rect in ([0, 0, 100, 40], [1470, 0, 1920, 1080], [-1920, 200, 33, 17]):
        assert _close(to_logical(to_device(rect, scale), scale), rect)
    # A second display to the right: device origin 2940 at 2x is logical 1470.
    assert to_logical([2940, 0, 200, 100], 2.0, origin=(2940, 0)) == [1470, 0, 100, 50]
    assert to_logical([2205, 0, 150, 150], 1.5, origin=(2205, 0)) == [1470, 0, 100, 100]


def test_install_swaps_the_platform():
    fake = FakePlatform(_load("finder"))
    prev = platform.install(fake)
    try:
        assert platform.get() is fake
    finally:
        platform.install(prev)


def test_default_platform_off_mac_and_windows_reads_nothing(monkeypatch):
    from backend.companion.platform import base

    p = base.NoPlatform()
    assert isinstance(p, Platform) and p.snapshot({}, (0, 0, 1, 1)) == [] and p.capture(Monitor(0, 0, 0, 1, 1)) is None
