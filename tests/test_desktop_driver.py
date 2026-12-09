"""UIX-D: the desktop lane's driver (backend/companion/autopilot/desktop/), offline.

Every case runs the real platform code on recordings: MacPlatform over RecordedMacSource (Retina, 2x) and
WinPlatform over RecordedWinSource (physical pixels at 1x and 1.5x, W1), with a fake Rust shell that records the
clicks it is sent and moves the cursor there, as SendInput does. No OS, no real window, no model.

The contract screen (tests/ui_driver_contract.py) is put into each of the five Mac recordings' driven window, so
the contract runs on real trees; fixture controls that clash with it by name or box are left out. The Windows
recordings (win-*) run the same way once recorded (docs/windows-fixtures.md); until then they skip, and the Mac
recordings stand in through WinPlatform (Chetan's OK, 9 December 2026).
"""

from __future__ import annotations

import asyncio
import copy
import json
import threading
from pathlib import Path

import pytest

from backend.companion import act, escalate, platform, session, trace
from backend.companion.autopilot import errors
from backend.companion.autopilot.desktop import controls as ctl
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Lane
from backend.companion.platform.recorded import RecordedMacSource, RecordedWinSource
from tests.ui_driver_contract import DriverContract, named

FIXTURES = Path(__file__).parent / "fixtures" / "snapshots"
MAC_FIXTURES = ["finder", "browser-form", "system-settings", "spreadsheet", "dialog"]
WIN_FIXTURES = ["win-explorer", "win-browser-form", "win-settings", "win-spreadsheet", "win-dialog", "win-scaled-150"]
PROFILE = "guide"  # has click and set_value; the autopilot profile has no tools until UIX-A (F217)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.02))
    monkeypatch.setattr(escalate, "CHECK_WITHIN_S", 0.05)


# -- the world ---------------------------------------------------------------------------------------------------
class FakeShell:
    """The Rust shell's socket: clicks arrive in the platform's own units (physical pixels on Windows); the cursor
    moves to the click, as SendInput's does. Watch events come only from the user (Rust drops OCULIZ_INJECTED)."""

    def __init__(self, world: "World") -> None:
        self.world = world
        self.sent: list[dict] = []
        self.watchers: list = []

    def input(self, kind: str, **args) -> bool:
        self.sent.append({"kind": kind, **args})
        if kind == "click":
            x, y = self.world.to_log(args["x"], args["y"])
            self.world.snap["cursor"] = [round(x), round(y)]
            self.world.clicked(x, y)
        elif kind == "type":
            self.world.typed(args.get("text", ""))
        return True

    def watch(self, callback):
        self.watchers.append(callback)
        return lambda: self.watchers.remove(callback) if callback in self.watchers else None

    def user(self, ev: dict) -> None:
        for cb in list(self.watchers):
            cb(ev)


# The contract's secure field is named "Password". With a secure field, that name makes sensitive.classify hand
# every click on the screen to the user as a sign-in (the escalation ladder's rule, kept as it is: Chetan,
# 9 December 2026). So the contract runs on a copy whose secure field is "Nickname" (still secure), except the
# secure-field test, which looks it up as "Password" and never clicks; test_the_sign_in_rule_fires_on_the_contract_
# screen proves the hand-off on the unmodified screen.
SECURE_NAME = "Nickname"


def contract_controls(x0: float, y0: float, secure_name: str = "Password") -> tuple[list[dict], list[dict]]:
    """The contract screen at (x0, y0), in logical points: before Next and after."""
    def c(kind, name, dx, dy, w=160, h=24, **more):
        return {"kind": kind, "name": name, "rect": [x0 + dx, y0 + dy, w, h], "enabled": True, **more}

    before = [c("edit", "Name", 0, 0, value=""), c("edit", secure_name, 0, 30, password=True),
              c("button", "Hidden", 0, 60, state=["hidden"]), c("button", "Next", 0, 90, 80),
              c("button", "Cancel", 90, 90, 80)]
    after = [c("edit", "Name", 0, 0, value=""), c("button", "Cancel", 90, 90, 80), c("text", "Thanks", 0, 120)]
    return before, after


def _overlaps(a, b) -> bool:
    return a[0] < b[0] + b[2] and a[0] + a[2] > b[0] and a[1] < b[1] + b[3] and a[1] + a[3] > b[1]


