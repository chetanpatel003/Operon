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
from backend.companion.autopilot.desktop import signals as sig_mod
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Lane
from backend.companion.platform.recorded import RecordedMacSource, RecordedWinSource
from tests.ui_driver_contract import DriverContract, named
from companion_replay import reset_state

FIXTURES = Path(__file__).parent / "fixtures" / "snapshots"
MAC_FIXTURES = ["finder", "browser-form", "system-settings", "spreadsheet", "dialog"]
WIN_FIXTURES = ["win-explorer", "win-browser-form", "win-settings", "win-spreadsheet", "win-dialog", "win-scaled-150"]
# F234 (UIX-Z): the driver's own default profile, the one it really acts in (it used to be "guide").
from backend.companion.autopilot.types import PROFILE_NAME as PROFILE  # noqa: E402  "autopilot"

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(escalate, "POLL_AT", (0.01, 0.02))
    monkeypatch.setattr(escalate, "CHECK_WITHIN_S", 0.05)
    yield
    reset_state()  # F221 (PR #22): a hand-off to Guide leaves no walkthrough, and no step watch, behind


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
        elif kind in ("type", "keys"):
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


# -- the contract, on both platforms ----------------------------------------------------------------------------
CASES = ([("mac", f, 2.0) for f in MAC_FIXTURES] + [("win", f, s) for f in MAC_FIXTURES for s in (1.0, 1.5)]
         + [("win", f, 1.0) for f in WIN_FIXTURES])


class TestDesktopDriverContract(DriverContract):
    @pytest.fixture(autouse=True, params=CASES, ids=[f"{b}-{f}-{s}x" for b, f, s in CASES])
    def _world(self, request, installed):
        backend, fixture, scale = request.param
        # Only the secure-field test needs the name "Password" (it observes and types; nothing is clicked).
        secure = "Password" if request.node.name.startswith("test_secure_fields_") else SECURE_NAME
        self.world = installed(World(load(fixture), backend, scale, secure))
        yield

    async def make_driver(self):
        return make(self.world)

    def simulate_stop(self, driver) -> None:
        driver.turn.cancel.set()  # Esc: the overlay's oc:escape -> /api/companion/stop -> the turn's cancel

    def simulate_pause(self, driver) -> None:
        self.world.shell.user({"kind": "click", "x": 5, "y": 5, "button": 0, "mods": []})


# -- the sign-in rule on the unmodified contract screen ----------------------------------------------------------
def test_the_secure_name_does_not_trip_the_classifier():
    from backend.companion import sensitive

    for secure in (SECURE_NAME, "Password"):
        before, _ = contract_controls(0, 0, secure)
        hit = sensitive.classify(before)
        assert (hit is None) if secure == SECURE_NAME else (hit is not None and hit.kind == "sign_in")


@pytest.mark.parametrize("backend,scale", [("mac", 2.0), ("win", 1.0), ("win", 1.5)])
async def test_the_sign_in_rule_fires_on_the_contract_screen(backend, scale, installed):
    """Name, Password (secure), Next: a click on Next is the sign-in hand-off to the user, and nothing is clicked."""
    w = installed(World(load("finder"), backend, scale, secure_name="Password"))
    d = make(w)
    try:
        obs = await d.observe()
        assert named(obs, "Password").secure
        r = await d.act(Command(CommandKind.CLICK, ref=named(obs, "Next").ref))
        assert r.ok is False and r.reason == errors.SIGN_IN and r.reason not in ("", errors.NOTHING_CHANGED)
        assert d.last_outcome.result == "sensitive" and not d.last_outcome.attempts
        assert not w.shell.sent and w.screen == "before"
        assert [s["result"] for s in d.turn.steps("sensitive")] == ["sign_in"]
    finally:
        await d.close()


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


# -- DPI and Retina -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("backend,scale", [("win", 1.5), ("win", 2.0), ("mac", 2.0)])
async def test_boxes_are_logical_and_the_click_lands_on_the_physical_centre(backend, scale, installed):
    w = installed(World(load("finder"), backend, scale))
    d = make(w)
    try:
        obs = await d.observe()
        nxt = named(obs, "Next")
        recorded = next(e for e in w.before if e["name"] == "Next")
        assert list(nxt.box) == pytest.approx(recorded["rect"], abs=1), "the box isn't in logical points"
        r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
        assert r.ok and r.changed
        click = [s for s in w.shell.sent if s["kind"] == "click"][0]
        x, y, ww, hh = recorded["rect"]
        cx, cy = x + ww / 2, y + hh / 2
        if backend == "win":  # SendInput takes physical pixels: each display keeps its origin (W1)
            m = w.src._log[0]
            cx, cy = m.x + (cx - m.x) * scale, m.y + (cy - m.y) * scale
        assert (click["x"], click["y"]) == (pytest.approx(cx, abs=1), pytest.approx(cy, abs=1))
    finally:
        await d.close()


