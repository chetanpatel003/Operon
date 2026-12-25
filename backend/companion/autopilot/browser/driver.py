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
import dataclasses
import time
from typing import Optional
from urllib.parse import urlsplit

from .... import apps
from ....same_name import fold, program
from ... import escalate, platform
from ...platform import front as front_mod
from ...platform.base import Unsure
from .. import errors
from ..desktop.driver import DesktopDriver
from ..gated import Gate
from .. import keys as keys_mod
from ..types import ActResult, Command, CommandKind, Control, Lane, Observation

# The browsers "yours" mode drives (macOS bundle ids; Windows process names). Firefox and anything else: Oculiz's own
# window, said so.
SUPPORTED_MAC = {"com.apple.Safari": "Safari", "com.google.Chrome": "Chrome", "com.microsoft.edgemac": "Edge",
                 "company.thebrowser.Browser": "Arc", "com.brave.Browser": "Brave"}
CHROMIUM = frozenset({"com.google.Chrome", "com.microsoft.edgemac", "company.thebrowser.Browser", "com.brave.Browser"})
SUPPORTED_WIN = {"chrome": "Chrome", "msedge": "Edge"}
UNREADABLE_LINE = "I can't tell which site this is, so I've stopped here."
# Decide's keys (types.KEYS) -> the shell's browser keys (shell_socket::BROWSER_KEYS)
KEY_MAP = keys_mod.SHELL_NAME  # fix 5 / PR G: single keys and combinations (autopilot/keys.py)
TEXT_ROLES = keys_mod.TEXT_ROLES
PRESS_CARD = keys_mod.PRESS_CARD


def supported(bundle: str) -> str:
    """The browser's name when "yours" mode can drive it, else ""."""
    b = (bundle or "").strip()
    return SUPPORTED_MAC.get(b) or SUPPORTED_WIN.get(program(b), "")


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


LOOK_READS = 3       # one look: at most this many reads until it is of one page, with the task's window in front
TITLE_WAIT_S = 0.15  # for the window list to catch up with a tab that just changed
SETTLE_ENOUGH = 12   # a first look with this many controls is a loaded page
SETTLE_POLL_S = 0.4
SETTLE_MAX_S = 3.0
# Live, 22 Dec: a click on Amazon's Go and on a YouTube video each stopped the task as "you took over": the page went
# on loading after the look that followed the click, its title changed again, and that counted as the user switching
# tabs. A change this soon after our own action is the page loading; the user's own tab switch still pauses after it.
ACT_GRACE_S = 8.0
FOCUS_OUTSIDE = "focus_outside_page"  # the address bar or a toolbar has the keyboard, not the page
ENTER_CHECK_S = 1.5  # how long an Enter has to change the page (its address or title) before it counts as unseen
_UNREAD = object()   # no read of the page's focus yet in this key press (bug 12)
# Bug 12: how old this key press's read of the page's focus may be when it is used again. The rules and the send are
# milliseconds apart; a card in between (the user's answer takes longer) means a fresh read.
KEY_READ_REUSE_S = 0.5