class World:
    """A recorded snapshot with the contract screen in its driven window, served through a real platform."""

    NAMES = {"Name", "Password", SECURE_NAME, "Hidden", "Next", "Cancel", "Thanks"}

    def __init__(self, snap: dict, backend: str, scale: float, secure_name: str = SECURE_NAME) -> None:
        self.snap = copy.deepcopy(snap)
        self.backend, self.scale = backend, scale
        self.window = self._driven_window()
        key = str(self.window["hwnd"])
        x, y, w, h = self.window["rect"]
        self.before, self.after = contract_controls(x + 20, y + 40, secure_name)
        zone = [x + 20, y + 40, 260, 150]
        keep = [e for e in (self.snap["elements"][key][-1] if self.snap["elements"].get(key) else [])
                if e.get("name") not in self.NAMES and not _overlaps(e.get("rect") or [0, 0, 0, 0], zone)]
        self.rest = keep
        self.screen = "before"
        self._set(self.before)
        self.snap["window"] = dict(self.window)
        self.snap["cursor"] = [x + 400, y + 300]
        self.on_click = None  # a test's extra world: on_click(name)
        self.text = ""
        if backend == "mac":
            self.src = RecordedMacSource(self.snap, scale=scale)
            from backend.companion.platform.mac import MacPlatform

            self.p = MacPlatform(self.src)
        else:
            self.src = RecordedWinSource(self.snap, scale=scale)
            from backend.companion.platform.win import WinPlatform

            self.p = WinPlatform(self.src)
        self.shell = FakeShell(self)
        self.p.shell = self.shell

    def _driven_window(self) -> dict:
        els = self.snap.get("elements") or {}
        for w in [self.snap.get("under"), self.snap.get("window"), *(self.snap.get("app_windows") or [])]:
            if w and w.get("hwnd") and w.get("rect") and els.get(str(w["hwnd"])):
                return dict(w)
        raise AssertionError("no driven window in the recording")

    def _set(self, contract: list[dict]) -> None:
        self.snap["elements"][str(self.window["hwnd"])] = [[*contract, *self.rest]]

    def to_log(self, x, y):
        return self.src._pt_log(x, y) if self.backend == "win" else (x, y)

    def control_at(self, x, y):
        for e in self.snap["elements"][str(self.window["hwnd"])][-1]:
            r = e.get("rect")
            if r and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3] and "hidden" not in (e.get("state") or ()):
                return e
        return None

    def clicked(self, x, y) -> None:
        hit = self.control_at(x, y)
        name = (hit or {}).get("name")
        if name == "Next" and self.screen == "before":
            self.screen = "after"
            self._set(self.after)
        if self.on_click is not None:
            self.on_click(name)

    def typed(self, text: str) -> None:
        self.text += text

    def move_cursor(self, x, y) -> None:
        self.snap["cursor"] = [x, y]


class Turn:
    def __init__(self):
        self.tr = trace.Trace("t-uixd", "type", False)
        self.events: list[dict] = []
        self.prep = None
        self.cancel = threading.Event()
        self.task = None
        self.controls = []
        self.profile = PROFILE
        self.answer = "confirm"

    def emit(self, ev: dict) -> None:
        self.events.append(ev)
        if ev.get("type") == "confirm" and self.answer is not None:
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], self.answer)

    def of(self, kind):
        return [e for e in self.events if e.get("type") == kind]

    def steps(self, cmd):
        return [s for s in self.tr.rec["steps"] if s["cmd"] == cmd]


def load(name: str) -> dict:
    p = FIXTURES / f"{name}.json"
    if not p.exists():
        if name in WIN_FIXTURES:
            pytest.skip("Windows fixtures not recorded yet (docs/windows-fixtures.md)")
        pytest.skip(f"fixture {name!r} not recorded yet")
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.fixture
def installed():
    prev = []

    def use(world: World):
        prev.append(platform.install(world.p))
        return world

    yield use
    if prev:
        platform.install(prev[0])


def make(world: World, turn: Turn | None = None, **kw) -> DesktopDriver:
    return DesktopDriver(turn or Turn(), world.window, profile=PROFILE, poll=False, **kw)


# -- every recording as it is -------------------------------------------------------------------------------------
def _plain(fixture: str, backend: str, scale: float) -> World:
    snap = load(fixture)
    w = World.__new__(World)  # the recording untouched: no contract screen
    w.snap, w.backend, w.scale, w.on_click, w.text = copy.deepcopy(snap), backend, scale, None, ""
    w.window = World._driven_window(w)
    w.snap["window"] = dict(w.window)
    if backend == "mac":
        from backend.companion.platform.mac import MacPlatform

        w.src = RecordedMacSource(w.snap, scale=scale)
        w.p = MacPlatform(w.src)
    else:
        from backend.companion.platform.win import WinPlatform

        w.src = RecordedWinSource(w.snap, scale=scale)
        w.p = WinPlatform(w.src)
    w.shell = FakeShell(w)
    w.p.shell = w.shell
    return w


PLAIN = [("mac", f, 2.0) for f in MAC_FIXTURES] + [("win", f, 1.5) for f in MAC_FIXTURES] + \
        [("win", f, 1.0) for f in WIN_FIXTURES]