def test_the_win_scaled_150_recording_is_at_one_and_a_half(installed):
    snap = load("win-scaled-150")
    assert any(float(m.get("scale") or 1) == 1.5 for m in (snap.get("monitors") or [snap["monitor"]]))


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


# -- accessibility first, the shell as the fallback ------------------------------------------------------------------
async def test_the_accessibility_press_comes_first_and_the_shell_is_the_fallback(installed, monkeypatch):
    w = installed(World(load("finder"), "win", 1.5))
    pressed = []

    def press_at(px, py):
        x, y = w.to_log(px, py)
        pressed.append((x, y))
        w.clicked(x, y)
        return "ran"

    monkeypatch.setattr(w.src, "press_at", press_at)
    d = make(w)
    try:
        r = await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), "Next").ref))
        assert r.ok and pressed and not w.shell.sent, "the shell clicked though the accessibility press worked"
        assert [a.way for a in d.last_outcome.attempts] == ["press"]
    finally:
        await d.close()
    w2 = installed(World(load("finder"), "win", 1.5))
    d2 = make(w2)
    try:
        r = await d2.act(Command(CommandKind.CLICK, ref=named(await d2.observe(), "Next").ref))
        assert r.ok and [a.way for a in d2.last_outcome.attempts] == ["press", "click"]
        assert [s["kind"] for s in w2.shell.sent] == ["click"]
    finally:
        await d2.close()


async def test_typing_uses_set_value_through_the_gate(installed):
    w = installed(World(load("browser-form"), "mac", 2.0))
    turn = Turn()
    d = make(w, turn)
    try:
        name = named(await d.observe(), "Name")
        await d.act(Command(CommandKind.TYPE, ref=name.ref, text="Asha"))
        assert d.last_outcome.attempts[0].way == "press"  # set_value through Accessibility first
        steps = turn.steps("set_value")
        assert steps and "gate" in steps[0], "the typing didn't go through act() and the gate"
    finally:
        await d.close()


async def test_an_irreversible_control_asks_first_and_cancel_runs_nothing(installed):
    w = installed(World(load("finder"), "win", 1.0))
    w.before[3]["name"] = "Delete"  # Next becomes a Delete button
    w._set(w.before)
    turn = Turn()
    turn.answer = "cancel"
    d = make(w, turn)
    try:
        r = await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), "Delete").ref))
        assert r.ok is False and r.reason == errors.DECLINED
        assert turn.of("confirm") and not w.shell.sent
    finally:
        await d.close()


async def test_a_profile_without_the_tool_is_refused_by_act(installed):
    w = installed(World(load("finder"), "win", 1.0))
    d = DesktopDriver(Turn(), w.window, profile="look", poll=False)  # look: no click tool (autopilot has tools now, F232)
    try:
        r = await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), "Next").ref))
        assert r.ok is False and r.reason == errors.NOT_SUPPORTED and not w.shell.sent
        assert w.screen == "before"
    finally:
        await d.close()


# PR G: the desktop lane has the key command now (tests/test_app_commands.py); scroll, back and open url it still hasn't
@pytest.mark.parametrize("kind,extra", [(CommandKind.SCROLL, {"direction": "down"}),
                                        (CommandKind.BACK, {}), (CommandKind.OPEN_URL, {"url": "https://example.com"})])
async def test_what_the_desktop_lane_cannot_do_says_not_supported(kind, extra, installed):
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    try:
        r = await d.act(Command(kind, **extra))
        assert r == ActResult(ok=False, reason=errors.NOT_SUPPORTED, ms=r.ms) and not w.shell.sent
    finally:
        await d.close()


async def test_select_on_a_button_is_not_supported(installed):
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    try:
        r = await d.act(Command(CommandKind.SELECT, ref=named(await d.observe(), "Cancel").ref, text="x"))
        assert r.ok is False and r.reason == errors.NOT_SUPPORTED
    finally:
        await d.close()


async def test_wait_for_sees_text_and_times_out(installed):
    w = installed(World(load("finder"), "win", 1.0))
    now = [0.0]

    async def sleep(s):
        now[0] += s

    d = make(w, clock=lambda: now[0], sleep=sleep)
    try:
        assert (await d.act(Command(CommandKind.WAIT_FOR, text="Cancel"))).ok
        r = await d.act(Command(CommandKind.WAIT_FOR, text="Thanks"))
        from backend.companion.autopilot.desktop.driver import WAIT_FOR_S, WAIT_SETTLED_S
        # one wait is bounded well under the step limit; a window that has stopped changing ends it sooner (22 Dec)
        assert r.ok is False and r.reason == errors.STEP_TIMEOUT and WAIT_SETTLED_S <= now[0] < WAIT_FOR_S
    finally:
        await d.close()


