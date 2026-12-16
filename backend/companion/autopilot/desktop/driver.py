"""DesktopDriver: the desktop lane's Driver (docs/ui-executor-design.md; tests/ui_driver_contract.py).

It drives one app window through the platform layer, in logical points on every OS (each platform converts
inside: Retina on macOS, DPI scale on Windows).

    observe()   the window's visible controls (platform.snapshot: role, name, state, value, secure, fingerprint)
                and its text; a dialog the app opened since driving started is listed with it
    act()       click and type run the escalation ladder (escalate.run_step): the accessibility press or
                set_value first (Accessibility on macOS, UI Automation on Windows), then a click through the Rust
                shell (synthetic input tagged OCULIZ_INJECTED), then the keyboard; each way finds the control again
                by fingerprint, goes through act() and the trust gate, and is checked afterwards. The gate decides;
                this driver never does. It refuses on its own only what no check may allow: a ref not on the
                screen now (no_such_control) and typing into a secure field (secure_field).
    find()      fingerprint.find on a fresh look (role, name, tree path; never a pixel position)

    open_app    the terminal's own launch step (terminal/tiers.launch -> run.expand), carried by an open_app action
                through act() and the gate in this driver's own profile (F233: no term_read borrowed), so
                platform/apps.launch starts it through platform/proc.py and the COM guard (F119) holds; a path, a never-open app (password managers) or an app that isn't installed is
                refused before anything starts. The new app's window is a new driver's: this one stays on its own.

Not here (each says not_supported): key (act() has no key action, so a key is never sent around the gate: F218),
scroll and a non-combobox select (the platform layer has no scroll, select or expand: F216), back and open_url
(the web lane's).
"""

from __future__ import annotations

import asyncio
import time
from typing import Optional

from ... import escalate, platform
from ...platform import fingerprint as fp_mod
from .. import errors
from ..types import (PROFILE_NAME, ActResult, Command, CommandKind, Control, DRIVER_KINDS, Lane, Observation,
                     TaskLimits)
from . import controls as ctl
from . import handoff
from .bar import DrivingBar
from .look import Scope, WindowHost, gather
from .signals import Signals

_ON_CONTROL = frozenset({CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT})
WAIT_POLL_S = 0.5
NAME_MIN = 0.8  # find(): how close a name must be (fingerprint.name_score) for the same control

# What sensitive.py found (escalate's "sensitive" result) -> the executor's reason codes. All go to the user.
SENSITIVE = {"sign_in": errors.SIGN_IN, "code": errors.TWO_FACTOR, "payment": errors.PAYMENT,
             "captcha": errors.CAPTCHA, "dialog": errors.UNEXPECTED_DIALOG}


def _host():
    from ... import session

    return session.HOST


