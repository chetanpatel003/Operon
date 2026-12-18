"""FakeDriver: a scripted Driver for tests. No OS, no browser, no model.

Script it with screens; each screen lists its controls and says which click leads to which screen:

    d = FakeDriver([
        Screen("form", [FakeControl("textbox", "Name"), FakeControl("button", "Next")], on={"Next": "done"}),
        Screen("done", [FakeControl("textbox", "Name"), FakeControl("text", "Thanks")]),
    ])

It records every call in `calls`, can play scripted ActResults (`results`, used after the usual refusals), and
simulates the user: pause() / resume() (mouse or typing in the window) and stop() (Esc, Stop, "stop").
Refs are given per control (role, name, path) and stay the same for the driver's life.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Iterable, Optional

from ..platform import fingerprint as fp_mod
from . import errors
from .types import ActResult, Command, CommandKind, Control, DRIVER_KINDS, Lane, Observation, Screenshot

_ON_CONTROL = frozenset({CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT})


@dataclass
class FakeControl:
    role: str
    name: str
    state: frozenset = frozenset()
    value: Optional[str] = None
    secure: bool = False
    hidden: bool = False
    options: tuple[str, ...] = ()  # for select
    path: tuple[str, ...] = ()  # "" -> made from the order among same-role controls
    destination: Optional[str] = None  # a link's URL (UIX-T, F241); None: unknown
    box: Optional[tuple[float, float, float, float]] = None  # H0: where it is on the screen (logical points)


@dataclass
class Screen:
    name: str
    controls: list[FakeControl]
    data_text: str = ""
    title: str = ""
    where: str = ""
    on: dict[str, str] = field(default_factory=dict)  # a clicked control's name -> the next screen's name
    image: Optional[Screenshot] = None  # H0: this screen's screenshot (observe carries it; click_at needs it)
    sensitive: tuple = ()  # H0: (x, y, w, h) regions sensitive.py would name (sign-in, payment): click_at refused


def names_agree(a: str, b: str) -> bool:
    """H0: a hit-tested element's name and click_at's label agree when one contains the other, ignoring case (an
    element with no name agrees with any label: the label's tier applies, and Verify checks)."""
    a, b = " ".join((a or "").lower().split()), " ".join((b or "").lower().split())
    return not a or not b or a in b or b in a


class FakeDriver:
    def __init__(self, screens: Iterable[Screen], start: str = "", lane: Lane = Lane.WEB,
                 results: Iterable[ActResult] = ()):
        self.lane = lane
        self.screens = {s.name: s for s in screens}
        if not self.screens:
            raise ValueError("FakeDriver needs at least one screen")
        self.current = start or next(iter(self.screens))
        self.history: list[str] = []
        self.results = list(results)
        self.calls: list[tuple] = []
        self.closed = 0  # how many times close() ran its body (stays 1 however often it is called)
        self._refs: dict[tuple, int] = {}
        self._paused = False
        self._stopped = False

    # -- the user ------------------------------------------------------------------------------------------------
    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def stop(self) -> None:
        self._stopped = True

    # -- Driver --------------------------------------------------------------------------------------------------
    def pause_requested(self) -> bool:
        return self._paused

    def stop_requested(self) -> bool:
        return self._stopped

    async def observe(self) -> Observation:
        self.calls.append(("observe",))
        s = self.screens[self.current]
        return Observation(lane=self.lane, controls=tuple(c for c, _ in self._visible()), data_text=s.data_text,
                           title=s.title or s.name, where=s.where, window_id="fake", ts=time.time(), image=s.image)

    async def find(self, fingerprint: dict) -> Optional[Control]:
        self.calls.append(("find", dict(fingerprint or {})))
        if self.closed:
            return None
        visible = self._visible()
        flat = [dict(c.fingerprint, kind=c.role) for c, _ in visible]
        hit = fp_mod.find(fingerprint, flat)
        return None if hit is None else visible[flat.index(hit[0])][0]

    async def act(self, command: Command) -> ActResult:
        self.calls.append(("act", command))
        t0 = time.monotonic()

        def done(ok: bool, changed=None, reason: str = "") -> ActResult:
            return ActResult(ok=ok, changed=changed, reason=reason, ms=int((time.monotonic() - t0) * 1000))

        if self.closed:
            return done(False, reason=errors.DRIVER_CLOSED)
        if self._stopped:
            return done(False, reason=errors.STOPPED)
        if command.kind not in DRIVER_KINDS:
            return done(False, reason=errors.NOT_SUPPORTED)
        target: Optional[FakeControl] = None
        if command.kind in _ON_CONTROL:
            by_ref = {c.ref: fc for c, fc in self._visible()}
            target = by_ref.get(command.ref) if command.ref is not None else None
            if target is None:
                return done(False, reason=errors.NO_SUCH_CONTROL)
            if "disabled" in target.state:
                return done(False, reason=errors.CONTROL_DISABLED)
            if target.secure and command.kind != CommandKind.CLICK:
                return done(False, reason=errors.SECURE_FIELD)
        if self.results:
            return self.results.pop(0)

        k = command.kind
        if k == CommandKind.CLICK_AT:
            return self._click_at(command, done)
        if k in (CommandKind.DRAG, CommandKind.HOVER):
            # Freefall parity: both points held to the screenshot, like click_at; a drag's pick-up named like it
            s = self.screens[self.current]
            pts = [(command.x, command.y)] + ([(command.x2, command.y2)] if k == CommandKind.DRAG else [])
            if s.image is None or any(px is None or py is None or not s.image.contains(px, py) for px, py in pts):
                return done(False, reason=errors.OFF_WINDOW)
            for px, py in pts:
                if any(rx <= px < rx + rw and ry <= py < ry + rh for rx, ry, rw, rh in s.sensitive):
                    return done(False, reason=errors.SENSITIVE_REGION)
                hit = self._hit(px, py)
                if hit is not None and hit.secure:
                    return done(False, reason=errors.SECURE_FIELD)
            return done(True, changed=None)
        if k == CommandKind.CLICK:
            nxt = self.screens[self.current].on.get(target.name)
            if nxt:
                self._go(nxt)
                return done(True, changed=True)
            return done(True, changed=False)
        if k == CommandKind.TYPE:
            old, target.value = target.value, command.text
            return done(True, changed=old != command.text)
        if k == CommandKind.SELECT:
            if target.options and command.text not in target.options:
                return done(False, reason=errors.BAD_ARGUMENT)
            old, target.value = target.value, command.text
            return done(True, changed=old != command.text)
        if k == CommandKind.OPEN_URL:
            for s in self.screens.values():
                if s.where and s.where == command.url:
                    self._go(s.name)
                    return done(True, changed=True)
            return done(True, changed=False)
        if k == CommandKind.BACK:
            if not self.history:
                return done(True, changed=False)
            self.current = self.history.pop()
            return done(True, changed=True)
        if k == CommandKind.WAIT_FOR:
            s = self.screens[self.current]
            seen = s.data_text + " " + " ".join(c.name for c in s.controls if not c.hidden)
            return done(True, changed=False) if command.text in seen else done(False, reason=errors.STEP_TIMEOUT)
        return done(True, changed=None)  # key, scroll, open_app: nothing scripted

    async def close(self) -> None:
        self.calls.append(("close",))
        if not self.closed:
            self.closed = 1

    # -- internals -----------------------------------------------------------------------------------------------
    def _go(self, name: str) -> None:
        self.history.append(self.current)
        self.current = name

    def _click_at(self, command: Command, done) -> ActResult:
        """H0: a point of this screen's screenshot: inside it, not on a secure field or a sensitive region."""
        s = self.screens[self.current]
        x, y = command.x, command.y
        if s.image is None or x is None or y is None or not s.image.contains(x, y):
            return done(False, reason=errors.OFF_WINDOW)
        if any(rx <= x < rx + rw and ry <= y < ry + rh for rx, ry, rw, rh in s.sensitive):
            return done(False, reason=errors.SENSITIVE_REGION)
        hit = next((fc for c, fc in self._visible() if fc.box and fc.box[0] <= x < fc.box[0] + fc.box[2]
                    and fc.box[1] <= y < fc.box[1] + fc.box[3]), None)
        if hit is not None and hit.secure:
            return done(False, reason=errors.SECURE_FIELD)
        if hit is not None and not names_agree(hit.name, command.text):
            return done(False, reason=errors.NO_SUCH_CONTROL)  # what is there isn't what the label says
        nxt = self.screens[self.current].on.get(hit.name) if hit is not None else None
        if nxt:
            self._go(nxt)
            return done(True, changed=True)
        return done(True, changed=False)

    def _hit(self, x: float, y: float) -> Optional[FakeControl]:
        return next((fc for c, fc in self._visible() if fc.box and fc.box[0] <= x < fc.box[0] + fc.box[2]
                     and fc.box[1] <= y < fc.box[1] + fc.box[3]), None)

    def _visible(self) -> list[tuple[Control, FakeControl]]:
        s = self.screens[self.current]
        seen: dict[str, int] = {}
        out = []
        for fc in s.controls:
            i = seen.get(fc.role, 0)
            seen[fc.role] = i + 1
            if fc.hidden:
                continue
            path = list(fc.path) or ["Fake", f"{fc.role}:{i}"]
            key = (fc.role, fc.name, tuple(path))
            ref = self._refs.setdefault(key, len(self._refs) + 1)
            out.append((Control(ref=ref, role=fc.role, name=fc.name, state=frozenset(fc.state),
                                value=None if fc.secure else fc.value, box=fc.box,
                                fingerprint={"role": fc.role, "name": fc.name, "path": path},
                                secure=fc.secure, hidden=False, destination=fc.destination), fc))
        return out