# -- a dialog appears mid-task ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("backend,scale", [("win", 1.5), ("mac", 2.0)])
async def test_a_dialog_that_appears_mid_task_is_reported_and_nothing_runs(backend, scale, installed):
    w = installed(World(load("dialog"), backend, scale))
    d = make(w)
    try:
        cancel = named(await d.observe(), "Cancel")
        # The app opens a window of its own after driving started (a Save prompt): a dialog of this task.
        x, y = w.window["rect"][:2]
        dlg = {"hwnd": 4242, "title": "Save changes?", "app": w.window.get("app"), "process": w.window.get("process"),
               "pid": w.window.get("pid"), "rect": [x + 60, y + 60, 300, 140]}
        w.snap["app_windows"] = [dlg, *w.snap["app_windows"]]
        w.snap["elements"]["4242"] = [[{"kind": "button", "name": "Don't Save", "rect": [x + 80, y + 150, 90, 24],
                                        "enabled": True}]]
        obs = await d.observe()
        assert named(obs, "Don't Save") is not None, "the new dialog isn't listed"
        r = await d.act(Command(CommandKind.CLICK, ref=cancel.ref))
        assert r.ok is False and r.reason == errors.UNEXPECTED_DIALOG and r.reason in errors.TO_USER
        assert not w.shell.sent
        assert d.turn.steps("sensitive")
    finally:
        await d.close()


async def test_the_apps_other_windows_open_before_driving_are_not_dialogs(installed):
    w = installed(_plain("finder", "mac", 2.0))  # Finder: two windows of one app
    d = make(w)
    try:
        obs = await d.observe()
        mine = {e.get("name") for e in w.snap["elements"]["9829"][-1]}
        only_other = {e["name"] for e in w.snap["elements"]["8632"][-1] if e.get("name")} - mine
        assert only_other and not only_other & {c.name for c in obs.controls}
        assert not any(c.fingerprint["path"][0].endswith(":dialog") for c in obs.controls)
    finally:
        await d.close()


# -- pause and stop -----------------------------------------------------------------------------------------------------
async def test_the_users_click_or_key_pauses_and_carry_on_resumes(installed):
    w = installed(World(load("finder"), "win", 1.5))
    d = make(w)
    try:
        assert d.pause_requested() is False
        w.shell.user({"kind": "key_pressed", "mods": []})
        assert d.pause_requested() is True and d.signals.why == "key"
        r = await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), "Next").ref))
        assert r.ok is False and r.reason == errors.PAUSED and not w.shell.sent
        d.carry_on()
        assert d.pause_requested() is False
        assert (await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), "Next").ref))).ok
    finally:
        await d.close()


async def test_moving_the_mouse_away_pauses(installed):
    w = installed(World(load("finder"), "win", 1.5))
    d = make(w)
    try:
        x, y = w.snap["cursor"]
        w.move_cursor(x + sig_mod.MOVE_TOLERANCE, y)  # jitter: not the user
        d.signals.tick()
        assert d.pause_requested() is False
        w.move_cursor(x + 40, y + 10)
        d.signals.tick()
        assert d.pause_requested() is True and d.signals.why == "mouse"
        d.carry_on()  # where the mouse is now is the new resting place
        d.signals.tick()
        assert d.pause_requested() is False
    finally:
        await d.close()


@pytest.mark.parametrize("backend,scale", [("win", 1.5), ("mac", 2.0)])
async def test_the_drivers_own_clicks_and_cursor_moves_never_pause(backend, scale, installed, monkeypatch):
    """Chetan's condition 3: only movement away from where the driver left the cursor counts."""
    from backend.companion.autopilot.desktop import signals as signals_mod

    # The gate's card for a click here is answered by the test's turn at once; the hand moving off a card just
    # answered is not a takeover (CARD_GRACE_S, test_card_answer_not_takeover.py). Not what this test is about.
    monkeypatch.setattr(signals_mod, "CARD_GRACE_S", 0.0)
    w = installed(World(load("finder"), backend, scale))
    d = make(w)
    ticks = []
    real_input = w.shell.input

    def input_and_tick(kind, **args):  # the poller runs while the shell moves the cursor
        out = real_input(kind, **args)
        d.signals.tick()
        ticks.append(d.pause_requested())
        if kind == "click":  # an injected click echoed back (Rust drops these; the driver ignores them as well)
            x, y = w.to_log(args["x"], args["y"])
            w.shell.user({"kind": "click", "x": round(x), "y": round(y), "button": 0, "mods": []})
        return out

    monkeypatch.setattr(w.shell, "input", input_and_tick)
    try:
        start = list(w.snap["cursor"])
        r = await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), "Next").ref))
        assert r.ok and w.snap["cursor"] != start, "the click didn't move the cursor"
        d.signals.tick()
        assert ticks == [False] and d.pause_requested() is False
        r = await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), "Cancel").ref))
        d.signals.tick()
        assert d.pause_requested() is False
        w.move_cursor(w.snap["cursor"][0] + 30, w.snap["cursor"][1])  # now the user moves it
        d.signals.tick()
        assert d.pause_requested() is True
    finally:
        await d.close()