class DesktopDriver:
    lane = Lane.DESKTOP

    def __init__(self, turn, window: dict, host=None, profile: str = PROFILE_NAME,
                 limits: TaskLimits = TaskLimits(), watch: bool = True, poll: bool = True,
                 clock=time.monotonic, sleep=asyncio.sleep) -> None:
        self.turn = turn
        self.profile = profile
        self.limits = limits
        self.user_asked = False  # the loop sets it for a command the user approved (Check, the plan card)
        self._confirmed: Optional[Command] = None  # F238: the one command the user said yes to on Check's card
        self._clock, self._sleep = clock, sleep
        base = host if host is not None else _host()
        self.scope = Scope.start(window)
        self.host = WindowHost(base, self.scope)
        self.signals = Signals(lambda: platform.get().cursor(), cancel=getattr(turn, "cancel", None))
        self.signals.start(watch=getattr(base, "watch", None) if watch else None, poll=poll)
        self._refs = ctl.Refs()
        self._raw: dict[int, dict] = {}
        self._ours: frozenset = frozenset()
        self.closed = False
        self.last_outcome: Optional[escalate.Outcome] = None  # the ladder's last answer (the trace has its steps)
        self.bar = DrivingBar(turn, self)
        pid = int((window or {}).get("pid") or 0)
        if self.lane == Lane.DESKTOP and pid > 0:
            # PR F: an Electron app (Slack, VS Code, …) shows its tree only with AXManualAccessibility on: tried once
            # per process; "unsupported" is remembered and never retried. Never a browser (BrowserDriver, lane web).
            switch = getattr(platform.get(), "app_accessibility", None)
            state = switch(pid) if callable(switch) else "not_electron"
            if state in ("on", "unsupported"):
                try:
                    turn.tr.step("app_accessibility", {}, state)
                except Exception:
                    pass

    async def show_bar(self) -> None:
        """The "Oculiz is driving" bar on the overlay (Stop; Carry on while paused). close() takes it away."""
        await self.bar.show()

    # -- the user ------------------------------------------------------------------------------------------------
    def pause_requested(self) -> bool:
        return self.signals.pause_requested()

    def stop_requested(self) -> bool:
        return self.signals.stop_requested()

    def stop(self) -> None:
        self.signals.stop()

    def carry_on(self) -> None:
        self.signals.carry_on()

    def confirm_next(self, command: Command) -> None:
        """F238 (UIX-T): the user's yes on Check's card for exactly this command: act()'s confirmed for its first way."""
        self._confirmed = command

    # -- Driver --------------------------------------------------------------------------------------------------
    async def observe(self) -> Observation:
        if self.closed:
            return Observation(lane=self.lane, controls=(), window_id=None, ts=time.time())
        raw, _look, win = await asyncio.to_thread(gather, self.scope)
        seen: set = set()
        out, by_ref = [], {}
        for c in raw:
            ref = self._refs.ref(c, seen)
            by_ref[ref] = c
            out.append(ctl.to_control(c, ref))
        self._raw = by_ref
        title = str(win.get("title") or "")
        image = None
        wanted, self._shot_next = getattr(self, "_shot_next", False), False
        if wanted or not any(not str((c.get("path") or [""])[0]).startswith("menubar") for c in raw):
            # H2: the tree gave nothing usable, or the last step's target wasn't in it: the window's picture, once
            image = await asyncio.to_thread(self._screenshot)
        return Observation(lane=self.lane, controls=tuple(out), data_text=ctl.data_text(title, raw), title=title,
                           where=self.scope.app, window_id=str(self.scope.window.get("hwnd") or "") or None,
                           ts=time.time(), image=image)

    def want_screenshot(self) -> None:
        """H2: the loop's hint after a step failed (no such control, or nothing changed): the next look carries a
        screenshot even when the tree lists controls, once."""
        self._shot_next = True

    def _screenshot(self):
        """H2: the display the window is on, as types.Screenshot (its pixels, its origin, pixels per point), or None.
        The same capture as Guide's screen turns (platform.capture: Oculiz's own windows left out). No image when a
        secure field has focus, or when the intent call's screen_policy is "never". Kept in memory for this step's
        Decide call only; never stored or traced."""
        from ..types import Screenshot

        P = platform.get()
        try:
            f = P.focused()
        except Exception:
            f = None
        if f and (f.get("password") or f.get("secure")):
            return None  # never a picture of a password field being filled
        try:
            from ... import intent_config

            if intent_config.get("screen_policy") == "never":
                return None
        except Exception:
            pass
        try:
            wins = P.windows()
            x, y, w, h = self.scope.window.get("rect") or (0, 0, 0, 0)
            cx, cy = x + w / 2, y + h / 2
            mon = next((m for m in wins.displays if m.x <= cx < m.x + m.w and m.y <= cy < m.y + m.h), None) \
                or (wins.displays[0] if wins.displays else None)
            shot = P.capture(mon) if mon is not None else None
        except Exception:
            return None
        if shot is None or not getattr(shot, "b64", "") or not mon.w:
            return None
        try:
            self.turn.tr.step("observe_via", {}, "screenshot")
        except Exception:
            pass
        return Screenshot(b64=shot.b64, px=(int(shot.w), int(shot.h)), origin=(float(mon.x), float(mon.y)),
                          scale=float(shot.w) / float(mon.w))

    async def find(self, fingerprint: dict) -> Optional[Control]:
        if self.closed:
            return None
        obs = await self.observe()
        refs = list(self._raw)
        raws = [self._raw[r] for r in refs]
        hit = fp_mod.find(fingerprint, raws)
        if hit is None:
            return None
        # A gone control's place in a flat list (tag_paths) is taken by its neighbour: the path alone mustn't carry
        # a control with another name past the threshold. Same role, a close name, then the path.
        if fp_mod.name_score(str((fingerprint or {}).get("name") or ""), str(hit[0].get("name") or "")) < NAME_MIN:
            return None
        return obs.control(refs[raws.index(hit[0])])

    async def act(self, command: Command) -> ActResult:
        t0 = time.monotonic()

        def done(ok: bool, changed=None, reason: str = "") -> ActResult:
            return ActResult(ok=ok, changed=changed, reason=reason, ms=int((time.monotonic() - t0) * 1000))

        if self.closed:
            return done(False, reason=errors.DRIVER_CLOSED)
        if self.stop_requested():
            return done(False, reason=errors.STOPPED)
        if command.kind not in DRIVER_KINDS:
            return done(False, reason=errors.NOT_SUPPORTED)
        if self.pause_requested():
            return done(False, reason=errors.PAUSED)
        k = command.kind
        if k in _ON_CONTROL:
            if command.ref is None:
                return done(False, reason=errors.NO_SUCH_CONTROL)
            obs = await self.observe()  # on the screen now, not when the model looked
            c, raw = obs.control(command.ref), self._raw.get(command.ref)
            if c is None or raw is None:
                return done(False, reason=errors.NO_SUCH_CONTROL)
            if "disabled" in c.state:
                return done(False, reason=errors.CONTROL_DISABLED)
            if c.secure and k != CommandKind.CLICK:
                return done(False, reason=errors.SECURE_FIELD)
            confirmed, self._confirmed = self._confirmed is command, None
            if k == CommandKind.CLICK:
                return await self._step(raw, "click", None, done, confirmed=confirmed)
            if k == CommandKind.SELECT and str(raw.get("kind") or "") != "combobox":
                return done(False, reason=errors.NOT_SUPPORTED)  # F216: no select/expand in the platform layer
            return await self._step(raw, "set_value", command.text, done, confirmed=confirmed)
        if k == CommandKind.WAIT_FOR:
            return await self._wait_for(command.text, done)
        if k == CommandKind.OPEN_APP:
            return await self._open_app(command.app, done)
        if k == CommandKind.KEY:
            return await self._key(command, done)
        if k == CommandKind.CLICK_AT:
            return await self._click_at(command, done)
        return done(False, reason=errors.NOT_SUPPORTED)  # scroll (F216), back, open_url

    # -- PR G: a key or a shortcut in the front app (Spotify, Keynote, Finder) ------------------------------------
    async def _key(self, command: Command, done) -> ActResult:
        """The same rules as the browser (autopilot/keys.py): the app's own window in front, a letter, digit or Space
        never into a text field (unknown focus: a card), a combination by its tier, never with a secure field focused;
        then act() and the gate; through the shell (the front-pid and secure-input checks again, in Rust)."""
        from .. import keys as keys_mod
        from ..gated import Gate

        name = keys_mod.SHELL_NAME.get(command.key or "")
        pid = int(self.scope.window.get("pid") or 0)
        if name is None or pid <= 0:
            return done(False, reason=errors.NOT_SUPPORTED)
        if not self._front_is_this_app(pid):
            return done(False, reason=errors.NOT_SUPPORTED)  # a key goes only to the app the task is in, in front
        why = await keys_mod.check(command.key or "", self.scope.app, self._focus_kind,
                                   lambda t: keys_mod.ask_card(self.turn, t), self._unsaved)
        if why:
            return done(False, reason=why)

        async def send() -> ActResult:
            try:
                ok = await asyncio.to_thread(platform.get().input, "browser", what="key", key=name, pid=pid)
            except Exception:
                ok = False
            return done(bool(ok), changed=None, reason="" if ok else errors.NOT_SUPPORTED)

        gate = getattr(self, "_key_gate", None) or Gate(self.turn, self.host)
        self._key_gate = gate
        r = await gate.run(command, None, self.scope.app, send)
        if r.ok:
            keys_mod.keep_undo(self.turn, command.key or "", pid)
        return r

    # -- H2: a click at a point of this turn's screenshot ----------------------------------------------------------
    async def _click_at(self, command: Command, done) -> ActResult:
        """Only the app in front, inside its window; what is really at the point (Accessibility) must not be a secure
        field or a sensitive region, and its name must agree with the label; then act() and the gate, the shell's
        click, and Verify like any click."""
        from ... import sensitive
        from ..fake_driver import names_agree
        from ..gated import Gate

        x, y = command.x, command.y
        pid = int(self.scope.window.get("pid") or 0)
        if x is None or y is None or pid <= 0 or not self._front_is_this_app(pid):
            return done(False, reason=errors.OFF_WINDOW)
        try:
            front = platform.get().windows().front or {}
        except Exception:
            front = {}
        rx, ry, rw, rh = front.get("rect") or self.scope.window.get("rect") or (0, 0, 0, 0)
        if not (rx <= x < rx + rw and ry <= y < ry + rh):
            return done(False, reason=errors.OFF_WINDOW)
        try:
            hit = await asyncio.to_thread(platform.get().element_at, x, y, True)
        except Exception:
            hit = None
        if hit:
            if hit.get("password") or hit.get("secure"):
                return done(False, reason=errors.SECURE_FIELD)
            if sensitive.classify(list(self._raw.values()) + [dict(hit)], target=dict(hit)) is not None:
                return done(False, reason=errors.SENSITIVE_REGION)
            if not names_agree(str(hit.get("name") or ""), command.text or ""):
                return done(False, reason=errors.NO_SUCH_CONTROL)

        async def send() -> ActResult:
            try:
                ok = await asyncio.to_thread(platform.get().input, "click", x=x, y=y)
            except Exception:
                ok = False
            return done(bool(ok), changed=None, reason="" if ok else errors.NOT_SUPPORTED)

        gate = getattr(self, "_key_gate", None) or Gate(self.turn, self.host)
        self._key_gate = gate
        return await gate.run(command, None, self.scope.app, send)

    def _front_is_this_app(self, pid: int) -> bool:
        try:
            front = platform.get().windows().front or {}
        except Exception:
            return False
        return int(front.get("pid") or 0) == pid

    async def _focus_kind(self) -> str:
        from .. import keys as keys_mod

        try:
            f = await asyncio.to_thread(platform.get().focused)
        except Exception:
            f = None
        if not f:
            return keys_mod.UNKNOWN
        if f.get("password") or f.get("secure"):
            return keys_mod.SECURE
        return keys_mod.TEXT if str(f.get("kind") or "") in ("edit", "combobox") else keys_mod.OTHER

    async def _unsaved(self) -> bool:
        """The window shows unsaved changes: macOS puts "Edited" in a document window's title."""
        try:
            front = platform.get().windows().front or {}
        except Exception:
            return False
        return "edited" in str(front.get("title") or "").lower()

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.signals.close()
        await self.bar.hide()

    # -- internals -----------------------------------------------------------------------------------------------
    async def _step(self, raw: dict, kind: str, value: Optional[str], done, confirmed: bool = False) -> ActResult:
        x, y, w, h = raw["rect"]
        self.signals.expect(x + w / 2, y + h / 2)
        try:
            out = await escalate.run_step(self.turn, self.host, fp_mod.fingerprint(raw), kind,
                                          label=str(raw.get("name") or ""), value=value, user_asked=self.user_asked,
                                          profile=self.profile, ours=self._ours, confirmed=confirmed)
        finally:
            self.signals.done_acting()
        self.last_outcome = out
        ok, changed, reason = self.result_of(out)
        if ok and changed:
            self._ours = out.ours
        if reason == errors.NOTHING_CHANGED:
            # Every way that ran changed nothing: the step goes to the user, ringed, as Guide hands it over.
            reason = handoff.to_guide(self, out.hit or raw, out.reason or "no_change")
        return done(ok, changed=changed, reason=reason)

    @staticmethod
    def result_of(out: "escalate.Outcome") -> tuple[bool, Optional[bool], str]:
        """The ladder's answer as (ok, changed, errors code).

        done -> ran and changed. unsure after a way really ran -> it ran; whether it worked is Verify's to say
        (changed None), except that the target vanishing or something else changing is a change. failed (every
        way that ran changed nothing) -> nothing_changed. Sensitive screens, the gate's no and Stop -> their codes."""
        r = out.result
        ran = any(a.result not in ("not_attempted", "declined", "cancelled", "refused") for a in out.attempts)
        if r == escalate.DONE:
            return True, True, ""
        if r == "sensitive":
            return False, None, SENSITIVE.get(out.reason, errors.UNEXPECTED_DIALOG)
        if r == "not_found" or (r == escalate.UNSURE and not ran):
            return False, None, errors.NO_SUCH_CONTROL
        if r == "declined":
            return False, None, errors.DECLINED
        if r == "cancelled":
            return False, None, errors.STOPPED
        if r == "refused":
            return False, None, errors.NOT_SUPPORTED  # this profile may not do that (act(): refused:not_in_profile)
        if r == escalate.FAILED:
            return False, False, errors.NOTHING_CHANGED if ran else errors.NOT_SUPPORTED
        if out.reason in ("target_gone", "other_change"):
            return True, True, ""
        return True, None, ""

    async def _open_app(self, app: str, done) -> ActResult:
        reason = await launch_app(self.turn, self.host, app, profile=self.profile, user_asked=self.user_asked)
        return done(True, changed=None) if not reason else done(False, reason=reason)

    async def _wait_for(self, text: str, done) -> ActResult:
        deadline = self._clock() + self.limits.step_seconds
        needle = (text or "").strip().lower()
        while True:
            if self.stop_requested():
                return done(False, reason=errors.STOPPED)
            obs = await self.observe()
            seen = " ".join([obs.title, obs.data_text, *(c.name for c in obs.controls)]).lower()
            if needle and needle in seen:
                return done(True, changed=False)
            if self._clock() >= deadline:
                return done(False, reason=errors.STEP_TIMEOUT)
            await self._sleep(WAIT_POLL_S)