@pytest.mark.parametrize("backend,fixture,scale", PLAIN, ids=[f"{b}-{f}-{s}x" for b, f, s in PLAIN])
async def test_every_recording_observes_cleanly(backend, fixture, scale, installed):
    w = installed(_plain(fixture, backend, scale))
    d = make(w)
    try:
        a, b = await d.observe(), await d.observe()
        assert a.lane == Lane.DESKTOP and a.controls
        refs = [c.ref for c in a.controls]
        assert len(refs) == len(set(refs)) and [c.ref for c in b.controls] == refs
        assert not any(c.hidden for c in a.controls)
        recorded = w.snap["elements"][str(w.window["hwnd"])][-1]
        hidden = {e["name"] for e in recorded if "hidden" in (e.get("state") or ())}
        assert not hidden & {c.name for c in a.controls}
        boxes = {(e.get("name"), tuple(e["rect"])) for e in recorded}
        for c in a.controls:
            assert c.fingerprint["role"] and c.fingerprint["path"], c
            assert c.role != "edit"  # the executor's own role names
            # The platform converted back from device pixels: each box is the recorded logical one (±1).
            assert any(n == c.name and all(abs(p - q) <= 1 for p, q in zip(r, c.box)) for n, r in boxes), c
        assert a.where and a.window_id == str(w.window["hwnd"])
    finally:
        await d.close()


@pytest.mark.parametrize("backend,fixture,scale", PLAIN, ids=[f"{b}-{f}-{s}x" for b, f, s in PLAIN])
async def test_a_password_field_in_any_recording_is_flagged(backend, fixture, scale, installed):
    w = _plain(fixture, backend, scale)
    els = w.snap["elements"][str(w.window["hwnd"])][-1]
    field = next((e for e in els if e.get("kind") == "edit"), None)
    if field is None:  # a window with no field (Finder): plant one where a field would be
        x, y = w.window["rect"][:2]
        field = {"kind": "edit", "name": "Search", "rect": [x + 30, y + 30, 120, 22], "enabled": True}
        els.append(field)
    field["password"], field["value"] = True, "hunter2"
    installed(w)
    d = make(w)
    try:
        obs = await d.observe()
        flagged = [c for c in obs.controls if c.secure]
        assert len(flagged) == 1 and flagged[0].value is None and flagged[0].role == "textbox"
        r = await d.act(Command(CommandKind.TYPE, ref=flagged[0].ref, text="x"))
        assert r.ok is False and r.reason == errors.SECURE_FIELD
        assert not w.shell.sent
    finally:
        await d.close()


# -- find ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("backend,scale", [("win", 1.5), ("mac", 2.0)])
async def test_find_after_the_control_moves(backend, scale, installed):
    w = installed(World(load("system-settings"), backend, scale))
    d = make(w)
    try:
        cancel = named(await d.observe(), "Cancel")
        moved = [dict(e) for e in w.before]
        for e in moved:  # a new field above: everything shifts down 40 points
            e["rect"] = [e["rect"][0], e["rect"][1] + 40, *e["rect"][2:]]
        extra = {"kind": "button", "name": "Help", "rect": [moved[0]["rect"][0], moved[0]["rect"][1] - 40, 80, 24],
                 "enabled": True}
        w._set([extra, *moved])
        found = await d.find(cancel.fingerprint)
        assert found is not None and found.name == "Cancel"
        assert found.box[1] == pytest.approx(cancel.box[1] + 40, abs=1)
        assert found.ref == named(await d.observe(), "Cancel").ref
    finally:
        await d.close()


# -- unit: controls ---------------------------------------------------------------------------------------------------
def test_roles_hidden_and_secure_rules():
    assert ctl.role("edit") == "textbox" and ctl.role("button") == "button" and ctl.role("hyperlink") == "link"
    assert not ctl.visible({"rect": [0, 0, 100, 20], "state": ["hidden"]})
    assert not ctl.visible({"rect": [0, 0, 100, 20], "state": ["offscreen"]})
    assert not ctl.visible({"rect": [0, 0, 0, 0]})
    assert not ctl.visible({"rect": None})
    from backend.companion.platform.base import Monitor

    assert not ctl.visible({"rect": [5000, 10, 50, 20]}, [Monitor(0, 0, 0, 1920, 1080)])
    assert ctl.visible({"rect": [10, 10, 50, 20]}, [Monitor(0, 0, 0, 1920, 1080)])
    c = ctl.to_control({"kind": "edit", "name": "PIN", "rect": [1, 2, 3, 4], "password": True, "value": "1234"}, 7)
    assert c.secure and c.value is None and c.ref == 7 and c.label == "@7"
    d = ctl.to_control({"kind": "button", "name": "Go", "rect": [1, 2, 30, 40], "enabled": False, "value": "x"}, 1)
    assert "disabled" in d.state and d.value is None