async def test_the_poller_reads_the_cursor_every_quarter_second(installed):
    w = installed(World(load("finder"), "win", 1.0))
    assert sig_mod.POLL_S == 0.25
    d = DesktopDriver(Turn(), w.window, profile=PROFILE)  # the real thread
    try:
        w.move_cursor(w.snap["cursor"][0] + 50, w.snap["cursor"][1])
        for _ in range(40):
            if d.pause_requested():
                break
            await asyncio.sleep(0.05)
        assert d.pause_requested() is True
    finally:
        await d.close()
    assert d.signals._thread is None


async def test_stop_by_the_bar_or_by_words_and_it_stays_stopped(installed):
    w = installed(World(load("finder"), "mac", 2.0))
    d = make(w)
    try:
        d.stop()
        assert d.stop_requested() is True
        d.carry_on()
        assert d.stop_requested() is True
        r = await d.act(Command(CommandKind.CLICK, ref=named(await d.observe(), "Next").ref))
        assert r.reason == errors.STOPPED and not w.shell.sent
    finally:
        await d.close()


async def test_close_stops_watching(installed):
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    assert w.shell.watchers
    await d.close()
    await d.close()
    assert not w.shell.watchers
    assert await d.find({"role": "button", "name": "Next", "path": []}) is None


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


def test_result_mapping_covers_the_ladder():
    O, A = escalate.Outcome, escalate.Attempt
    m = DesktopDriver.result_of
    assert m(O("done", "state", "ok", [A("press", "done")])) == (True, True, "")
    assert m(O("sensitive", "sign_in")) == (False, None, errors.SIGN_IN)
    assert m(O("sensitive", "dialog")) == (False, None, errors.UNEXPECTED_DIALOG)
    assert m(O("not_found", "not_found")) == (False, None, errors.NO_SUCH_CONTROL)
    assert m(O("failed", "no_change", "failed", [A("press", "failed"), A("click", "failed")])) == \
        (False, False, errors.NOTHING_CHANGED)
    assert m(O("failed", "not_attempted", "failed", [A("press", "not_attempted")])) == \
        (False, False, errors.NOT_SUPPORTED)
    assert m(O("unsure", "target_gone", "unsure", [A("click", "unsure")])) == (True, True, "")
    assert m(O("unsure", "timeout", "timeout", [A("click", "unsure")])) == (True, None, "")
    assert m(O("unsure", "target_gone", "unsure", [A("press", "not_attempted")])) == \
        (False, None, errors.NO_SUCH_CONTROL)
    assert m(O("declined", "declined")) == (False, None, errors.DECLINED)
    assert m(O("cancelled", "cancelled")) == (False, None, errors.STOPPED)


# -- the driving bar and the hand-off to Guide ---------------------------------------------------------------------
async def _until(pred, n=60):
    for _ in range(n):
        if pred():
            return True
        await asyncio.sleep(0.02)
    return pred()


def _bar(turn):
    return [e for e in turn.events if e.get("type") == "driving"]


async def test_the_bar_shows_pauses_carries_on_and_stops(installed, monkeypatch):
    from backend.companion.autopilot.desktop import bar as bar_mod

    monkeypatch.setattr(bar_mod, "FOLLOW_S", 0.01)
    w = installed(World(load("finder"), "win", 1.5))
    turn = Turn()
    d = make(w, turn)
    try:
        await d.show_bar()
        first = _bar(turn)[0]
        assert first["state"] == "on" and first["id"] and act.CONFIRMS.pending(first["id"])
        assert "Esc" in first["text"] and first["app"]
        w.shell.user({"kind": "click", "x": 3, "y": 3, "button": 0, "mods": []})  # the user clicks elsewhere
        assert await _until(lambda: _bar(turn)[-1]["state"] == "paused")
        assert act.CONFIRMS.answer(first["id"], "confirm") is False  # the bar takes only its own answers
        assert act.CONFIRMS.answer(first["id"], "carry_on") is True   # the bar's Carry on
        assert await _until(lambda: _bar(turn)[-1]["state"] == "on" and not d.pause_requested())
        again = _bar(turn)[-1]["id"]
        assert again != first["id"] and act.CONFIRMS.pending(again)
        assert act.CONFIRMS.answer(again, "stop") is True              # the bar's Stop
        assert await _until(lambda: _bar(turn)[-1]["state"] == "off")
        assert d.stop_requested() and not act.CONFIRMS.pending(again)
    finally:
        await d.close()