async def launch_app(turn, host, app: str, *, profile: str, user_asked: bool = False) -> str:
    """Open an installed app by its name: the terminal's own app launch (terminal/tiers.launch -> run.expand), each step
    through act() and the gate (F233). "" when it opened, else an errors code. The desktop driver's open_app and the
    engine's opener (G1, no window needed) both use it."""
    from ... import act as act_mod
    from ... import terminal
    from ...terminal import run as run_mod
    from ...terminal import tiers

    name = str(app or "").strip()
    if not name or len(name) > 80:
        return errors.BAD_ARGUMENT
    os_name = "win" if str(platform.get().name).lower().startswith("win") else "mac"
    home = terminal.home()
    try:
        cmd = tiers.launch(name, tiers.Ctx(dialect="powershell" if os_name == "win" else "bash", home=home,
                                           win=os_name == "win"))
    except tiers.Never:
        return errors.TIER_NEVER
    if cmd.verb != "launch_app":
        return errors.BAD_ARGUMENT  # a path: only an installed app, by its name
    rc = run_mod.RunCtx(str(getattr(getattr(turn, "task", None), "id", "") or "autopilot"), home, os_name, cwd=home)
    o = await asyncio.to_thread(run_mod.expand, cmd, rc)
    if o.error or not o.steps:
        return errors.NOT_SUPPORTED  # not installed, as far as Oculiz can see
    for step in o.steps:
        res = await act_mod.act(turn, host, act_mod.Action("open_app", {"_step": step, "_rc": rc}, label=name,
                                                            user_asked=user_asked), profile=profile)
        if res.status == "declined":
            return errors.DECLINED
        if res.status == "cancelled":
            return errors.STOPPED
        if not res.ok:
            return errors.NOT_SUPPORTED
    return ""