class BrowserDriver(DesktopDriver):
    lane = Lane.WEB

    def __init__(self, turn, window: dict, *, bundle: str = "", **kw) -> None:
        super().__init__(turn, window, **kw)
        self.pid = int((window or {}).get("pid") or 0)
        self.bundle = bundle
        self.url_unreadable = False
        self._odd_title: tuple = ()  # a window title and page title that still differed when read again
        self.gate = Gate(turn, self.host)
        self._page: Optional[dict] = None
        self._last: Optional[tuple] = None   # (front window, title hash, host) at the last look
        self._acted = False                  # an action of ours since that look: a change is ours
        self._acted_at = -1e9                # when our last action was (ACT_GRACE_S)
        self._away = False
        self.away_why: Optional[dict] = None  # what set _away, for the trace: {why, front, ours} (codes and window ids)
        self._confirm_unseen = False  # an Enter by Accessibility showed no change: later ones go as the key
        self._carried_at = -1e9              # what the user did before "Carry on" is settled
        self.blank: Optional[dict] = None    # why the last look listed nothing, for the trace: {why, full_screen}
        self.may_raise = True                # False in a mode that touches nothing (the engine's dry run)
        self._key_page = _UNREAD             # bug 12: this key press's one read of where the keyboard is
        self._key_page_at = 0.0
        # PR F: no AXManualAccessibility on a browser (Chrome answers -25205, unsupported, and reads fine without it)
        self.scope.window["web_root"] = True  # the page's controls are read from its web area, not the whole window

    # -- the user --------------------------------------------------------------------------------------------------
    def pause_requested(self) -> bool:
        return self._away or super().pause_requested()

    def carry_on(self) -> None:
        self._away, self._last, self.away_why = False, None, None
        self._carried_at = time.monotonic()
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

    def _task_in_front(self) -> bool:
        return self._front_is_mine()

    def _changed_meanwhile(self, window: str, page: Optional[dict]) -> bool:
        """Bug 156: the look's title comes with the window list, its address from the page, read after. Another page's
        title means the tab changed between the two (or the window list is behind), so one look would mix two pages: it
        is read again. A browser whose windows never carry the page's title is read again only once for each page."""
        own = fold((page or {}).get("title"))
        pair = (fold(window), own)
        if not own or not pair[0] or own[:60] in pair[0] or pair == self._odd_title:
            return False
        self._odd_title = pair
        return True

    def _user_did(self) -> bool:
        """Did the user click or type since our last action? Before our first one a key says nothing: they are only
        using their computer while Oculiz reads and plans (the engine's own rule, loop.stopped). True when the shell
        isn't telling us, so a change of window is never put down to the browser by guessing."""
        if not self.signals.watching:
            return True
        since, at = max(self._acted_at, self._carried_at), self.signals.user_at
        return at.get("click", -1e9) > since or (self._acted_at > 0 and at.get("key", -1e9) > since)

    def _came_by_itself(self) -> str:
        """What is in front of the task's window without the user's doing: "browser" (another window of this browser),
        "app" (another app's: a call, a reminder; bug 35), "" when it may be the user's doing or can't be told.
        Another app's needs more: cmd+tab and typing look the same here, so any key counts, before our first action
        too; and a task's window that isn't on the screen (another Space, minimised) was left, not covered. Oculiz's
        own window is neither."""
        try:
            W = platform.get().windows()
            front, pid = W.front or {}, int((W.front or {}).get("pid") or 0)
            if not self.may_raise or not pid or self._user_did():
                return ""
            if pid == self.pid:
                return "browser"
            if self.signals.pause_requested() or self.signals.user_at.get("key", -1e9) > max(self._acted_at,
                                                                                             self._carried_at):
                return ""
            if {apps.canonical(str(front.get(k) or "")) for k in ("process", "app")} & set(apps.OWN):
                return ""
            ours = self.scope.window.get("hwnd")
            return "app" if ours and any(w.get("hwnd") == ours for w in W.stack) else ""
        except Exception:
            return ""

    def _to_front(self) -> bool:
        """Is the task's window in front? Several windows of one browser are normal (live, 23 Dec: Amazon opened in one
        Chrome window with another in front, and the task stopped as "another tab or window"), and so is another app's
        window that comes up by itself: when the user did nothing, the task's window comes forward and it is checked
        again."""
        if self._front_is_mine():
            return True
        return bool(self._came_by_itself()) and escalate.bring_forward(platform.get(), self.scope, self._front_is_mine)

    def _blank(self, why: str) -> None:
        self.blank = {"why": why, "full_screen": self._full_screen()}
        if why == "not_front":
            self.covered = self._cover()

    def _went_away(self, why: str) -> None:
        self._away = True
        try:
            front = int((platform.get().windows().front or {}).get("hwnd") or 0)
        except Exception:
            front = 0
        self.away_why = {"why": why, "front": front, "ours": int(self.scope.window.get("hwnd") or 0)}

    async def observe(self, patient: bool = False) -> Observation:
        obs = await self._observe_once(patient)
        if not getattr(self, "_settled", False) and not self.closed:
            # the first look of a task: a page still loading shows a few controls (Chetan's 15 Dec run: 3 on a
            # YouTube results page, so Decide clicked the search box). Look again until the count stops growing.
            self._settled = True
            waited, last = 0.0, len(obs.controls)
            host0 = (self._last or (None, None, ""))[2]
            while last < SETTLE_ENOUGH and waited < SETTLE_MAX_S and not self.url_unreadable and not self._away \
                    and (self.blank or {}).get("why") != "not_front":
                await asyncio.sleep(SETTLE_POLL_S)
                waited += SETTLE_POLL_S
                self._acted = True  # the page's own load changes its title: not the user switching tabs
                again = await self._observe_once()
                host = (self._last or (None, None, ""))[2]
                if host != host0:
                    if self._user_did():
                        self._went_away("host_change")  # another site there: the user went to another tab (pause)
                        obs = again
                        break
                    host0, obs, last = host, again, 0  # the page we opened went on to another site (a redirect)
                    continue
                if len(again.controls) <= last:
                    obs = again
                    break
                obs, last = again, len(again.controls)
        return obs

    async def _observe_once(self, patient: bool = False) -> Observation:
        for again in range(LOOK_READS):
            there = await asyncio.to_thread(self._to_front)  # before reading: a browser's focus is in its front window
            obs = await super().observe(patient=patient)
            if self.closed:
                return obs
            page = await asyncio.to_thread(platform.get().browser_page, self.scope.window)
            if again + 1 == LOOK_READS:
                break
            if self._changed_meanwhile(obs.title, page):
                await asyncio.sleep(TITLE_WAIT_S)
                continue
            if again or self._front_is_mine() or not there or not await asyncio.to_thread(self._to_front):
                break  # else another window came forward while it read: the task's is back, so read it once more
        if own := str((page or {}).get("title") or ""):
            obs = dataclasses.replace(obs, title=own, data_text=own + obs.data_text[len(obs.title):]
                                      if obs.title and obs.data_text.startswith(obs.title) else obs.data_text)
        self._page = page
        area = (page or {}).get("web_rect")
        url = str((page or {}).get("url") or "")
        self.url_unreadable = not area or not url.lower().startswith(("http://", "https://"))
        self.blank = self.covered = None
        if self.url_unreadable:
            self._blank("not_front" if not self._front_is_mine() else "no_page" if not page else
                        "no_web_rect" if not area else "url_unreadable")
            return Observation(lane=self.lane, controls=(), title=obs.title, where="", window_id=obs.window_id,
                               ts=obs.ts)
        keep = [c for c in obs.controls if _inside(self._raw.get(c.ref, {}).get("rect"), area)]
        if not keep:
            self._blank("no_controls_in_page" if self._front_is_mine() else "not_front")
        now = (self._front_is_mine(), front_mod.title_hash(obs.title), host_of(url))
        if not now[0]:
            if not self.hand_to_user and self._came_by_itself() == "app":
                # Bug 35: the user did nothing and it stays there: named (`covered`), like a page that can't be read
                # behind it, and what is under it isn't listed. A loop that waits for the user (hand_to_user) pauses.
                self._blank("not_front")
                if self.covered:
                    return Observation(lane=self.lane, controls=(), title=obs.title, where=url,
                                       window_id=obs.window_id, ts=obs.ts)
            self._went_away("front_window")  # the user went to another window
        elif self._last is not None and not self._acted and now != self._last \
                and time.monotonic() - self._acted_at > ACT_GRACE_S:
            # the tab changed without an action of ours
            self._went_away("host_change" if now[2] != self._last[2] else "title_change")
        self._last, self._acted = now, False
        return Observation(lane=self.lane, controls=tuple(keep), data_text=obs.data_text, title=obs.title, where=url,
                           window_id=obs.window_id, ts=obs.ts)

    # -- acting ------------------------------------------------------------------------------------------------------
    async def _act(self, command: Command) -> ActResult:
        self._acted, self._acted_at = True, time.monotonic()
        k = command.kind
        if k in (CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT, CommandKind.WAIT_FOR):
            return await super()._act(command)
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
            key = keys_mod.shell_name(command.key or "")
            if key is None:
                return done(False, reason=errors.NOT_SUPPORTED)
            app = str(self.scope.window.get("app") or self.scope.app or "the browser")
            # Bug 12: one read of where the keyboard is serves the key's rules and the check before it is sent (a
            # raise in between reads it once more); each part is timed for the trace
            self._key_page, self.key_timing = _UNREAD, None
            confirmed, self._confirmed = self._confirmed is command, None  # the user's yes to exactly this key
            timing = self._timing = keys_mod.Timing()
            try:
                # the task's window in front before anything is read: a page behind another window isn't read, and
                # one that can't come forward ends the key here (at most one raise per key press)
                why = await self._ready()
                if why == "not_front" and await self._raise_once() is False:
                    return done(False, reason=errors.OFF_WINDOW)
                if why == FOCUS_OUTSIDE and command.key in keys_mod.SEND_KEYS:
                    await self._raise_once()  # bug 62: the box the keyboard comes back to is the one Enter is judged in
                t = time.monotonic()
                why = await keys_mod.check(command.key or "", app, self._focus_kind,
                                           timing.timed("card")(lambda t: self._ask_key(command, t)),
                                           focus_name=self._focus_name, confirmed=confirmed,
                                           page=lambda: self._key_url() or where)
                timing.add("check", t)
                if why:
                    return done(False, reason=why)
                send = (lambda: self._enter(done, key)) if key in ("enter", "escape") else \
                    (lambda: self._shell(done, "key", key=key))
                yes = confirmed or self._confirmed is command  # said above, or just now on the key's own card
                self._confirmed = None
                r = await self.gate.run(command, None, where, send, focus=None if yes else await self._key_at(command))
                if r.ok:
                    keys_mod.keep_undo(self.turn, command.key or "", self.pid)
                return r
            finally:
                self.key_timing, self._timing, self._key_page = timing.summary(), None, _UNREAD
        if k == CommandKind.SCROLL:
            if command.direction in ("left", "right") or command.x is not None:
                return await super()._act(command)  # Freefall parity: sideways or at a point: the pointer (Drive)
            pages = max(1, min(10, round(command.amount / 3))) if command.amount else 1
            dy = pages if (command.direction or "down") == "down" else -pages
            return await self.gate.run(command, None, where, lambda: self._shell(done, "scroll", dy=dy))
        if k in (CommandKind.DRAG, CommandKind.HOVER):
            return await super()._act(command)  # Freefall parity: Drive's pointer, the same checks as the desktop lane
        if k == CommandKind.BACK:
            return await self.gate.run(command, None, where, lambda: self._back(done))
        if k == CommandKind.OPEN_URL:
            return await self.gate.run(command, None, where, lambda: self._open_url(command.url or "", done))
        return done(False, reason=errors.NOT_SUPPORTED)  # open app (F268), anything else

    async def _page_focus(self) -> Optional[dict]:
        """Where the keyboard is in the task's page, read once per key press (bug 12): the quick read of the focused
        element and the page above it (Platform.browser_focus), and the whole page (browser_page) only when that can't
        say (focus outside the page, or no quick read on this platform). Outside a key press: a fresh read each time."""
        if self._key_page is not _UNREAD and time.monotonic() - self._key_page_at <= KEY_READ_REUSE_S:
            return self._key_page
        P, timing, t = platform.get(), self._timing, time.monotonic()
        quick = getattr(P, "browser_focus", None)
        page = await asyncio.to_thread(quick, self.scope.window) if callable(quick) else None
        if timing is not None:
            timing.count("focus_reads")
        looked = (self._page or {}).get("web_rect")
        if page is not None and looked and list(page.get("web_rect") or []) != list(looked):
            page = None  # the keyboard is in another web area than the page the task looks at (a side panel): read all
        if page is None:
            page = await asyncio.to_thread(P.browser_page, self.scope.window)
            if timing is not None:
                timing.count("page_reads")
        if timing is not None:
            timing.add("focus", t)
            self._key_page, self._key_page_at = page, time.monotonic()
        return page

    async def _focus_kind(self) -> str:
        """What holds focus in the page (keys.TEXT, SECURE, OTHER or UNKNOWN), from this key press's read."""
        page = await self._page_focus()
        role = str((page or {}).get("focus_role") or "")
        if (page or {}).get("secure_focus") or role == "AXSecureTextField":
            return keys_mod.SECURE
        if role in TEXT_ROLES:
            return keys_mod.TEXT
        return keys_mod.OTHER if role else keys_mod.UNKNOWN

    async def typing_in(self) -> Optional[dict]:
        """As the desktop driver's, from the task's own page: None when the keyboard isn't in it."""
        try:
            page = await self._page_focus()
        except Exception:
            return None
        if not page or not page.get("focus_in_page") or not page.get("focus_role"):
            return None
        return {"name": str(page.get("focus_name") or ""), "box": str(page["focus_role"]) in TEXT_ROLES,
                "secure": bool(page.get("secure_focus")), "page": str(page.get("url") or "")}

    async def _key_at(self, command: Command) -> dict:
        """As the desktop driver's, from the page this key press read."""
        import dataclasses

        from ... import commits
        from ..gated import key_focus

        page = (await self._page_focus() or {}) if command.key in commits.FOCUS_KEYS else {}
        role, look = str(page.get("focus_role") or ""), self._looked
        url = str(page.get("url") or (self._page or {}).get("url") or "")
        if look is not None and url:
            look = dataclasses.replace(look, where=url)
        return key_focus(str(page.get("focus_name") or ""), "edit" if role in TEXT_ROLES else role.removeprefix("AX"),
                         known=bool(role), screen=look)

    async def _focus_name(self) -> str:
        """The name of the box the keyboard is in (keys.field_name), from this key press's read."""
        page = await self._page_focus() or {}
        role = str(page.get("focus_role") or "")
        return keys_mod.field_name({"kind": "edit" if role in TEXT_ROLES else "control" if role else "",
                                    "name": page.get("focus_name")})

    def _key_url(self) -> str:
        """The address of the page this key press's read found ("" before that read, or when it can't be told)."""
        return "" if self._key_page is _UNREAD else str((self._key_page or {}).get("url") or "")

    async def _ready(self) -> Optional[str]:
        """Why the shell mustn't send a key now (None: it may): this browser in front, focus inside its page, and the
        focused field not a secure one. The window list first (cheap): a page behind another window isn't read."""
        t = time.monotonic()
        front = self._front_is_mine()
        if self._timing is not None:
            self._timing.add("front", t)
        if not front:
            return "not_front"
        page = await self._page_focus()
        if not page or not page.get("focus_in_page"):
            return FOCUS_OUTSIDE
        if page.get("secure_focus"):
            return errors.SECURE_FIELD
        return None

    async def _ready_in_front(self) -> str:
        """_ready(), with the task's window brought forward first when it isn't in front or its page lost the focus.
        "" when a key may go, else the errors code that says why not. A window already in front with the keyboard in
        its page is never raised; after a raise, where the keyboard is is read once more."""
        why = await self._ready()
        if why in ("not_front", FOCUS_OUTSIDE) and await self._raise_once():
            why = await self._ready()
        return errors.OFF_WINDOW if why == "not_front" else why or ""

    async def _raise_once(self) -> Optional[bool]:
        """The task's window brought forward (escalate.bring_forward): True when it is then in front. In a key press,
        once only (None when it was already tried), and where the keyboard is is read again after it."""
        timing = self._timing
        if timing is not None and timing.n.get("raises"):
            return None
        t = time.monotonic()
        raised = await asyncio.to_thread(escalate.bring_forward, platform.get(), self.scope, self._front_is_mine)
        if timing is not None:
            timing.add("raise", t)
            timing.count("raises")
            self._key_page = _UNREAD
        return bool(raised)

    async def _shell(self, done, what: str, **args) -> ActResult:
        why = await self._ready_in_front()
        if why:
            return done(False, reason=why)
        try:
            ok = await self._send_key(what=what, pid=self.pid, timing=self._timing, **args)
        except Exception:
            return done(False, reason=errors.NOT_SUPPORTED)
        return done(bool(ok), changed=None, reason="" if ok else errors.NOT_SUPPORTED)

    def _page_mark(self, page: Optional[dict] = None) -> tuple:
        """(the page's address, the front window's title): a fresh read, or from `page` when the caller has one."""
        if page is None:
            try:
                page = platform.get().browser_page(self.scope.window) or {}
            except Exception:
                page = {}
        title = str((platform.get().windows().front or {}).get("title") or "") if self._front_is_mine() else ""
        return str(page.get("url") or ""), title

    async def _changed_since(self, before: tuple, wait_s: float = ENTER_CHECK_S) -> bool:
        waited = 0.0
        while waited < wait_s:
            await asyncio.sleep(0.25)
            waited += 0.25
            if await asyncio.to_thread(self._page_mark) != before:
                return True
        return False

    async def _enter(self, done, key: str) -> ActResult:
        """Enter (or Escape): first by Accessibility on the focused field itself (AXConfirm, AXCancel), which no other
        window or panel can take; if it isn't there, the key, to the browser's own process. Then: did the page change
        (its address or title)? Live, 22 Dec: four Enters "ok" and Amazon never searched.
        Bug 63: one press for one command, whatever the page shows after. A payment still going through, or a message
        that went (a chat's address never changes), looks just like an Enter that did nothing, so a press that ran or
        may have run is never followed by another here. The planner looks again; if it presses again, that is a new
        command with its own checks and card, and it goes as the key, since the first way showed nothing."""
        why = await self._ready_in_front()
        if why:
            return done(False, reason=why)
        # the page as it is before the key: this key press's read (its address), not a second read of the page
        seen = self._key_page if self._key_page is not _UNREAD and self._key_page else None
        before = await asyncio.to_thread(self._page_mark, seen)
        got = "unsupported" if self._confirm_unseen else \
            await asyncio.to_thread(platform.get().confirm_focused, self.pid, key == "escape")
        pressed = got in ("ran", "unsure")
        if not pressed:
            r = await self._shell(done, "key", key=key)
            if not r.ok:
                return r
        changed = await self._changed_since(before)
        if pressed and not changed:
            self._confirm_unseen = True
        return done(True, changed=True if changed else None)

    async def _back(self, done) -> ActResult:
        back = (self._page or {}).get("back")
        if back:
            try:
                if await asyncio.to_thread(platform.get().perform, dict(back), "press"):
                    return done(True, changed=None)
            except Unsure:
                return done(True, changed=None)  # it may have gone back: never twice (bug 111)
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