async def test_esc_takes_the_bar_away_and_close_does_too(installed, monkeypatch):
    from backend.companion.autopilot.desktop import bar as bar_mod

    monkeypatch.setattr(bar_mod, "FOLLOW_S", 0.01)
    w = installed(World(load("finder"), "mac", 2.0))
    turn = Turn()
    d = make(w, turn)
    await d.show_bar()
    turn.cancel.set()  # Esc -> /api/companion/stop
    assert await _until(lambda: _bar(turn)[-1]["state"] == "off")
    assert d.stop_requested()
    await d.close()
    t2 = Turn()
    d2 = make(w, t2)
    await d2.show_bar()
    bid = _bar(t2)[0]["id"]
    await d2.close()
    await d2.close()
    assert [e["state"] for e in _bar(t2)] == ["on", "off"] and not act.CONFIRMS.pending(bid)


@pytest.mark.parametrize("backend,scale", [("win", 1.5), ("mac", 2.0)])
async def test_a_step_nothing_changes_is_handed_to_guide_ringed(backend, scale, installed):
    from backend.companion.loop import HANDOFF_STEP

    w = installed(World(load("finder"), backend, scale))
    turn = Turn()
    d = make(w, turn)
    try:
        await d.show_bar()
        cancel = named(await d.observe(), "Cancel")  # clicking it changes nothing in this world
        r = await d.act(Command(CommandKind.CLICK, ref=cancel.ref))
        assert r.ok is False and r.reason == errors.HANDED_TO_GUIDE
        assert [a.result for a in d.last_outcome.attempts if a.result != "not_attempted"] == ["failed"]
        ring = [e for e in _bar(turn) if e["state"] == "handoff"]
        assert len(ring) == 1 and ring[0]["text"] == HANDOFF_STEP and ring[0]["label"] == "Cancel"
        x, y, ww, hh = next(e for e in w.before if e["name"] == "Cancel")["rect"]
        expect = [x, y, ww, hh]
        if backend == "win":  # the overlay speaks physical pixels on Windows (to_overlay, W1)
            expect = [round(v * scale) for v in expect]
        assert ring[0]["screen"] == pytest.approx(expect, abs=1)
        assert [i["kind"] for i in turn.tr.rec.get("escalation", [])][-1] == "handoff"
        assert "Cancel" not in json.dumps(turn.tr.rec.get("escalation", []))
    finally:
        await d.close()


# -- open_app goes through proc.py (F119) -----------------------------------------------------------------------------
@pytest.fixture
def fake_notepad(monkeypatch):
    from backend.companion.platform import apps, proc

    started = []
    real = proc.startfile
    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: r"C:\Fake\Start Menu\Notepad.lnk"
                        if name.lower() == "notepad" else None)

    def spy(path, *a, **k):
        started.append(str(path))
        return real(path, *a, **k)  # conftest records os.startfile: nothing really opens

    monkeypatch.setattr(proc, "startfile", spy)
    return started


async def test_open_app_starts_through_proc_and_the_gate(installed, fake_notepad, monkeypatch):
    """F233 (UIX-Z): in the driver's default profile (autopilot), as its own open_app action: no term_read step."""
    w = installed(World(load("finder"), "win", 1.0))
    checked = []
    real = act.check

    async def counting(turn, action, who):
        checked.append((action.kind, who))
        return await real(turn, action, who)

    monkeypatch.setattr(act, "check", counting)
    d = DesktopDriver(Turn(), w.window, poll=False)  # the default profile
    try:
        assert d.profile == "autopilot"
        r = await d.act(Command(CommandKind.OPEN_APP, app="Notepad"))
        assert r.ok and r.changed is None, r
        assert fake_notepad == [r"C:\Fake\Start Menu\Notepad.lnk"], "the app didn't start through platform/proc.py"
        assert checked == [("open_app", "autopilot")]
        asked, ran = d.turn.steps("open_app")
        assert asked["gate"]["verdict"] == "ask" and asked["gate"]["answer"] == "confirm"  # out of a task's scope: asks
        assert ran["files"]["op"] == "launch" and not d.turn.steps("term_read")
    finally:
        await d.close()


async def test_open_app_the_user_asked_for_opens_without_a_card(installed, fake_notepad):
    """Like a click or a type, the loop marks a command the user approved (user_asked): the gate passes it."""
    w = installed(World(load("finder"), "win", 1.0))
    turn = Turn()
    turn.answer = None  # a card would hang the test: there must be none
    d = DesktopDriver(turn, w.window, poll=False)
    d.user_asked = True
    try:
        r = await asyncio.wait_for(d.act(Command(CommandKind.OPEN_APP, app="Notepad")), 5)
        assert r.ok and fake_notepad and not turn.of("confirm")
    finally:
        await d.close()


async def test_open_app_nobody_asked_for_is_cancelled_by_a_no_on_its_card(installed, fake_notepad):
    w = installed(World(load("finder"), "win", 1.0))
    turn = Turn()
    turn.answer = "cancel"
    d = DesktopDriver(turn, w.window, poll=False)
    try:
        r = await d.act(Command(CommandKind.OPEN_APP, app="Notepad"))
        assert r.ok is False and r.reason == errors.DECLINED and not fake_notepad and turn.of("confirm")
    finally:
        await d.close()


