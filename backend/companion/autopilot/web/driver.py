"""WebDriver: the Driver protocol (autopilot/driver.py) for Oculiz's own browser window.

Mechanics only. It never decides whether a command may run (Check, UIX-A, and the trust gate do). It refuses on its
own what no check may allow: a ref that isn't on the screen (no_such_control) and typing into a secure field
(secure_field, checked again in the page right before typing). Everything else is carried out or reported:

- a download or a file chooser a step triggers is cancelled and reported (reason `download` / `upload`), never done;
- a new tab or popup becomes the window's active page (take_events(["popup"]) tells the loop; `domains` lists the
  hosts the window has been on, for the 3-domain limit);
- after Stop, every act returns `stopped`; while the user is using the window, `paused`.

Observation.data_text is the page's own text, to be shown to a model only as fenced DATA.
"""

from __future__ import annotations

import asyncio
import time
from typing import Optional
from urllib.parse import urlparse

from ...platform import fingerprint as fp_mod
from .. import errors
from ..types import CHAR_KEYS, ActResult, Command, CommandKind, Control, DRIVER_KINDS, KEYS, Lane, Observation

# Fix 5: what holds focus, for a letter, digit or Space key: "secure", "text" (an input, a textarea, a select, an editable
# element) or "other" (the page, a button, a player)
FOCUS_KIND_JS = """() => { const e = document.activeElement; if (!e || e === document.body) return "other";
  if (e.isContentEditable) return "text"; const t = (e.tagName || "").toUpperCase();
  if (t === "INPUT") return (e.type || "").toLowerCase() === "password" ? "secure" : "text";
  return (t === "TEXTAREA" || t === "SELECT") ? "text" : "other"; }"""
from . import snapshot as snap
from .window import Window

KEY_NAMES = {"Space": " "}  # the executor's names that Playwright spells differently
SETTLE_S = 0.25
NAME_MATCH = 0.6  # least name_score for find() to call a control the same one
_GONE = ("not attached", "detached", "is not connected", "Element is not")
_NAVIGATED = ("Execution context was destroyed", "navigation", "Target closed", "Frame was detached")


def _is_timeout(e: Exception) -> bool:
    return type(e).__name__ == "TimeoutError"


