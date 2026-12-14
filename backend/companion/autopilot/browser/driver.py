"""BrowserDriver (PR B, uix/own-browser; Chetan's option d, 12 Dec 2026): Autopilot in the user's OWN browser, in the
tab Files opened, through the screen, like "Do it for me". No browser extension, never remote debugging.

It is the desktop lane's driver bound to one browser window (pid + window id), speaking the web lane:

    observe()   the browser window's web area only (platform.browser_page: its rect, read from Accessibility; the
                controls inside it, as the desktop lane reads any window) and its URL as Observation.where, so the
                loop's domain rules, visited sites and the 3-domain cap apply as in Oculiz's own window. An URL that
                can't be read: `url_unreadable`, and the loop hands over ("I can't tell which site this is, so I've
                stopped here."), every time, with no approval possible.
    click, type, select, wait_for   the desktop ladder (escalate.run_step): Accessibility first, then the Rust
                shell's click, then the keyboard; each through act() and the trust gate, then checked
    key, scroll, back, open url     through act() and the gate (gated.Gate, as the web lane), then:
                key/scroll: the Rust shell's browser_input, only while this browser is in front, focus is inside its
                page and the focused field isn't a secure one; back: the browser's own Back button through
                Accessibility, else the shell's back keystroke; open url: the address field's value set through
                Accessibility, then Enter (no address field found: not_supported; never a synthetic cmd+L)
    away        the user's other windows and tabs are never touched: when the front window isn't this browser's, or
                its tab changed (title or host) without an action of ours, pause_requested() turns true and the loop
                shows the away card (carry on / stop). Moving the mouse or typing pauses, as in the desktop lane.
    AXManualAccessibility   Chromium browsers show their page's tree only with it: set on this browser only while the
                task runs, and put back to its previous value at close (a finally: a cancel or an exception too)
"""

from __future__ import annotations

import asyncio
import time
from typing import Optional
from urllib.parse import urlsplit

from ... import platform
from ...platform import front as front_mod
from .. import errors
from ..desktop.driver import DesktopDriver
from ..gated import Gate
from ..types import CHAR_KEYS, ActResult, Command, CommandKind, Control, Lane, Observation

# The browsers "yours" mode drives (macOS bundle ids; Windows process names). Firefox and anything else: Oculiz's own
# window, said so.
SUPPORTED_MAC = {"com.apple.Safari": "Safari", "com.google.Chrome": "Chrome", "com.microsoft.edgemac": "Edge",
                 "company.thebrowser.Browser": "Arc", "com.brave.Browser": "Brave"}
CHROMIUM = frozenset({"com.google.Chrome", "com.microsoft.edgemac", "company.thebrowser.Browser", "com.brave.Browser"})
SUPPORTED_WIN = {"chrome": "Chrome", "msedge": "Edge"}
UNREADABLE_LINE = "I can't tell which site this is, so I've stopped here."
# Decide's keys (types.KEYS) -> the shell's browser keys (shell_socket::BROWSER_KEYS)
KEY_MAP = {"Enter": "enter", "Tab": "tab", "Escape": "escape", "Space": "space", "Backspace": "backspace",
           "ArrowUp": "up", "ArrowDown": "down", "ArrowLeft": "left", "ArrowRight": "right", "PageUp": "pageup",
           "PageDown": "pagedown", "Home": "home", "End": "end", **{c: c for c in CHAR_KEYS}}
# Fix 5: a letter, digit or Space only when the focused element isn't one of these (it would type there instead)
TEXT_ROLES = frozenset({"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXSecureTextField"})
PRESS_CARD = "Press {key} in {app}?"


def supported(bundle: str) -> str:
    """The browser's name when "yours" mode can drive it, else ""."""
    b = (bundle or "").strip()
    return SUPPORTED_MAC.get(b) or SUPPORTED_WIN.get(b.lower().removesuffix(".exe"), "")


def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _inside(rect, area) -> bool:
    if not rect or not area:
        return False
    x, y, w, h = rect
    ax, ay, aw, ah = area
    cx, cy = x + w / 2, y + h / 2
    return ax <= cx <= ax + aw and ay <= cy <= ay + ah