@pytest.mark.parametrize("app,reason", [("1Password", errors.TIER_NEVER), (r"C:\Tools\thing.exe", errors.BAD_ARGUMENT),
                                        ("Not Installed App", errors.NOT_SUPPORTED), ("", errors.BAD_ARGUMENT)])
async def test_open_app_refuses_before_anything_starts(app, reason, installed, fake_notepad):
    w = installed(World(load("finder"), "win", 1.0))
    d = DesktopDriver(Turn(), w.window, poll=False)
    try:
        r = await d.act(Command(CommandKind.OPEN_APP, app=app))
        assert r.ok is False and r.reason == reason and not fake_notepad
    finally:
        await d.close()


@pytest.mark.parametrize("profile", ["guide", "files"])
async def test_open_app_in_a_profile_without_open_app_is_refused_by_act(profile, installed, fake_notepad):
    """files has term_read but not open_app: the driver no longer borrows the terminal's tool (F233)."""
    w = installed(World(load("finder"), "win", 1.0))
    d = DesktopDriver(Turn(), w.window, profile=profile, poll=False)
    try:
        r = await d.act(Command(CommandKind.OPEN_APP, app="Notepad"))
        assert r.ok is False and r.reason == errors.NOT_SUPPORTED and not fake_notepad
    finally:
        await d.close()


def test_the_autopilot_profile_was_not_widened():
    """F233 is fixed without giving the profile a terminal, file or shell tool."""
    from backend.companion import profiles

    tools = profiles.tools_of("autopilot")
    assert "open_app" in tools
    assert not {t for t in tools if t.startswith(("term_", "files")) or t in act.FILE_KINDS or t == "setting"}


async def test_act_runs_only_a_launch_step_as_open_app(installed, fake_notepad):
    """open_app in act() runs exactly one kind of terminal step, the app launch; any other step is refused."""
    import dataclasses

    from backend.companion import terminal
    from backend.companion.terminal import run as run_mod
    from backend.companion.terminal import tiers as ttiers

    installed(World(load("finder"), "win", 1.0))
    turn = Turn()
    home = terminal.home()
    rc = run_mod.RunCtx("t", home, "win", cwd=home)
    step = run_mod.expand(ttiers.launch("Notepad", ttiers.Ctx(dialect="powershell", home=home, win=True)), rc).steps[0]
    assert step.op == "launch"
    for other in (dataclasses.replace(step, op="trash"), dataclasses.replace(step, op="open"),
                  dataclasses.replace(step, op="launch", change=True)):
        res = await act.act(turn, None, act.Action("open_app", {"_step": other, "_rc": rc}), profile="autopilot")
        assert res.status == "refused" and res.detail.get("reason") == "driver_only", other.op
    res = await act.act(turn, None, act.Action("open_app", {"app": "Notepad"}), profile="autopilot")
    assert res.status == "refused" and not fake_notepad


async def test_click_and_type_are_gated_in_the_drivers_real_profile(installed, monkeypatch):
    """F234 (UIX-Z): every gate check of a click and a type is made for the autopilot profile, as the real driver
    acts, never Guide's."""
    w = installed(World(load("finder"), "mac", 2.0))
    seen = []
    real = act.check

    async def spy(turn, action, who):
        seen.append((action.kind, who))
        return await real(turn, action, who)

    monkeypatch.setattr(act, "check", spy)
    d = make(w)
    try:
        obs = await d.observe()
        await d.act(Command(CommandKind.TYPE, ref=named(obs, "Name").ref, text="Asha"))
        await d.act(Command(CommandKind.CLICK, ref=named(obs, "Cancel").ref))
    finally:
        await d.close()
    assert seen and {who for _, who in seen} == {"autopilot"}, seen
    assert {k for k, _ in seen} <= {"click", "set_value"}


def test_the_live_check_runner_acts_in_the_autopilot_profile():
    """F234: desktop/live_check.py (checks 70-76, by hand on Windows) uses the driver's real profile everywhere."""
    import ast

    path = ROOT / "backend" / "companion" / "autopilot" / "desktop" / "live_check.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    profiles = [kw.value.value for n in ast.walk(tree) if isinstance(n, ast.Call) for kw in n.keywords
                if kw.arg == "profile" and isinstance(kw.value, ast.Constant)]
    assigned = [n.value.value for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                and any(isinstance(t, ast.Attribute) and t.attr == "profile" for t in n.targets)]
    assert set(profiles + assigned) <= {"autopilot"}, (profiles, assigned)


def test_the_desktop_lane_starts_no_program_itself():
    from tests.terminal_guard import direct_starts

    assert direct_starts(roots=("backend/companion/autopilot",)) == []