class WebDriver:
    lane = Lane.WEB

    def __init__(self, window: Window, *, step_seconds: float = 60.0) -> None:
        self.w = window
        self.step_seconds = step_seconds
        self._refs = snap.RefTable()
        self._targets: dict[int, tuple] = {}  # ref -> (frame, index in that frame's list, secure)
        self._last: Optional[Observation] = None  # the last look: the gate names its control and site
        self.gate = None  # F237 (UIX-Z): autopilot/gated.Gate; autopilot/turn.py always attaches one

    @classmethod
    async def open(cls, *, step_seconds: float = 60.0, **window_args) -> "WebDriver":
        """Open Oculiz's browser window (visible unless a test says headless) and drive it."""
        return cls(await Window(**window_args).open(), step_seconds=step_seconds)

    # -- the user: pause and stop (plain flag reads) ---------------------------------------------------------
    def pause_requested(self) -> bool:
        return self.w.paused()

    def stop_requested(self) -> bool:
        return self.w.stop

    def take_over(self) -> None:
        self.w.take_over()

    def resume(self) -> None:
        """"Carry on": the user hands the window back."""
        self.w.resume()

    def request_stop(self) -> None:
        self.w.request_stop()

    def clear_stop(self) -> None:
        self.w.clear_stop()

    def take_events(self, kinds):
        return self.w.take_events(kinds)

    @property
    def launch_record(self):
        """How the browser was started (executable, args, time): for the trace."""
        return self.w.launch_record

    @property
    def domains(self) -> list[str]:
        return list(self.w.domains)

    # -- observe ---------------------------------------------------------------------------------------------
    async def observe(self) -> Observation:
        page = self.w.active
        if self.w.closed or page is None:
            self._targets = {}
            return Observation(lane=Lane.WEB, controls=(), ts=time.time())
        last: Optional[Exception] = None
        for _ in range(4):
            try:
                return await self._observe_page(page)
            except Exception as e:  # the page navigated under us: wait for it and look again
                last = e
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=3000)
                except Exception:
                    pass
                await asyncio.sleep(0.1)
        raise RuntimeError("The page wouldn't hold still to be read.") from last

    async def _observe_page(self, page) -> Observation:
        main = page.main_frame
        parts = [(main, (0.0, 0.0), await main.evaluate(snap.SNAPSHOT_JS, {"max": snap.MAX_CONTROLS, "maxText": snap.MAX_TEXT}))]
        for fr in page.frames:
            if fr == main or len(parts[0][2]["items"]) + sum(len(p[2]["items"]) for p in parts[1:]) >= snap.MAX_CONTROLS:
                continue
            try:
                box = await (await fr.frame_element()).bounding_box()
                if not box or box["width"] <= 0 or box["height"] <= 0:
                    continue
                room = snap.MAX_CONTROLS - sum(len(p[2]["items"]) for p in parts)
                parts.append((fr, (box["x"], box["y"]), await fr.evaluate(
                    snap.SNAPSHOT_JS, {"max": room, "maxText": 2000})))
            except Exception:
                continue  # a frame that went away or can't be read is simply not listed
        flat = [(fr, off, it) for fr, off, data in parts for it in data["items"]]
        refs = self._refs.assign(parts[0][2]["docId"], [it for _, _, it in flat])
        controls, targets = [], {}
        for ref, (fr, off, it) in zip(refs, flat):
            controls.append(snap.to_control(ref, it, off))
            targets[ref] = (fr, it["i"], bool(it["secure"]))
        self._targets = targets
        text = "\n\n".join(d["text"] for _, _, d in parts if d["text"])[:snap.MAX_TEXT]
        top = parts[0][2]
        self._last = Observation(lane=Lane.WEB, controls=tuple(controls), data_text=text, title=top["title"],
                                 where=top["url"],
                                 window_id=str(self.w.pages.index(page)) if page in self.w.pages else None,
                                 ts=time.time())
        return self._last

    async def find(self, fingerprint: dict) -> Optional[Control]:
        if self.w.closed or not fingerprint:
            return None
        obs = await self.observe()
        want = fingerprint.get("name", "")
        # On a web page the name is the main signal: a control with a different name is a different control, however
        # alike its place in the tree. (platform/fingerprint.py alone would match "Next" to a neighbour "Cancel".)
        flat = [{"role": c.role, "name": c.name, "path": c.fingerprint.get("path", []), "_c": c} for c in obs.controls
                if not want or fp_mod.name_score(want, c.name) >= NAME_MATCH]
        hit = fp_mod.find(fingerprint, flat)
        return hit[0]["_c"] if hit else None

    # -- act -------------------------------------------------------------------------------------------------
    async def act(self, command: Command) -> ActResult:
        t0 = time.monotonic()

        def res(ok: bool, changed=None, reason: str = "") -> ActResult:
            return ActResult(ok=ok, changed=changed, reason=reason, ms=int((time.monotonic() - t0) * 1000))

        if self.w.closed or self.w.active is None:
            return res(False, reason=errors.DRIVER_CLOSED)
        if self.w.stop:
            return res(False, reason=errors.STOPPED)
        if command.kind not in DRIVER_KINDS or command.kind == CommandKind.OPEN_APP:
            return res(False, reason=errors.NOT_SUPPORTED)
        if command.kind != CommandKind.WAIT_FOR and self.w.paused():
            return res(False, reason=errors.PAUSED)
        if self.gate is not None:
            # F237: the trust gate first (act() with this driver's own perform); the page only if it passes
            from ..gated import focus_of, screen_of

            last = self._last
            ctl = last.control(command.ref) if (last is not None and command.ref is not None) else None
            return await self.gate.run(command, ctl, last.where if last is not None else "",
                                       lambda: self._page_step(command, res),
                                       focus=focus_of(last) if command.kind == CommandKind.KEY else None,
                                       screen=screen_of(command, last))
        return await self._page_step(command, res)

    async def _page_step(self, command: Command, res) -> ActResult:
        self.w.take_events(["download", "upload"])  # anything left over from before this step isn't this step's
        try:
            return await self._act(command, res)
        except Exception as e:
            msg = str(e)
            if _is_timeout(e):
                return res(False, reason=errors.STEP_TIMEOUT)
            if any(m in msg for m in _GONE):
                return res(False, reason=errors.NO_SUCH_CONTROL)
            if any(m in msg for m in _NAVIGATED):
                return res(True, True)  # the step started a navigation that replaced the page
            if self.w.closed or "has been closed" in msg:
                return res(False, reason=errors.DRIVER_CLOSED)
            return res(False, reason=errors.NOTHING_CHANGED)

    async def _act(self, c: Command, res) -> ActResult:
        k = c.kind
        if k == CommandKind.CLICK_AT:
            return res(False, reason=errors.NOT_SUPPORTED)  # H0: Oculiz's own window is going (H1); no click_at here
        if k == CommandKind.WAIT_FOR:
            return await self._wait_for(c.text, res)
        if k == CommandKind.OPEN_URL:
            return await self._open_url(c.url, res)
        if k == CommandKind.BACK:
            return await self._back(res)
        before = await self._signature()
        if k == CommandKind.KEY:
            if c.key not in KEYS:
                return res(False, reason=errors.BAD_ARGUMENT)
            if c.key in CHAR_KEYS or c.key == "Space":
                # fix 5: a letter, digit or Space never goes into a text field (it would type there), never a secure one
                focus = await self.w.active.evaluate(FOCUS_KIND_JS)
                if focus == "secure":
                    return res(False, reason=errors.SECURE_FIELD)
                if focus == "text":
                    return res(False, reason=errors.NOT_SUPPORTED)
            with self.w.driving():
                await self.w.active.keyboard.press(KEY_NAMES.get(c.key, c.key))
        elif k == CommandKind.SCROLL:
            if c.direction not in ("up", "down"):
                return res(False, reason=errors.BAD_ARGUMENT)
            page = self.w.active
            vw, vh = await page.evaluate("[innerWidth, innerHeight]")
            with self.w.driving():
                await page.mouse.move(vw / 2, vh / 2)
                await page.mouse.wheel(0, (0.8 if c.direction == "down" else -0.8) * vh)
        else:  # click, type, select: on a control
            el = await self._element(c.ref)
            if el is None:
                return res(False, reason=errors.NO_SUCH_CONTROL)
            bad = await self._on_control(k, el, c)
            if bad:
                return res(False, reason=bad)
        return await self._after(before, res)

    async def _on_control(self, k: CommandKind, el, c: Command) -> str:
        """Carry out click/type/select on an element. Returns a reason code when refused, "" when done."""
        info = await el.evaluate("(e) => ({tag: e.tagName.toLowerCase(), disabled: !!(e.disabled || e.getAttribute('aria-disabled') === 'true' || (e.closest && e.closest('fieldset[disabled]'))), readonly: !!e.readOnly})")
        if k == CommandKind.TYPE:
            # the last line of defence, checked in the page right now (the field may have turned into a password box)
            if self._targets.get(c.ref, (None, None, False))[2] or await el.evaluate(snap.IS_SECURE_JS):
                return errors.SECURE_FIELD
        if info["disabled"] or (k == CommandKind.TYPE and info["readonly"]):
            return errors.CONTROL_DISABLED
        await el.scroll_into_view_if_needed(timeout=3000)
        if k == CommandKind.CLICK:
            # the waits happen outside the driving scope and never move the mouse (a trial click would hover);
            # only the click itself, which is quick once the element is ready, is ours
            for state in ("visible", "stable", "enabled"):
                await el.wait_for_element_state(state, timeout=3000)
            with self.w.driving():
                await el.click(timeout=2000, no_wait_after=True)
        elif k == CommandKind.TYPE:
            with self.w.driving():
                await el.fill(c.text, timeout=3000)
        else:  # select
            if info["tag"] != "select":
                return errors.NOT_SUPPORTED
            with self.w.driving():
                try:
                    await el.select_option(label=c.text, timeout=1500)
                except Exception as e:
                    if not _is_timeout(e):
                        raise
                    try:
                        await el.select_option(value=c.text, timeout=1500)
                    except Exception as e2:
                        if not _is_timeout(e2):
                            raise
                        return errors.BAD_ARGUMENT
        return ""

    async def _element(self, ref):
        t = self._targets.get(ref) if ref is not None else None
        if t is None:
            return None
        frame, idx, _secure = t
        try:
            h = await frame.evaluate_handle("(i) => ((window.__oculizEls || [])[i]) || null", idx)
            el = h.as_element()
            if el is None or not await el.evaluate("(e) => e.isConnected"):
                return None
            return el
        except Exception:
            return None

    async def _signature(self) -> tuple:
        page = self.w.active
        try:
            return (id(page), await page.evaluate(snap.SIGNATURE_JS))
        except Exception:
            return (id(page), None)

    async def _after(self, before: tuple, res) -> ActResult:
        """Let the page react, then say what happened: a cancelled download or chooser, or whether the page changed."""
        await asyncio.sleep(SETTLE_S)
        page = self.w.active
        if page is not None:
            try:
                await page.wait_for_load_state("load", timeout=3000)
            except Exception:
                pass
        if self.w.take_events(["download"]):
            return res(False, False, errors.DOWNLOAD)
        if self.w.take_events(["upload"]):
            return res(False, False, errors.UPLOAD)
        after = await self._signature()
        return res(True, None if before[1] is None or after[1] is None else before != after)

    async def _open_url(self, url: str, res) -> ActResult:
        u = urlparse(url or "")
        if u.scheme not in ("http", "https") or not u.hostname:
            return res(False, reason=errors.BAD_ARGUMENT)
        before = await self._signature()
        try:
            await self.w.active.goto(url, wait_until="domcontentloaded", timeout=self.step_seconds * 1000)
        except Exception as e:
            if _is_timeout(e):
                return res(False, reason=errors.STEP_TIMEOUT)
            await asyncio.sleep(SETTLE_S)
            if self.w.take_events(["download"]):
                return res(False, False, errors.DOWNLOAD)
            return res(False, False, errors.NOTHING_CHANGED)
        return await self._after(before, res)

    async def _back(self, res) -> ActResult:
        before = await self._signature()
        r = await self.w.active.go_back(wait_until="domcontentloaded", timeout=self.step_seconds * 1000)
        if r is None:
            return res(False, False, errors.NOTHING_CHANGED)
        return await self._after(before, res)

    async def _wait_for(self, text: str, res) -> ActResult:
        want = (text or "").strip().lower()
        if not want:
            return res(False, reason=errors.BAD_ARGUMENT)
        deadline = time.monotonic() + self.step_seconds
        while True:
            if self.w.stop:
                return res(False, reason=errors.STOPPED)
            if self.w.closed or self.w.active is None:
                return res(False, reason=errors.DRIVER_CLOSED)
            try:
                present = await self.w.active.evaluate(
                    "(w) => (document.body ? document.body.innerText : '').toLowerCase().includes(w)", want)
            except Exception:
                present = False  # mid-navigation: look again
            if present:
                return res(True)
            if time.monotonic() >= deadline:
                return res(False, reason=errors.STEP_TIMEOUT)
            await asyncio.sleep(0.15)

    # -- close -----------------------------------------------------------------------------------------------
    async def close(self) -> None:
        await self.w.close()
        self._targets = {}