class BrowserDriver(DesktopDriver):
    lane = Lane.WEB

    def __init__(self, turn, window: dict, *, bundle: str = "", **kw) -> None:
        super().__init__(turn, window, **kw)
        self.pid = int((window or {}).get("pid") or 0)
        self.bundle = bundle
        self.url_unreadable = False
        self.gate = Gate(turn, self.host)
        self._page: Optional[dict] = None
        self._last: Optional[tuple] = None   # (front window, title hash, host) at the last look
        self._acted = False                  # an action of ours since that look: a change is ours
        self._away = False
        # PR F: no AXManualAccessibility on a browser (Chrome answers -25205, unsupported, and reads fine without it)
        self.scope.window["web_root"] = True  # the page's controls are read from its web area, not the whole window

    # -- the user --------------------------------------------------------------------------------------------------
    def pause_requested(self) -> bool:
        return self._away or super().pause_requested()

    def carry_on(self) -> None:
        self._away, self._last = False, None
        super().carry_on()

    def confirm_next(self, command: Command) -> None:
        super().confirm_next(command)
        self.gate.confirm_next(command)

    # -- looking ---------------------------------------------------------------------------------------------------
    def _front_is_mine(self) -> bool:
        try:
            front = platform.get().windows().front or {}
        except Exception:
            return False
        if front.get("hwnd") and self.scope.window.get("hwnd"):
            return front.get("hwnd") == self.scope.window.get("hwnd")
        return int(front.get("pid") or 0) == self.pid > 0

    async def observe(self) -> Observation:
        obs = await super().observe()
        if self.closed:
            return obs
        page = await asyncio.to_thread(platform.get().browser_page, self.scope.window)
        self._page = page
        area = (page or {}).get("web_rect")
        url = str((page or {}).get("url") or "")
        self.url_unreadable = not area or not url.lower().startswith(("http://", "https://"))
        if self.url_unreadable:
            return Observation(lane=self.lane, controls=(), title=obs.title, where="", window_id=obs.window_id,
                               ts=obs.ts)
        keep = [c for c in obs.controls if _inside(self._raw.get(c.ref, {}).get("rect"), area)]
        now = (self._front_is_mine(), front_mod.title_hash(obs.title), host_of(url))
        if not now[0]:
            self._away = True  # the user went to another window
        elif self._last is not None and not self._acted and now != self._last:
            self._away = True  # the tab changed without an action of ours
        self._last, self._acted = now, False
        return Observation(lane=self.lane, controls=tuple(keep), data_text=obs.data_text, title=obs.title, where=url,
                           window_id=obs.window_id, ts=obs.ts)

    # -- acting ------------------------------------------------------------------------------------------------------
    async def act(self, command: Command) -> ActResult:
        self._acted = True
        k = command.kind
        if k in (CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT, CommandKind.WAIT_FOR):
            return await super().act(command)
        t0 = time.monotonic()

        def done(ok: bool, changed=None, reason: str = "") -> ActResult:
            return ActResult(ok=ok, changed=changed, reason=reason, ms=int((time.monotonic() - t0) * 1000))

        if self.closed:
            return done(False, reason=errors.DRIVER_CLOSED)
        if self.stop_requested():
            return done(False, reason=errors.STOPPED)
        if self.pause_requested():
            return done(False, reason=errors.PAUSED)
        where = str((self._page or {}).get("url") or "")
        if k == CommandKind.KEY:
            key = KEY_MAP.get(command.key or "")
            if key is None:
                return done(False, reason=errors.NOT_SUPPORTED)
            if command.key in CHAR_KEYS or command.key == "Space":
                why = await self._char_key_ok(command.key)
                if why:
                    return done(False, reason=why)
            return await self.gate.run(command, None, where, lambda: self._shell(done, "key", key=key))
        if k == CommandKind.SCROLL:
            dy = 1 if (command.direction or "down") == "down" else -1
            return await self.gate.run(command, None, where, lambda: self._shell(done, "scroll", dy=dy))
        if k == CommandKind.BACK:
            return await self.gate.run(command, None, where, lambda: self._back(done))
        if k == CommandKind.OPEN_URL:
            return await self.gate.run(command, None, where, lambda: self._open_url(command.url or "", done))
        return done(False, reason=errors.NOT_SUPPORTED)  # open app (F268), anything else

    async def _char_key_ok(self, key: str) -> str:
        """Fix 5: "" when a letter, digit or Space may go to the page: the focused element isn't a text field (it would
        type there), never a secure one. Focus unknown: a code-written card first ("Press f in Google Chrome?")."""
        page = await asyncio.to_thread(platform.get().browser_page, self.scope.window)
        role = str((page or {}).get("focus_role") or "")
        if (page or {}).get("secure_focus") or role == "AXSecureTextField":
            return errors.SECURE_FIELD
        if role in TEXT_ROLES:
            return errors.NOT_SUPPORTED  # the model is told it didn't run; it may click elsewhere first
        if role:
            return ""
        app = str(self.scope.window.get("app") or self.scope.app or "the browser")
        return "" if await self._ask(PRESS_CARD.format(key=key, app=app)) else errors.DECLINED

    async def _ask(self, summary: str) -> bool:
        from ... import act as act_mod

        cid, fut = act_mod.CONFIRMS.open(act_mod.ANSWERS)
        try:
            self.turn.emit({"type": "confirm", "id": cid, "timeout_s": act_mod.CONFIRM_TIMEOUT_S, "summary": summary})
            answer = await act_mod.CONFIRMS.wait(self.turn, cid, fut, act_mod.CONFIRM_TIMEOUT_S)
        finally:
            act_mod.CONFIRMS.close(cid)
        self.turn.emit({"type": "confirm_end", "id": cid, "answer": answer})
        return answer == "confirm"

    async def _ready(self) -> Optional[str]:
        """Why the shell mustn't send a key now (None: it may): this browser in front, focus inside its page, and the
        focused field not a secure one."""
        page = await asyncio.to_thread(platform.get().browser_page, self.scope.window)
        if not self._front_is_mine():
            return "not_front"
        if not page or not page.get("focus_in_page"):
            return "focus_outside_page"
        if page.get("secure_focus"):
            return errors.SECURE_FIELD
        return None

    async def _shell(self, done, what: str, **args) -> ActResult:
        why = await self._ready()
        if why == errors.SECURE_FIELD:
            return done(False, reason=errors.SECURE_FIELD)
        if why is not None:
            return done(False, reason=errors.NOT_SUPPORTED)
        try:
            ok = await asyncio.to_thread(platform.get().input, "browser", what=what, pid=self.pid, **args)
        except Exception:
            return done(False, reason=errors.NOT_SUPPORTED)
        return done(bool(ok), changed=None, reason="" if ok else errors.NOT_SUPPORTED)

    async def _back(self, done) -> ActResult:
        back = (self._page or {}).get("back")
        if back:
            try:
                if await asyncio.to_thread(platform.get().perform, dict(back), "press"):
                    return done(True, changed=None)
            except Exception:
                pass
        return await self._shell(done, "back")

    async def _open_url(self, url: str, done) -> ActResult:
        """Same window, current tab: the address field's value by Accessibility, then Enter. No field: not_supported."""
        if not url.lower().startswith(("http://", "https://")):
            return done(False, reason=errors.BAD_ARGUMENT)
        page = await asyncio.to_thread(platform.get().browser_page, self.scope.window)
        addr = (page or {}).get("address")
        if not addr:
            return done(False, reason=errors.NOT_SUPPORTED)
        if not self._front_is_mine():
            return done(False, reason=errors.NOT_SUPPORTED)
        try:
            ok = await asyncio.to_thread(platform.get().perform, dict(addr), "set_value", url)
        except Exception:
            ok = False
        if not ok:
            return done(False, reason=errors.NOT_SUPPORTED)
        try:
            ok = await asyncio.to_thread(platform.get().input, "browser", what="key", key="enter", pid=self.pid)
        except Exception:
            ok = False
        return done(bool(ok), changed=None, reason="" if ok else errors.NOT_SUPPORTED)

    # -- letting go --------------------------------------------------------------------------------------------------
    async def close(self) -> None:
        await super().close()