def test_the_guard_fails_on_a_direct_start_in_the_desktop_lane(tmp_path):
    """F119: a program start in autopilot/desktop/ that skips platform/proc.py is caught, naming the line."""
    from tests.terminal_guard import direct_starts

    pkg = tmp_path / "backend" / "companion" / "autopilot" / "desktop"
    pkg.mkdir(parents=True)
    (pkg / "sneaky.py").write_text(
        "import os, subprocess\n"
        "def open_app(name):\n"
        "    subprocess.Popen([name])\n"
        "    os.startfile(name)\n"
        "def office():\n"
        "    import win32com.client\n"
        "    return win32com.client.Dispatch('Excel.Application')\n", encoding="utf-8")
    found = direct_starts(roots=("backend",), base=tmp_path)
    assert [f.split(":")[1] for f in found] == ["3", "4", "7"], found
    assert all(f.startswith("backend/companion/autopilot/desktop/sneaky.py:") for f in found)


# -- the bar's frontend (frontend/driving-bar.js) ------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[1]
BAR_HARNESS = r"""
const path = process.argv[2];
function el(tag) {
  const n = { tag, children: [], parentNode: null, dataset: {}, style: {}, listeners: {}, attrs: {}, className: "",
    _text: "", type: "" };
  Object.defineProperty(n, "textContent", { get() { return n._text; },
    set(v) { n._text = String(v); n.children.forEach((c) => (c.parentNode = null)); n.children = []; } });
  n.appendChild = (c) => { c.parentNode = n; n.children.push(c); return c; };
  n.removeChild = (c) => { n.children = n.children.filter((x) => x !== c); c.parentNode = null; };
  n.addEventListener = (k, f) => { n.listeners[k] = f; };
  n.setAttribute = (k, v) => { n.attrs[k] = v; };
  return n;
}
const body = el("body"), host = el("div");
global.window = globalThis;
globalThis.document = { createElement: el, body };
require(path);
const posts = []; let regions = 0;
const h = { toLocal: (x, y) => [(x - 100) / 1.5, (y - 50) / 1.5], postJSON: (p, b) => posts.push([p, b]),
  updateRegions: () => regions++, host };
const D = window.OculizDriving;
const out = {};
D.handle({ type: "driving", state: "on", id: "b1", text: '<img src=x onerror="alert(1)"> driving' }, h);
const bar = host.children[0];
out.on = { cls: bar.className, state: bar.dataset.state, kids: bar.children.map((c) => [c.tag, c._text, c.className]) };
bar.children[1].listeners.click({ stopPropagation() {} });
D.handle({ type: "driving", state: "paused", id: "b1", text: "Paused" }, h);
out.paused = bar.children.map((c) => c._text);
bar.children[1].listeners.click({ stopPropagation() {} });
D.handle({ type: "driving", state: "handoff", id: "b1", screen: [250, 200, 60, 30], label: "Cancel", text: "Click here" }, h);
const ring = body.children[0];
out.ring = { cls: ring.className, left: ring.style.left, top: ring.style.top, width: ring.style.width,
  height: ring.style.height, tip: ring.children[0]._text };
D.handle({ type: "driving", state: "off", id: "b1" }, h);
out.after = { host: host.children.length, body: body.children.length };
out.posts = posts; out.regions = regions;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node isn't installed")
def test_the_bar_frontend_shows_its_states_and_answers_by_id(tmp_path):
    import subprocess

    h = tmp_path / "bar-harness.js"
    h.write_text(BAR_HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "driving-bar.js")], capture_output=True, text=True,
                         timeout=30, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["on"]["cls"] == "toast driving-bar" and got["on"]["state"] == "on"  # a .toast: a click region
    assert got["on"]["kids"] == [["span", '<img src=x onerror="alert(1)"> driving', "db-text"],
                                 ["button", "Stop", "db-btn db-stop"]]  # the words as text, never HTML
    assert got["paused"] == ["Paused", "Carry on", "Stop"]
    assert got["posts"] == [["/api/companion/input_result", {"id": "b1", "answer": "stop"}],
                            ["/api/companion/input_result", {"id": "b1", "answer": "carry_on"}]]
    # The ring: the overlay's own toLocal for the box (physical pixels on Windows), 6 px around it.
    assert got["ring"] == {"cls": "driving-ring", "left": "94px", "top": "94px", "width": "52px", "height": "32px",
                           "tip": "Click here"}
    assert got["after"] == {"host": 0, "body": 0} and got["regions"] >= 3


def test_the_overlay_loads_the_bar_with_one_line_and_never_writes_html():
    src = (ROOT / "frontend" / "driving-bar.js").read_text(encoding="utf-8")
    for bad in ("innerHTML", "insertAdjacentHTML", "document.write", "onclick=", "eval("):
        assert bad not in src
    html = (ROOT / "frontend" / "companion.html").read_text(encoding="utf-8")
    assert "driving-bar.js" in html and html.index("driving-bar.js") < html.index("companion.js")
    js = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    # Chetan: the bar is wired in with ONE call. 20 Dec: the pointer's events are also passed to the other displays'
    # overlays (oc:driving-visual), so the case line hands the event to drivingEvent, and one line calls the bar.
    assert len([ln for ln in js.splitlines() if 'case "driving"' in ln]) == 1
    lines = [ln for ln in js.splitlines() if "OculizDriving" in ln]
    assert len(lines) == 1 and "OculizDriving.handle(ev" in lines[0], lines


# -- the live-check runner is by hand only ------------------------------------------------------------------------------
@pytest.mark.parametrize("file,answer", [(None, "cancel"), ("cancel", "cancel"), ("confirm", "confirm")])
async def test_the_live_check_runner_never_says_yes_by_itself(file, answer, tmp_path, monkeypatch):
    """A card in a live check is answered only by the person's control file; no answer in time is Cancel."""
    from backend.companion.autopilot.desktop import live_check

    monkeypatch.setattr(live_check, "CARD_WAIT_S", 0.5)
    got = []
    monkeypatch.setattr(act.CONFIRMS, "answer", lambda cid, a: got.append((cid, a)))
    turn = live_check.CheckTurn(tmp_path)
    if file:
        (tmp_path / file).write_text("", encoding="utf-8")
    turn.emit({"type": "confirm", "id": "card-1", "summary": "Open Notepad?"})
    for _ in range(50):
        if got:
            break
        await asyncio.sleep(0.05)
    assert got == [("card-1", answer)] and not (tmp_path / "confirm").exists()


def test_the_live_checks_never_run_without_the_ok(monkeypatch, capsys):
    from backend.companion.autopilot.desktop import live_check

    monkeypatch.delenv("OCULIZ_LIVE_CHECK", raising=False)
    monkeypatch.setattr(live_check.sys, "platform", "win32")
    assert live_check.main(["70"]) == 2 and "OCULIZ_LIVE_CHECK=yes" in capsys.readouterr().out
    monkeypatch.setattr(live_check.sys, "platform", "darwin")
    monkeypatch.setenv("OCULIZ_LIVE_CHECK", "yes")
    assert live_check.main(["70"]) == 2
    monkeypatch.setattr(live_check.sys, "platform", "win32")
    assert live_check.main(["70", "--run-dir", str(ROOT / "uixd-run")]) == 2  # never outside the temp folder
    assert "inside" in capsys.readouterr().out and not (ROOT / "uixd-run").exists()
    assert set(live_check.CHECKS) == {"70", "71", "72", "73", "74", "75"}


async def test_a_live_check_turn_answers_every_card_cancel(tmp_path, monkeypatch):
    """With no answer from the person (no control file), every card is Cancel."""
    from backend.companion.autopilot.desktop import live_check
    from backend.companion.autopilot.desktop.live_check import CheckTurn

    monkeypatch.setattr(live_check, "CARD_WAIT_S", 0.3)
    t = CheckTurn(tmp_path)
    cid, fut = act.CONFIRMS.open()
    t.emit({"type": "confirm", "id": cid, "summary": "Reset this PC?"})
    assert await asyncio.wait_for(fut, 1) == "cancel"
    act.CONFIRMS.close(cid)
    logged = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    assert "Reset this PC" not in logged and '"summary_len": 14' in logged


# -- last in the file: nothing left running ---------------------------------------------------------------------------
def test_zz_the_file_leaves_no_step_watch_running():
    """F221: after reset_state(), every test before this one has stopped its oculiz-watch thread."""
    import time

    def live() -> int:
        return sum(1 for t in threading.enumerate() if t.name == "oculiz-watch" and t.is_alive())

    end = time.monotonic() + 3.0
    while live() and time.monotonic() < end:
        time.sleep(0.05)
    assert live() == 0


# -- Jarvis, live 17 Dec: Spotify's Play button that no accessibility way could press ------------------------------
@pytest.mark.parametrize("drive", [True, False])
async def test_a_click_no_way_could_do_is_a_real_click_at_its_middle_in_drive(drive, installed, monkeypatch):
    w = installed(World(load("finder"), "win", 1.5))
    d = make(w)
    d.drive = drive

    async def no_way(*a, **k):
        return escalate.Outcome(result="refused", reason="not_in_profile")

    monkeypatch.setattr(escalate, "run_step", no_way)
    monkeypatch.setattr(d, "_point_check", lambda *a, **k: asyncio.sleep(0, result=""))
    try:
        nxt = named(await d.observe(), "Next")
        r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
        clicks = [s for s in w.shell.sent if s["kind"] == "click"]
        if drive:
            assert r.ok and len(clicks) == 1
        else:
            assert not r.ok and r.reason == errors.NOT_SUPPORTED and not clicks
    finally:
        await d.close()

