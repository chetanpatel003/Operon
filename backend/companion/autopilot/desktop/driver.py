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

    Freefall parity (Drive mode, through the shell's pointer op, act() and the gate): click @N or click_at with another
    button, more presses or held keys; drag; hover; scroll at a point, or at the window's middle when the driver is
    told it may move the pointer (`drive`, set by the engine in Drive mode).

Not here (each says not_supported): a non-combobox select (the platform layer has no select or expand: F216), a
scroll without Drive (the wheel goes where the pointer is), back and open_url (the web lane's).
"""

from __future__ import annotations

import asyncio
import collections
import re
import time
from typing import Optional

from .... import apps
from ... import escalate, platform, readback
from ...platform import fingerprint as fp_mod
from ...platform import unseen
from ...platform.base import Held, Unsure, is_full_screen
from ...platform.shared import iou
from ...readback import has_words as _has_words, overlaps as _overlaps
from .. import errors, tiers as tiers_mod
from ..types import (PROFILE_NAME, ActResult, Command, CommandKind, Control, DRIVER_KINDS, Lane, Observation,
                     TaskLimits)
from . import controls as ctl
from . import handoff, spot
from .bar import DrivingBar
from .look import Scope, WindowHost, gather
from .signals import Signals

_ON_CONTROL = frozenset({CommandKind.CLICK, CommandKind.TYPE, CommandKind.SELECT})
# What can't take text when it has the keyboard: letters there press things or jump about
_NOT_FOR_TEXT = frozenset({"button", "checkbox", "radio", "link", "tab", "listitem", "treeitem", "menuitem", "slider",
                           "splitbutton", "header", "dataitem"})
_SUM = re.compile(r"[\d.,+\-*/()= ]{1,200}")  # a calculator takes a sum whichever of its buttons has the focus
NO_CURSOR = "no_cursor_in_a_text_place"
WAIT_POLL_S = 0.5
SEEN_MAX = 3000  # Drive: how many controls' last places are remembered (cleared past this)
ROW_FRESH_S = 1.0  # a row found longer ago than this (a card was up) is found again before the press
ROW_WORDS_MAX = 4  # a row with more words of its own than this is looked at again, not read place by place
LOOKS_KEPT = 6  # looks whose controls are kept, to know which window a command was chosen in (press_is_over)
FOCUS_WAIT_S = 0.6  # Drive: how long the cursor may take to reach the clicked box before one more try
FOCUS_ELSEWHERE = "focus_in_another_box"
SCREEN_CHANGED = "screen_changed_there"  # the picture the planner aimed at isn't what is there now
SELECTED_ACTS = "selected_words_on_a_control"  # a drag would move them, and the click that lets go of them would press it
# What a click does something to, by its kind. Rows and cells aren't here: the words selected in one are its text.
_ACTS = {"button", "splitbutton", "link", "checkbox", "radio", "menuitem", "tab", "slider", "header", "combobox"}
TEXT_NOT_THERE = "text_not_in_the_box"  # typed, then set, and the box still doesn't hold the words
POINTER_AWAY_S = 0.4  # how long a bar or a menu takes to leave once the pointer has
# Bug 21: where else on a control the same click may go when something covers its middle, and the kinds of control that
# do the same wherever they are pressed (never text, where another point is another word, nor a slider or a header).
OTHER_POINTS = ((0.5, 0.15), (0.5, 0.85), (0.15, 0.5), (0.85, 0.5))
_SAME_ALL_OVER = {"button", "checkbox", "radio", "link", "menuitem", "listitem", "treeitem", "dataitem", "tab"}
# Bug 104: kinds of control that hold no other control, so one of them around the target isn't what holds it: it is over
# it. (A row, a cell, a tab, a link around a card, a combo box and a page being written can hold others.)
_HOLDS_NOTHING = {"button", "splitbutton", "checkbox", "radio", "menuitem", "slider", "edit"}
PAGE_TALL = 200  # a text box this tall is a page (ax.PAGE_MIN_H, uia.PAGE_MIN_H), with links and buttons in it
PEEK_S = 0.5  # the second reading before a press: it has the ring's time
POINTER_SETTLE_S = 0.15  # a real click: the pointer is there this long before what is under it is checked again
HOLDS_WAIT_S = 0.6  # how long typed words may take to show in the box's value
TYPE_FOCUS_S = 0.12  # Drive: after clicking into a box, before typing (the app moves its cursor there)
WAIT_SETTLED_S = 3.0  # a wait_for ends once the window hasn't changed for this long (the words aren't coming)
WAIT_FOR_S = 15.0  # how long one wait_for watches for its words. Live, 19 Dec: words that never came (a title worded
# differently on the page) held the task for the whole 60 s step limit. A miss goes back to the planner, which looks
# again and decides: another wait if something is still loading, or another way
SCROLL_NOTCHES = 3  # Freefall parity: a scroll with no count moves this many wheel notches
STILL_S = 0.2  # between two pictures of a spot, to see whether it stands still
FILLS_IN = frozenset({"text", "image", "listitem", "dataitem", "treeitem", "header"})  # what a sheet may show late
OPENS_WITHIN_S = 5.0  # a sheet that comes up this soon after a step of ours is what that step opened
DRAGS_KEPT = 50  # earlier drags remembered (_moved_here): more than one reply holds
NAME_MIN = 0.8  # find(): how close a name must be (fingerprint.name_score) for the same control

# What sensitive.py found (escalate's "sensitive" result) -> the executor's reason codes. All go to the user.
SENSITIVE = {"sign_in": errors.SIGN_IN, "code": errors.TWO_FACTOR, "payment": errors.PAYMENT,
             "captcha": errors.CAPTCHA, "dialog": errors.UNEXPECTED_DIALOG}


def _host():
    from ... import session

    return session.HOST


_UNREAD = object()  # bug 12: no read of the focused element yet in this key press
PATIENT_LOOK_S = 2.5  # a second look at press time, when the quick one missed the control


class DesktopDriver:
    lane = Lane.DESKTOP
    gates_keys = True  # a key is judged by this driver's own gate, with the focus read as it is pressed (bug 71)

    page_unread = ""  # bug 61: a browser's window worked in as an app: why its page couldn't be read (turn.page_unread)

    _ours: frozenset = frozenset()  # the sheets and dialogs a step of ours brought up (sensitive.dialog_key)

    def __init__(self, turn, window: dict, host=None, profile: str = PROFILE_NAME,
                 limits: TaskLimits = TaskLimits(), watch: bool = True, poll: bool = True,
                 clock=time.monotonic, sleep=asyncio.sleep) -> None:
        self.turn = turn
        self.key_timing: Optional[dict] = None  # bug 12: the last key press's parts in ms, for the engine's trace
        self._timing = None                     # the key press in progress (keys.Timing)
        self._key_focus = _UNREAD               # its one read of the focused element
        self.profile = profile
        self.limits = limits
        self.user_asked = False  # the loop sets it for a command the user approved (Check, the plan card)
        # A step that changed nothing is ringed for the user to do (Guide's hand-over) when the loop waits for them
        # (UIX-A). The screen engine plans its own next way instead (keys, another control, a stronger model): there a
        # ring only asked the user to act while Oculiz kept working, and their key press then stopped the task as a
        # takeover (live, 22 Dec, WhatsApp's search box). The engine sets this to False.
        self.hand_to_user = True
        self.covered: Optional[dict] = None  # the other app's window behind the last off_window or empty look, if any
        self._confirmed: Optional[Command] = None  # F238: the one command the user said yes to on Check's card
        self._clock, self._sleep = clock, sleep
        base = host if host is not None else _host()
        self.scope = Scope.start(window)
        self.host = WindowHost(base, self.scope)
        self.signals = Signals(lambda: platform.get().cursor(), cancel=getattr(turn, "cancel", None))
        self.signals.start(watch=getattr(base, "watch", None) if watch else None, poll=poll)
        self._card: Optional[dict] = None  # how the last card ended, until something is done after it (_card_ended)
        self.scope.user_left = self._user_left
        from ... import act as act_mod

        act_mod.CONFIRMS.on_end(self._card_ended)
        self._refs = ctl.Refs()
        self._raw: dict[int, dict] = {}
        self._looked: Optional[Observation] = None  # the last look: what kind of screen a key is pressed on
        self._dialogs: collections.Counter = collections.Counter()  # what every one had on the last look
        self._stepped: Optional[tuple] = None   # our last step: when it began and when it was done
        self.whose = ""  # what sensitive.py found at the point a step was refused at (sign_in, code, ..., dialog)
        self._pressed: Optional[dict] = None  # the last click that went through: its window, its place, how (bug 40)
        self._again: Optional[dict] = None    # the same, while the command being run is that press once more
        self.weighty = False  # the next command sends, submits, pays, deletes or had a card (the engine's loop sets it)
        self.chosen_on: Optional[Observation] = None  # the look the next command was chosen on (GateActor sets it)
        self._from: Optional[Observation] = None      # the same, for the command being run (_now_is)
        self._raws: dict = {}                 # the last looks' controls, by the look's time (Observation.ts)
        self.closed = False
        self.drive = False  # Freefall parity: the engine's Drive mode; only then may a plain scroll move the pointer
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
        self._card = None
        self.signals.carry_on()

    def _card_ended(self, answered: bool) -> None:
        """A card of Oculiz's was answered, or closed with no answer: the window in front then (the one behind the card,
        when the user typed in the card itself), or for no answer the one at the last look."""
        if self.closed:
            return
        seen, front = self.scope.front_seen, 0
        try:
            wins = platform.get().windows() if answered else None
            for w in [wins.front, *wins.stack] if wins else []:
                if w and w.get("hwnd") and not self._is_oculiz(w):
                    front = int(w["hwnd"])
                    break
        except Exception:
            front = 0
        self._card = {"answered": answered, "at": time.monotonic(), "front": front if answered else seen}

    def _user_left(self) -> bool:
        """Bug 114: after a card, is the window in front one the user went to? Clicks and keys around a card aren't
        taken for taking over (signals.py), so the task's window was raised over it. The order says it. The answer came
        last: it means go on. Another window came to the front after the answer, with a click or key of the user's (or
        nobody can say): theirs. A card nobody answered: any window that wasn't in front at the look before it. Never
        Oculiz's own window, the task's, or a new one its app opened."""
        card = self._card
        if card is None:
            return False
        front = platform.get().windows().front or {}
        hwnd = int(front.get("hwnd") or 0)
        if not hwnd or hwnd == card["front"] or hwnd == self.scope.window.get("hwnd") or not (
                card["front"] or card["answered"]):
            return False
        if self._is_oculiz(front):
            return False
        pid = int(self.scope.window.get("pid") or 0)
        if pid and int(front.get("pid") or 0) == pid and hwnd not in self.scope.already_open:
            return False
        if not card["answered"] or self.signals.card_event_at > card["at"]:
            return True
        return not self.signals.watching and bool(card["front"])  # another one than at the answer, and nobody can say

    def _still_away(self) -> bool:
        try:
            return self._user_left()
        except Exception:
            return True

    @staticmethod
    def _is_oculiz(window: dict) -> bool:
        return bool({apps.canonical(str(window.get(k) or "")) for k in ("process", "app")} & set(apps.OWN))

    def confirm_next(self, command: Command) -> None:
        """F238 (UIX-T): the user's yes on Check's card for exactly this command: act()'s confirmed for its first way."""
        self._confirmed = command

    # -- Driver --------------------------------------------------------------------------------------------------
    async def observe(self, patient: bool = False) -> Observation:
        if self.closed:
            return Observation(lane=self.lane, controls=(), window_id=None, ts=time.time())
        if patient:
            raw, _look, win = await asyncio.to_thread(gather, self.scope, timeout=PATIENT_LOOK_S)
        else:
            raw, _look, win = await asyncio.to_thread(gather, self.scope)
        seen: set = set()
        out, by_ref = [], {}
        for c in raw:
            ref = self._refs.ref(c, seen)
            by_ref[ref] = c
            out.append(ctl.to_control(c, ref))
        self._raw = by_ref
        self._note_dialogs(raw)
        seen = getattr(self, "_seen", None)
        if seen is None or len(seen) > SEEN_MAX:
            seen = self._seen = {}
        seen.update(by_ref)  # where each control was last seen: a real click goes there without another look
        title = str(win.get("title") or "")
        image = None
        wanted, self._shot_next = getattr(self, "_shot_next", False), False
        if wanted or not any(not str((c.get("path") or [""])[0]).startswith("menubar") for c in raw):
            # H2: the tree gave nothing usable, or the last step's target wasn't in it: the window's picture, once
            image = await asyncio.to_thread(self._screenshot)
        self._last_image = image
        self._looked = Observation(lane=self.lane, controls=tuple(out), data_text=ctl.data_text(title, raw), title=title,
                                   where=self.scope.app, window_id=str(self.scope.window.get("hwnd") or "") or None,
                                   ts=time.time(), image=image)
        self._raws[self._looked.ts] = by_ref
        while len(self._raws) > LOOKS_KEPT:
            self._raws.pop(next(iter(self._raws)))
        return self._looked

    async def peek(self) -> tuple:
        """The controls of the task's window now, for comparing only (engine/watch.py): no numbers, no picture, and
        nothing this driver knows is changed. Empty when it can't be read."""
        w = dict(self.scope.window)
        raw = await asyncio.to_thread(platform.get().snapshot, w, w.get("rect"), PEEK_S)
        return tuple(ctl.to_control(c, 0) for c in raw or ())

    def _note_dialogs(self, raw: list) -> None:
        """Bug 160: whose the sheets and dialogs on this look are. New ones soon after a step of ours are its result,
        unless the user clicked or typed since that step began. Rows, text and pictures that fill in later are ours too
        while all we knew of it is still there. A button or a field that is new later, or a second one of a name ours
        has, is another dialog's: nothing read here tells two sheets apart, so it is the user's. One that was already
        up, or came up by itself, never is ours."""
        from ... import sensitive

        count = collections.Counter(sensitive.dialog_key(c) for c in raw if c.get("dialog") in sensitive.DIALOG_KINDS)
        now, was = frozenset(count), self._dialogs
        new, ours = now - frozenset(was), self._ours & now
        if new and self._stepped is not None:
            began, ended = self._stepped
            alone = max(self.signals.user_at.values(), default=-1e9) < began
            if alone and self.signals._clock() - ended <= OPENS_WITHIN_S:
                ours |= new
            elif alone and self._ours and self._ours <= now:
                ours |= {k for k in new if k[0] in FILLS_IN}
        if self._stepped is None or self.signals._clock() - self._stepped[1] > OPENS_WITHIN_S:
            ours -= {k for k in ours & frozenset(was) if k[0] not in FILLS_IN and count[k] > was[k]}
        self._ours, self._dialogs = ours, count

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
        self.shot_drawn_on = bool(getattr(shot, "drawn_on", False))  # bug 151
        if shot is None or not getattr(shot, "b64", "") or not mon.w:
            return None
        b64 = shot.b64
        try:
            from ...engine import private
        except Exception:
            return None  # fail closed: no picture when Private mode can't be checked
        if private.on():
            # Freefall parity, Private mode: everything outside the shared window is black before the picture goes
            # anywhere; no picture at all when that can't be done
            if not private.allows(self.scope.window):
                return None
            b64 = private.mask(b64, (float(mon.x), float(mon.y)), float(shot.w) / float(mon.w),
                               self.scope.window.get("rect") or (0, 0, 0, 0))
            if not b64:
                return None
        try:
            self.turn.tr.step("observe_via", {}, "screenshot")
        except Exception:
            pass
        return Screenshot(b64=b64, px=(int(shot.w), int(shot.h)), origin=(float(mon.x), float(mon.y)),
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

    # -- the same press once more (bug 40) ----------------------------------------------------------------------------
    def _press_of(self, command: Command, raws: dict) -> Optional[dict]:
        """A click as {window, rect, how}: the window its control was in on the look `raws`, and the control's place
        (for a click_at, the smallest control that holds the point). None for anything else, or with no place."""
        if command.kind not in (CommandKind.CLICK, CommandKind.CLICK_AT):
            return None
        if command.ref is not None:
            raw = raws.get(command.ref) or (getattr(self, "_seen", None) or {}).get(command.ref) or {}
        elif command.x is None or command.y is None:
            return None
        else:
            at = [c for c in raws.values() if c.get("rect") and escalate._holds(c["rect"], command.x, command.y)]
            raw = min(at, key=lambda c: c["rect"][2] * c["rect"][3], default=None) or \
                {"rect": [command.x - 3, command.y - 3, 6, 6], "in_window": self.scope.window.get("hwnd")}
        if not raw.get("rect") or not raw.get("in_window"):
            return None
        return {"window": raw["in_window"], "rect": list(raw["rect"]),
                "how": (command.button, command.count, tuple(command.mods or ()))}

    def _same_press(self, command: Command, raws: dict) -> Optional[dict]:
        """The last click that went through, when `command` is that click again: the same window on the look it was
        chosen from, the same place in it, the same button."""
        last, now = self._pressed, self._press_of(command, raws) if self._pressed else None
        if not last or not now or now["window"] != last["window"] or now["how"] != last["how"]:
            return None
        x, y, w, h = now["rect"]
        return last if escalate._holds(last["rect"], x + w / 2, y + h / 2) else None

    @staticmethod
    def _is_gone(press: Optional[dict]) -> bool:
        """The window it was made in is no longer on the screen. False when that can't be read."""
        if not press:
            return False
        try:
            W = platform.get().windows()
            there = {int(w.get("hwnd") or 0) for w in [W.front or {}, *W.stack, *W.popups]} - {0}
        except Exception:
            return False
        return bool(there) and int(press["window"]) not in there

    async def press_is_over(self, command: Command, look: Optional[Observation] = None) -> bool:
        """`command`, chosen from `look` (the last one when not given), is the click that just went through once more,
        and the window it was made in is gone since: that click closed it. Live, 24 Dec: "leave call" ended the call, the
        look a moment later still showed it, and it was pressed again. Such a press is never made: the same name in
        another of the app's windows is another button, for a look at that window to choose."""
        raws = self._raws.get(getattr(look, "ts", None), self._raw)
        return await asyncio.to_thread(self._is_gone, self._same_press(command, raws))

    async def act(self, command: Command) -> ActResult:
        press, self._again = self._press_of(command, self._raw), self._same_press(command, self._raw)
        if await asyncio.to_thread(self._is_gone, self._again):
            self.covered = None
            return ActResult(ok=False, reason=errors.NO_SUCH_CONTROL, ms=0)
        chosen, self.chosen_on = getattr(self, "chosen_on", None), None
        self.sending_at = time.monotonic()  # nothing of this action is on the screen before now (engine/watch.py)
        self._from = next((o for o in (chosen, self._looked) if o is not None and command.ref is not None
                           and o.control(command.ref) is not None), None)
        began, self.whose = self.signals._clock(), ""
        try:
            r = await self._act(command)
        finally:
            self.weighty = False
        if r.ok or r.reason == errors.NOTHING_CHANGED:
            self._stepped = (began, self.signals._clock())
        self._again = None
        if r.ok and press:
            self._pressed = press
        if r.ok and self._card is not None and not await asyncio.to_thread(self._still_away):
            self._card = None  # done with them back, or never gone; a step that needs no window in front settles nothing
        self.covered = await asyncio.to_thread(self._cover, command) if r.reason == errors.OFF_WINDOW else None
        return r

    def _cover(self, command: Optional[Command] = None) -> Optional[dict]:
        """The other app's window that is in the way of the task's (Platform.covering), at the command's own place."""
        point = None
        if command is not None and command.x is not None and command.y is not None:
            point = (command.x, command.y)
        elif command is not None and command.ref is not None:
            raw = self._raw.get(command.ref) or (getattr(self, "_seen", None) or {}).get(command.ref) or {}
            if raw.get("rect"):
                x, y, w, h = raw["rect"]
                point = (x + w / 2, y + h / 2)
        try:
            return platform.get().covering(self.scope.window, point)
        except Exception:
            return None

    async def _act(self, command: Command) -> ActResult:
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
        if k == CommandKind.CLICK and command.pointer():
            return await self._pointer_click_ref(command, done)
        if k == CommandKind.TYPE and command.ref is None:
            return await self._type_here(command, done)
        if getattr(self, "drive", False) and command.ref is not None:
            # Drive works the way a person, Claude's computer use and Freefall do: the real pointer on the place the
            # planner saw, the real keyboard, and the next look says whether it worked. Live, 22 Dec, 60 tasks: clicks
            # through Accessibility took 2.5 s and 32% came back "not found" (the page moved while the planner
            # thought; a big page's quick look stopped part way; a chat row's time changed); typing that way took 3 s
            # and half never reached the box (WhatsApp, web apps ignore it). A real click took 0.16 s, real typing
            # 0.22 s, and both always reached the app. Background (never moves the pointer) keeps the ladder below.
            if k == CommandKind.CLICK and command.button == "left" and command.count == 1 and not command.mods:
                return await self._drive_click_ref(command, done)
            known = self._raw.get(command.ref) or (getattr(self, "_seen", None) or {}).get(command.ref) or {}
            if k == CommandKind.TYPE and not known.get("page") and str(known.get("kind") or "") != "document":
                # a writing page (Notepad, Word, Notes) keeps the ladder: typing there adds at its own cursor, and a
                # click in the middle of the page would move that cursor
                return await self._drive_type_ref(command, done)
        if k in _ON_CONTROL:
            if command.ref is None:
                return done(False, reason=errors.NO_SUCH_CONTROL)
            obs = await self.observe()  # on the screen now, not when the model looked
            ref = self._now_is(command.ref)
            c, raw = obs.control(ref), self._raw.get(ref)
            if await asyncio.to_thread(self._is_gone, self._again):
                return done(False, reason=errors.NO_SUCH_CONTROL)  # the look moved on to another window (bug 40)
            if c is None or raw is None:
                # Live, 18 Dec (Outlook): a heavy app's tree (a WebView) didn't finish in the quick look, so the
                # control the planner had just seen "wasn't there". One more look, with time, before saying so.
                obs = await self.observe(patient=True)
                ref = self._now_is(command.ref)
                c, raw = obs.control(ref), self._raw.get(ref)
            if c is None or raw is None:
                return done(False, reason=errors.NO_SUCH_CONTROL)
            if "disabled" in c.state:
                return done(False, reason=errors.CONTROL_DISABLED)
            if c.secure and k != CommandKind.CLICK:
                return done(False, reason=errors.SECURE_FIELD)
            confirmed, self._confirmed = self._confirmed is command, None
            if k == CommandKind.CLICK:
                res = await self._step(raw, "click", None, done, confirmed=confirmed, row=self._row_of(ref))
                if not res.ok and res.reason == errors.NOT_SUPPORTED and raw.get("rect") and getattr(self, "drive", False):
                    # Live, 17 Dec: Spotify's "Play" button: no accessibility way could press it ("I can't do that
                    # kind of step here") and the task stalled. In Drive, a real click at its middle, as Freefall
                    # clicks; the user's yes to this command (if they gave one) still counts, so no second card.
                    if confirmed:
                        self._gate().confirm_next(command)
                    return await self._pointer_click_ref(command, done)
                return res
            if k == CommandKind.SELECT and str(raw.get("kind") or "") != "combobox":
                return done(False, reason=errors.NOT_SUPPORTED)  # F216: no select/expand in the platform layer
            return await self._step(raw, "set_value", command.text, done, confirmed=confirmed, row=self._row_of(ref))
        if k == CommandKind.WAIT_FOR:
            return await self._wait_for(command.text, done)
        if k == CommandKind.OPEN_APP:
            return await self._open_app(command.app, done)
        if k == CommandKind.KEY:
            return await self._key(command, done)
        if k == CommandKind.CLICK_AT:
            return await self._click_at(command, done)
        if k == CommandKind.DRAG:
            return await self._drag(command, done)
        if k == CommandKind.HOVER:
            return await self._hover(command, done)
        if k == CommandKind.SCROLL:
            return await self._scroll(command, done)
        return done(False, reason=errors.NOT_SUPPORTED)  # back, open_url

    # -- PR G: a key or a shortcut in the front app (Spotify, Keynote, Finder) ------------------------------------
    async def _key(self, command: Command, done) -> ActResult:
        """The same rules as the browser (autopilot/keys.py): the app's own window in front, a letter, digit or Space
        never into a text field (unknown focus: a card), a combination by its tier, never with a secure field focused;
        then act() and the gate; through the shell (the front-pid and secure-input checks again, in Rust)."""
        from .. import keys as keys_mod

        name = keys_mod.shell_name(command.key or "")
        pid = int(self.scope.window.get("pid") or 0)
        if name is None or pid <= 0:
            return done(False, reason=errors.NOT_SUPPORTED)
        # Bug 12: each part of the key press is timed for the trace, and the focused element is read once for all of
        # the key's rules (its kind and, for Enter, its name)
        self.key_timing, self._key_focus = None, _UNREAD
        timing = self._timing = keys_mod.Timing()
        try:
            t = time.monotonic()
            front = self._front_is_this_app(pid)
            timing.add("front", t)
            if not front:
                return done(False, reason=errors.OFF_WINDOW)  # a key goes only to the app the task is in, in front
            t = time.monotonic()
            why = await keys_mod.check(command.key or "", self.scope.app, self._focus_kind,
                                       timing.timed("card")(lambda t: self._ask_key(command, t)), self._unsaved,
                                       focus_name=self._focus_name, confirmed=self._confirmed is command)
            timing.add("check", t)
            if why:
                return done(False, reason=why)

            async def send() -> ActResult:
                try:
                    ok = await self._send_key(what="key", key=name, pid=pid, timing=timing)
                except Exception:
                    ok = False
                return done(bool(ok), changed=None, reason="" if ok else errors.NOT_SUPPORTED)

            focus = None if self._confirmed is command else await self._key_at(command)
            r = await self._gate(command).run(command, None, self.scope.app, send, focus=focus)
            if r.ok:
                keys_mod.keep_undo(self.turn, command.key or "", pid)
            return r
        finally:
            self.key_timing, self._timing, self._key_focus = timing.summary(), None, _UNREAD

    async def _ask_key(self, command: Command, text: str) -> bool:
        """keys.check's card; a yes is the yes to this press, so the gate behind it doesn't ask again (bug 71)."""
        from .. import keys as keys_mod

        yes = await keys_mod.ask_card(self.turn, text)
        if yes:
            self.confirm_next(command)
        return yes

    async def _key_at(self, command: Command) -> dict:
        """What the gate judges this key by (gated.key_focus): the focused element, from this key press's own read."""
        from ... import commits
        from ..gated import key_focus

        f = await self._focused_now() if command.key in commits.FOCUS_KEYS else None
        if not f:
            return key_focus(known=False, screen=self._looked)
        secure = f.get("password") or f.get("secure")
        return key_focus(f.get("name") or f.get("placeholder") or "", f.get("kind") or "", screen=self._looked,
                         address=not secure and commits.looks_like_address(str(f.get("value") or "")))

    # -- H2: a click at a point of this turn's screenshot ----------------------------------------------------------
    async def _click_at(self, command: Command, done) -> ActResult:
        """Only the app in front, inside its window; what is really at the point (Accessibility) must not be a secure
        field or a sensitive region, and its name must agree with the label; then act() and the gate, the shell's
        click, and Verify like any click."""
        x, y = command.x, command.y
        pid = int(self.scope.window.get("pid") or 0)
        if x is None or y is None or pid <= 0 or not self._front_is_this_app(pid) or not self._in_window(x, y):
            return done(False, reason=errors.OFF_WINDOW)
        why = await self._point_check(x, y, command.text or "")
        if why:
            return done(False, reason=why)
        hit = getattr(self, "_hit", None)
        if command.pointer() and (command.button != "left" or command.count != 1 or command.mods):
            # Freefall parity: another button, more presses or held keys go through the shell's pointer op
            send = self._sure_click(done, x, y, as_seen=self._as_seen(command, hit),
                                    want=hit if self._label_names(command, hit) else None, how=command)
        else:
            send = self._sure_click(done, x, y, as_seen=self._as_seen(command, hit),
                                    want=hit if self._label_names(command, hit) else None)
        # Live, 20 Dec (a feedback form, "...then submit it"): the gate got no control for a click_at, so it took the
        # point for a button, and in a task that submits every button commits: the click into "Your name" waited 60 s
        # on a card. What Accessibility says is at the point decides, as for a click on a listed control; with nothing
        # read there it stays a button (it asks), as before.
        return await self._gate(command).run(command, None, self.scope.app, send, at_point=hit)

    @staticmethod
    def _label_names(command: Command, hit) -> bool:
        """Accessibility names a control at the point, and it agrees with the label."""
        from ..fake_driver import names_agree

        name = str((hit or {}).get("name") or "").strip()
        return bool(name and (command.text or "").strip() and str(hit.get("kind") or "control") != "control"
                    and names_agree(name, command.text))

    def _frame(self):
        return getattr(self, "planner_frame", None) or getattr(self, "_last_image", None)

    def _moved_here(self, px: float, py: float) -> bool:
        """An end of a drag was changed by an earlier drag of ours, chosen from this same picture."""
        frame = self._frame()
        return any(f is frame and min(x, x2) - spot.HALF_W <= px <= max(x, x2) + spot.HALF_W
                   and min(y, y2) - spot.HALF_H <= py <= max(y, y2) + spot.HALF_H
                   for f, (x, y, x2, y2) in getattr(self, "_drags", ()))

    def _as_seen(self, command: Command, hit):
        """For a click aimed at a picture: a check, run once the pointer is there, that the spot still looks as it did
        in the picture the planner answered (`planner_frame`, set by the engine; else this driver's last one). Live,
        24 Dec: a dialog closed before the click, and the click opened what was under it. None when Accessibility
        names a control there that agrees with the label, or there is no picture to compare with."""
        if self._label_names(command, hit):
            return None
        return self._as_pictured(command.x, command.y)

    @staticmethod
    def _same_beside_ours(P, frame, x: float, y: float, window) -> bool:
        """Bug 151: a picture that may hold Oculiz's own drawings can't say by itself that the screen changed, nor that
        it didn't: what is not under them has to match, over a wider area."""
        was = spot.planned(frame, x, y, window, wider=spot.WIDER)
        try:
            now = P.capture_area(was[0]) if was is not None else None
        except Exception:
            now = None
        return now is not None and spot.same_beside_ours(was[1], now, frame.scale)

    def _as_pictured(self, x: float, y: float, moving: bool = False):
        """A check that the spot looks as it did in the planner's picture; None when there is no picture. moving: a spot
        that doesn't stand still (a video, a clock) can't be held to a picture, so it is no reason to stop."""
        frame = self._frame()
        if frame is None:
            return None
        planners = getattr(self, "planner_frame", None) is not None
        frame_drawn_on = getattr(self, "planner_drawn_on" if planners else "shot_drawn_on", False)

        def check() -> bool:
            P = platform.get()
            try:
                window = (P.windows().front or {}).get("rect") or self.scope.window.get("rect")
            except Exception:
                window = self.scope.window.get("rect")
            was = spot.planned(frame, x, y, window)
            try:
                now = P.capture_area(was[0]) if was is not None else None
            except Exception:
                now = None
            if now is not None and (frame_drawn_on or unseen.drawn_on(now)):
                self.held_to_drawn_on = True  # the engine's trace says so
                return self._same_beside_ours(P, frame, x, y, window)
            if now is None or spot.same(was[1], now):  # no picture can be taken: as before
                return True
            if not moving:
                return False
            time.sleep(STILL_S)
            try:
                again = P.capture_area(was[0])
            except Exception:
                again = None
            return again is not None and not spot.same(now, again)
        return check

    # -- Freefall parity: Drive mode's other pointer commands -------------------------------------------------------
    def _gate(self, command: Optional[Command] = None):
        """The driver's own gate for keys and pointer ops. Live, 22 Dec: "Send "hi"?" was confirmed on the engine's
        card, then this gate asked again for the same Enter and the message was never sent: the user's yes on Check's
        card (confirm_next) now reaches this gate too, for exactly that command."""
        from ..gated import Gate

        gate = getattr(self, "_key_gate", None) or Gate(self.turn, self.host)
        self._key_gate = gate
        if command is not None:
            if self._confirmed is command:
                gate.confirm_next(command)
            self._confirmed = None
        return gate

    def _in_window(self, x: float, y: float) -> bool:
        try:
            front = platform.get().windows().front or {}
        except Exception:
            front = {}
        rx, ry, rw, rh = front.get("rect") or self.scope.window.get("rect") or (0, 0, 0, 0)
        return rx <= x < rx + rw and ry <= y < ry + rh

    async def _point_check(self, x: float, y: float, label: str, *, need_name: bool = True) -> str:
        """What is really at the point (Accessibility): never a secure field or a sensitive region, and (need_name) its
        name agrees with the label. "" when it may go on, else an errors code."""
        from ... import sensitive
        from ...engine import risky
        from ..fake_driver import names_agree

        self._hit = None
        if not await asyncio.to_thread(escalate.bring_on_top, self.scope, x, y):
            return errors.OFF_WINDOW  # another window is over that point, and stayed there
        try:
            hit = await asyncio.to_thread(platform.get().element_at, x, y, True)
        except Exception:
            hit = None
        if not hit:
            return ""
        self._hit = dict(hit)
        owner, mine = int(hit.get("pid") or 0), int(self.scope.window.get("pid") or 0)
        if owner and mine and owner != mine:
            # A real click lands on whatever is on top at the point: another app's window (or a panel) is there, so the
            # click would go to it, not the task's app. Live, 22 Dec: clicks on Amazon's Go changed nothing.
            return errors.OFF_WINDOW
        if hit.get("password") or hit.get("secure"):
            return errors.SECURE_FIELD
        found = sensitive.classify(list(self._raw.values()) + [dict(hit)], target=dict(hit), ours=self._ours)
        if found is not None:
            self.whose = found.kind
            return errors.SENSITIVE_REGION
        # What the AI sees is the truth; the app's own names only help. Live, 19 Dec (Notepad): the AI saw the empty page
        # and clicked it three times, and each click was refused because the app calls that place something else. An
        # icon, a canvas, a drawing, a game: most of what is on a screen has another name or none. So a name that differs
        # stops a click only when the thing there is one that sends, pays or deletes and the AI meant something else.
        name = " ".join(str(hit.get("name") or "").split())
        if need_name and not names_agree(name, label) and not hit.get("editable") \
                and risky.which(name) and not risky.which(label):
            self.at_point = name[:60]
            return errors.NO_SUCH_CONTROL
        return ""

    async def _type_here(self, command: Command, done) -> ActResult:
        """`type "text"`: where the cursor is, as a person types after clicking there. For every place the app doesn't
        list as a text box (a canvas, an editor of its own, a game's chat). Never into a password or card field, and
        never when a button, a list or a plain web page has the keyboard (there, letters are shortcuts)."""
        pid = int(self.scope.window.get("pid") or 0)
        if pid <= 0 or not command.text or not self._front_is_this_app(pid):
            return done(False, reason=errors.OFF_WINDOW)
        P = platform.get()
        try:
            f = await asyncio.to_thread(P.focused) or {}
        except Exception:
            f = {}
        if f.get("password") or f.get("secure") or tiers_mod.never_name(f.get("name")):
            return done(False, reason=errors.SECURE_FIELD)
        if (str(f.get("kind") or "") in _NOT_FOR_TEXT or f.get("read_only")) and not _SUM.fullmatch(command.text):
            return done(False, reason=NO_CURSOR)

        async def send() -> ActResult:
            held = (await asyncio.to_thread(readback.cursor, P, None))[1]
            ok = await type_text(P, command.text, pid)
            if not ok:
                return done(False, reason=errors.NOT_SUPPORTED)
            # the words are there, when the box can be read; else the next look shows it
            await self._sleep(0.15)
            seen = (await self._typed_in(P, f if f.get("rect") else None, held, command.text))[0]
            return done(True, changed=seen or None)

        box = Control(ref=-1, role="textbox", name=str(f.get("name") or ""))
        return await self._gate(command).run(command, box, self.scope.app, send)

    def _full_screen(self) -> bool:
        P = platform.get()
        try:
            rect = (P.windows().front or {}).get("rect") or self.scope.window.get("rect")
            return any(is_full_screen(rect, m) for m in P.displays())
        except Exception:
            return False

    async def _pointer_away(self, P) -> bool:
        """The pointer to the middle of the window, when it is still where Oculiz put it (never the user's), and what it
        brought down (a full-screen window's bars, a menu) given time to leave. True when it was moved."""
        left, self._left_at = getattr(self, "_left_at", None), None
        if left is None:
            return False
        try:
            cx, cy = await asyncio.to_thread(P.cursor)
            if abs(cx - left[0]) > 3 or abs(cy - left[1]) > 3:
                return False
            x, y, w, h = (P.windows().front or {}).get("rect") or self.scope.window["rect"]
            self.signals.expect()
            try:
                await asyncio.to_thread(P.input, "pointer", what="move", x=x + w / 2, y=y + h / 2,
                                        pid=int(self.scope.window.get("pid") or 0))
                await self._sleep(POINTER_AWAY_S)
            finally:
                self.signals.done_acting()
            return True
        except Exception:
            return False

    def _is_target(self, now, raw, before) -> bool:
        """What is at the point is the control the planner meant (`raw`), and the thing that was there a moment ago
        (`before`). True when it can't be read."""
        if not now:
            return True
        owner, mine = int(now.get("pid") or 0), int(self.scope.window.get("pid") or 0)
        if owner and mine and owner != mine:
            return False
        return (raw is None or _same_place(now, raw)) and _same_thing(before or {}, now)

    async def _still_there(self, P, x: float, y: float, raw, before) -> bool:
        """What is at the point now is still the target, not a bar or a menu that has come over it. What covers it is
        kept in at_point, for the planner."""
        now = await self._at(P, x, y)
        if self._is_target(now, raw, before):
            return True
        self.at_point = " ".join(str(now.get("name") or "").split())[:60] or f"a {now.get('kind') or 'control'}"
        return False

    async def _pointer_there(self, P, x: float, y: float, raw, before) -> bool:
        """The pointer at the point first: moving it there can bring something else under it. Then, still the target?"""
        try:
            await asyncio.to_thread(P.input, "pointer", what="move", x=x, y=y,
                                    pid=int(self.scope.window.get("pid") or 0))
            self._left_at = (x, y)
            await self._sleep(POINTER_SETTLE_S)
        except Exception:
            pass  # a shell that can't move it alone: what is there now is still checked
        return await self._still_there(P, x, y, raw, before)

    async def _hold(self, P, x: float, y: float, raw, before) -> Optional[Held]:
        """The target itself, before the pointer moves: what comes over it later can't be taken for it. None when it
        can't be read, isn't the target, or is a private field."""
        try:
            held = await asyncio.to_thread(P.hold_at, x, y)
        except Exception:
            return None
        if held is None or held.info.get("password") or not self._is_target(held.info, raw, before):
            return None
        return held

    def _halted(self) -> str:
        return errors.STOPPED if self.stop_requested() else errors.PAUSED if self.pause_requested() else ""

    def _other_points(self, P, want, x: float, y: float):
        """Other places on the control `want` for the same click, where its window is on top (bug 21)."""
        if not want or not want.get("rect") or want.get("editable") or want.get("kind") not in _SAME_ALL_OVER:
            return
        left, top, w, h = want["rect"]
        for fx, fy in OTHER_POINTS:
            p = (left + w * fx, top + h * fy)
            if p != (x, y) and self._in_window(*p) and escalate.on_top(P, self.scope, *p) is not False:
                yield p

    async def _is_control(self, P, x: float, y: float, want) -> bool:
        """What is at another point of `want` is seen to be `want` itself, and nothing private: unreadable is no."""
        from ... import sensitive

        now = await self._at(P, x, y)
        owner, mine = int(now.get("pid") or 0), int(self.scope.window.get("pid") or 0)
        return bool(now) and not (owner and mine and owner != mine) and not (now.get("password") or now.get("secure")) \
            and _same_control(now, want) \
            and sensitive.classify(list(self._raw.values()) + [dict(now)], target=dict(now), ours=self._ours) is None

    async def _reach(self, P, x: float, y: float, raw, before, want):
        """The pointer on the target: at (x, y), else at another point of the same control `want` that isn't covered.
        The point, or None (at_point then says what is over the first one)."""
        if await self._pointer_there(P, x, y, raw, before):
            return x, y
        in_the_way = self.at_point
        for px, py in self._other_points(P, want, x, y):
            if self._halted():
                return None
            self.signals.expect(px, py)
            try:
                await asyncio.to_thread(P.input, "pointer", what="move", x=px, y=py,
                                        pid=int(self.scope.window.get("pid") or 0))
                self._left_at = (px, py)
                await self._sleep(POINTER_SETTLE_S)
                if await self._is_control(P, px, py, want) and not self._halted():
                    self.at_point = ""
                    return px, py
            except Exception:
                break  # a shell that can't move the pointer alone
            finally:
                self.signals.done_acting()
        self.at_point = in_the_way
        return None

    async def _act_covered(self, done, P, held: Optional[Held], focus_only: bool, how=None) -> ActResult:
        """Something came over the target once the pointer was there: no click. The target itself does its own action
        through Accessibility; when it has none, off_window (at_point says what is in the way). `how`: a click with
        another button, count or held keys: only a plain right click has such an action, the control's own menu. When
        the control doesn't answer in time the menu may be open: that counts as sent, and nothing follows it."""
        did = ""
        if how is not None and (how.button != "right" or how.count != 1 or how.mods):
            held = None
        if held is not None:
            try:
                did = await asyncio.to_thread(P.act_on, held, focus_only) if how is None \
                    else await asyncio.to_thread(P.act_on, held, menu=True)
            except Exception:
                did = ""
        if did and how is not None:
            self.at_point = ""
            return done(True, changed=None)
        await self._pointer_away(P)
        if did:
            self.at_point = ""
        return done(bool(did), changed=None, reason="" if did else errors.OFF_WINDOW)

    async def _press_at(self, P, x: float, y: float) -> str:
        """The plain click: "" when it was sent, else why not. The shell looks which app is in front right before it:
        with another one's nothing is pressed. When the user went there it is theirs, and nothing is raised over it
        (bug 114). A window that came by itself: the task's comes forward and the press is sent, once. When that can't
        be told, or the window won't come, a click goes only where the task's window is still the one at the point, and
        one that can't be taken back (`weighty`) isn't sent. Any other no may have pressed: never sent again."""
        from ...platform.base import NotAttempted

        pid = int(self.scope.window.get("pid") or 0)

        async def press(**kw) -> str:
            return "" if await asyncio.to_thread(P.input, "click", x=x, y=y, **kw) else errors.NOT_SUPPORTED

        try:
            return await press(pid=pid)
        except NotAttempted:
            pass
        if self._halted():
            return self._halted()
        if await asyncio.to_thread(self._still_away):
            self.signals.pause("window")
            return errors.PAUSED
        if self.signals.watching and await asyncio.to_thread(
                escalate.bring_forward, P, self.scope, lambda: self._front_is_this_app(pid)):
            try:
                return self._halted() or await press(pid=pid)
            except NotAttempted:
                pass
        if self.weighty or await asyncio.to_thread(escalate.on_top, P, self.scope, x, y) is not True:
            return errors.OFF_WINDOW
        return self._halted() or await press()

    def _users_now(self) -> str:
        """Asked right before the pointer is taken: did the user stop, or take over? The watch reads the cursor only
        every POLL_S, and not at all while Oculiz acts, so it is read here once more, against where Oculiz last left it."""
        self.signals.tick()
        return self._halted()

    def _sender_click(self, done, x: float, y: float):
        """H0's plain click (the shell's click op), as Oculiz's own input: the pointer watch expects it."""
        async def send() -> ActResult:
            why = self._users_now()
            if why:
                return done(False, reason=why)
            self.signals.expect(x, y)
            try:
                why = self._halted() or await self._press_at(platform.get(), x, y)
            except Exception:
                why = errors.NOT_SUPPORTED
            finally:
                self.signals.done_acting()
            return done(not why, changed=None, reason=why)

        return send

    def _sure_click(self, done, x: float, y: float, raw=None, focus_only: bool = False, as_seen=None, want=None,
                    how: Optional[Command] = None, row=None):
        """A click on the control the planner meant, the same way everywhere on the screen: the pointer goes there, and
        the click goes only if the target is still what is under it. Else _act_covered, on the element that was there
        before the move. focus_only: a box about to be typed into is given the cursor, never pressed. as_seen: _as_seen.
        want: the control whose other points may take the click when its middle is covered (`raw` when not given).
        how: the command, for another button, more presses or held keys. row: _row_of. One click or one action, never both."""
        before = dict(getattr(self, "_hit", None) or {})
        want = None if focus_only else want or raw

        async def send() -> ActResult:
            P = platform.get()
            if row is not None and not await row():
                return done(False, reason=errors.NO_SUCH_CONTROL)  # the list changed while a card was up (bug 53)
            held = await self._hold(P, x, y, raw, before)
            if how is not None and held is not None and (as_seen is not None or held.info.get("kind") == "edit"
                                                                or not _same_control(held.info, want)):
                held = None  # its menu is asked for only on the control that was meant, never in text
            there, why, changed, over = None, errors.NOT_SUPPORTED, False, False
            if self._users_now():
                return done(False, reason=self._halted())
            # the pointer sets out: what it passes over may change. Set once, also when _press_at raises the window and
            # presses again: a reading from after this moment is never one from before the press
            self.sending_at = time.monotonic()
            self.signals.expect(x, y)
            try:
                there = await self._reach(P, x, y, raw, before, want)
                changed = there and as_seen is not None and not await asyncio.to_thread(as_seen)
                over = bool(there) and await asyncio.to_thread(self._is_gone, self._again)
                if there and not changed and not over:
                    px, py = there
                    if there != (x, y):
                        self.signals.click_at(px, py)
                    # the last moment: the checks above took a while, and the shell's call is the whole press (down, up)
                    halted = self._halted()
                    if halted:
                        why = halted
                    elif how is None:
                        why = await self._press_at(P, px, py)
                    elif await asyncio.to_thread(P.input, "pointer", what="click", x=px, y=py, button=how.button,
                                                 count=how.count, mods=list(how.mods),
                                                 pid=int(self.scope.window.get("pid") or 0)):
                        why = ""
            except Exception:
                why = errors.NOT_SUPPORTED
            finally:
                self.signals.done_acting()
            if not there:
                if self._halted():
                    return done(False, reason=self._halted())
                return await self._act_covered(done, P, held, focus_only, how)
            if over:
                return done(False, reason=errors.NO_SUCH_CONTROL)  # this press closed its window the first time (bug 40)
            if changed:
                return done(False, reason=SCREEN_CHANGED)
            return done(not why, changed=None, reason=why)

        return send

    def _sender(self, what: str, done, **args):
        """One shell pointer op, as Oculiz's own input (the watch doesn't take it for the user's)."""
        async def send() -> ActResult:
            self.signals.expect(args.get("x"), args.get("y"))
            try:
                ok = await asyncio.to_thread(platform.get().input, "pointer", what=what, **args)
            except Exception:
                ok = False
            finally:
                self.signals.done_acting()
            return done(bool(ok), changed=None, reason="" if ok else errors.NOT_SUPPORTED)

        return send

    # -- Drive: the place the planner saw, the real pointer, the real keyboard -----------------------------------------
    async def _free_point(self, raw: dict):
        """Where to press `raw`: its middle, else, when that is covered, another point of it that is seen to be it.
        (x, y, "") or (its middle, an errors code)."""
        x, y, w, h = raw["rect"]
        cx, cy = x + w / 2, y + h / 2
        why = await self._point_check(cx, cy, str(raw.get("name") or ""), need_name=False)
        hit = getattr(self, "_hit", None)
        if not why and _covers(hit, raw):  # the app's own bar, box or menu, there since before this look (bug 104)
            why, self.at_point = errors.OFF_WINDOW, " ".join(str(hit.get("name") or "").split())[:60]
        if why != errors.OFF_WINDOW:
            return cx, cy, why
        P = platform.get()
        for px, py in self._other_points(P, raw, cx, cy):
            other = await self._point_check(px, py, str(raw.get("name") or ""), need_name=False)
            if other == errors.SENSITIVE_REGION:
                return cx, cy, other
            if not other and _same_control(getattr(self, "_hit", None), raw):
                self.at_point = ""
                return px, py, ""
        return cx, cy, why

    async def _drive_target(self, ref: int):
        """The control at `ref` and the point to press: where it was when the planner looked, with no new look when
        what is at that point now still agrees (the same place, or a name that matches). Else one fresh look, by its
        ref and then by its fingerprint (role and name; a chat row whose time changed). One of several alike (a "Delete"
        in every row) also goes by its row's own words (bug 53). (control, raw, x, y, "") or (None, None, 0, 0, errors
        code)."""
        raw = self._raw.get(ref) or (getattr(self, "_seen", None) or {}).get(ref)
        covered = False
        for fresh in (False, True):
            if fresh:
                old = raw
                await self._pointer_away(platform.get())  # what is in the way may be there only because of the pointer
                await self.observe()
                raw = self._raw.get(self._now_is(ref))
                if raw is None and old is not None and not self._one_of_several(ref):
                    c_old = ctl.to_control(old, ref)
                    found = await self._refind(c_old.fingerprint)
                    raw = found
            if raw is None or not raw.get("rect"):
                continue
            if not fresh and not await self._row_in_place(ref):
                continue
            x, y, w, h = raw["rect"]
            cx, cy = x + w / 2, y + h / 2
            pid = int(self.scope.window.get("pid") or 0)
            if pid <= 0 or not self._front_is_this_app(pid):
                return None, None, 0, 0, errors.OFF_WINDOW
            if not self._in_window(cx, cy):
                continue  # scrolled out of the window since: look again
            cx, cy, why = await self._free_point(raw)
            if why and why != errors.OFF_WINDOW:
                return None, None, 0, 0, why
            covered = bool(why)
            if not why and (fresh or _same_place(getattr(self, "_hit", None), raw)):
                c = ctl.to_control(raw, self._ref_of(raw, ref))
                return c, raw, cx, cy, ""
        return None, None, 0, 0, errors.OFF_WINDOW if covered else errors.NO_SUCH_CONTROL

    # -- one of several alike: the row it is in (bug 53; engine/refind.py says which) -----------------------------------
    def _now_is(self, ref: Optional[int]) -> Optional[int]:
        """The number the control chosen as `ref` has on the last look; None when it is gone, or it was one of several
        alike and which one it is now isn't certain. `ref` itself when the look it was chosen on isn't known."""
        from ...engine import refind

        was, now = self._from, self._looked
        old = was.control(ref) if was is not None and ref is not None else None
        if old is None or now is None or now is was:
            return ref
        same = now.control(ref)
        if same is not None and refind.still(old, was, now, same):
            return ref
        if same is None and not refind.twins(old, was) and not refind.twins(old, now):
            return ref  # not there: the caller's own ways of finding it
        found = refind.again(old, was, now)
        return found.ref if found is not None else None

    def _one_of_several(self, ref: int) -> bool:
        from ...engine import refind

        old = self._from.control(ref) if self._from is not None else None
        return old is not None and (refind.twins(old, self._from) or refind.twins(old, self._looked))

    async def _row_in_place(self, ref: int) -> bool:
        """For one of several alike: what its row says is still where it was, by what Accessibility says is at those
        places now (a few quick reads, no look). True for any other control. False when it isn't, or can't be told."""
        from ...engine import refind

        old = self._from.control(ref) if self._from is not None else None
        if old is None or not refind.twins(old, self._from):
            return True
        words = [w for w in refind.row_words(old, self._from) if w.box]
        if not words or len(words) > ROW_WORDS_MAX:
            return False
        P = platform.get()
        for w in words:
            now = await self._at(P, w.box[0] + w.box[2] / 2, w.box[1] + w.box[3] / 2)
            if " ".join(str(now.get("name") or "").split()).casefold() != " ".join(w.name.split()).casefold():
                return False
        return True

    def _row_of(self, ref: Optional[int]):
        """For one of several alike, found on the last look as `ref`: a check to run right before the press. After a card
        (ROW_FRESH_S) the list may have changed: it must still be the same control in the same place. None otherwise."""
        from ...engine import refind

        look, t0 = self._looked, self._clock()
        c = look.control(ref) if look is not None and ref is not None else None
        if c is None or not refind.twins(c, look):
            return None

        async def there() -> bool:
            if self._clock() - t0 < ROW_FRESH_S:
                return True
            self._from = look
            if await self._row_in_place(ref):
                return True
            await self.observe()
            now = self._looked.control(self._now_is(ref) or -1)
            return now is not None and now.box == c.box
        return there

    async def _refind(self, fingerprint: dict):
        """The raw control matching a fingerprint on the current look (role, a close name, then its path), or None."""
        raws = list(self._raw.values())
        name = str((fingerprint or {}).get("name") or "")
        want = _stable(name)
        hit = fp_mod.find(fingerprint, raws)
        if hit is not None and want and fp_mod.name_score(want, _stable(str(hit[0].get("name") or ""))) >= NAME_MIN:
            return hit[0]
        # a row whose time or preview changed: the same kind of control with the same stable name, if only one has it
        kind = str((fingerprint or {}).get("kind") or (fingerprint or {}).get("role") or "")
        same = [r for r in raws if want and _stable(str(r.get("name") or "")) == want
                and (not kind or str(r.get("kind") or "") == kind)]
        return same[0] if len(same) == 1 else None

    def _ref_of(self, raw: dict, ref: int) -> int:
        for r, v in self._raw.items():
            if v is raw:
                return r
        return ref

    async def _drive_click_ref(self, command: Command, done) -> ActResult:
        c, raw, x, y, why = await self._drive_target(command.ref)
        if why:
            return done(False, reason=why)
        if "disabled" in c.state:
            return done(False, reason=errors.CONTROL_DISABLED)
        if c.secure:
            return done(False, reason=errors.SECURE_FIELD)
        send = self._sure_click(done, x, y, raw, row=self._row_of(c.ref))
        return await self._gate(command).run(command, c, self.scope.app, send)

    async def _cursor_reaches(self, P, rect, x, y, click, wait_s: float = FOCUS_WAIT_S, box=None, before=None):
        """After a click into a box: the focused element once the cursor is in that box, or in the editor it opened
        (_in_another_box says which). {} when focus can't be read or sits on no box we can place (as before: typing
        goes on). None when it stays in ANOTHER text box, after one more try (accessibility focus there, then `click`).
        A box may jump when it gets the cursor: one of `box`'s kind and name counts too, when the cursor wasn't there
        `before` the click."""
        def reached(f) -> bool:
            return _overlaps(f.get("rect"), rect) or bool(
                box and readback.same_box(f, box) and not _overlaps(f.get("rect"), (before or {}).get("rect")))

        loop = asyncio.get_running_loop()
        end = loop.time() + wait_s
        tried = opened = False
        while True:
            try:
                f = await asyncio.to_thread(P.focused) or {}
            except Exception:
                return {}
            if not f or not f.get("rect") or not rect or reached(f):
                return f
            if not _takes_text(f):
                return f  # a pane or a document holds focus: not a different box, so typing goes on as before
            if not self._in_another_box(f, rect, before):
                if opened:
                    return f
                opened = True  # its own editor, when the cursor is still there at the next read
                await self._sleep(0.08)
                continue
            opened = False
            if loop.time() < end:
                await self._sleep(0.08)
                continue
            if tried:
                return None
            tried = True
            try:
                there = await asyncio.to_thread(P.hold_at, x, y)  # the box itself; never a private field or Oculiz's own
                if there is not None:
                    await asyncio.to_thread(P.act_on, there, True)
            except Exception:
                pass
            await self._sleep(0.1)
            try:
                f = await asyncio.to_thread(P.focused) or {}
            except Exception:
                return {}
            if not f.get("rect") or reached(f):
                return f
            if not (await click()).ok:
                return None
            end = loop.time() + wait_s

    def _in_another_box(self, f: dict, rect, before) -> bool:
        """The text box `f` has the cursor, and it isn't at `rect`, where we clicked. Is it another box (bug 28)? Yes when
        the cursor was in it `before` the click, or it is a different box on the look; and when what had the cursor
        before can't be read, an edit is (as before) and a combo box can't be told. Else our click opened it: a search
        panel's or a popup's own editor, and the words belong there."""
        if any(_takes_text(c) and _same_focus(f, c) and not _overlaps(c.get("rect"), rect)
               for c in (getattr(self, "_raw", None) or {}).values()):
            return True
        if (before or {}).get("rect"):
            return _takes_text(before) and _same_focus(f, before)
        return f.get("kind") == "edit"

    async def _typed_in(self, P, box, held, text: str) -> tuple:
        """(are the words in, where the cursor is, the box to set when they aren't), after typing: readback.py.
        `held`: the box that had the cursor when the keys were sent. It is asked itself, wherever it or the cursor is
        now (a code box moves on by itself), then the box with the cursor (a page may put a new one in its place).
        `box`'s old place is read only when the cursor can't be. None when nothing says what it holds."""
        where, now = await asyncio.to_thread(readback.cursor, P, box, held)
        mine = await asyncio.to_thread(readback.value_on, P, held) if held is not None else None
        values = [mine, now.info.get("value") if where == readback.HERE else None]
        if held is None and where == readback.UNKNOWN and box:
            values.append(await _value_in(P, box["rect"]))
        values = [v for v in values if v is not None]
        seen = any(_has_words(v, text) for v in values) if values else None
        return seen, where, held if mine is not None else now if where == readback.HERE else None

    async def _holds(self, P, raw, held, text: str) -> tuple:
        """_typed_in, asked for up to HOLDS_WAIT_S."""
        waited = 0.0
        while True:
            await self._sleep(0.1)
            waited += 0.1
            got = await self._typed_in(P, raw, held, text)
            if got[0] or waited >= HOLDS_WAIT_S:
                return got

    def _note_readback(self, where: str, seen) -> None:
        try:  # where the cursor was and whether the words were there: codes only
            self.turn.tr.step("readback", {}, f"{where}:{'yes' if seen else 'no' if seen is False else 'unread'}")
        except Exception:
            pass

    async def _at(self, P, x: float, y: float) -> dict:
        try:
            return dict(await asyncio.to_thread(P.element_at, x, y, True) or {})
        except Exception:
            return {}

    async def _drive_type_ref(self, command: Command, done) -> ActResult:
        """type @N "text": click into the box (unless it already has the cursor), select what is in it (a one-line box
        only: the planner's type replaces), type on the keyboard, and read the words back where the box can be read."""
        c, raw, x, y, why = await self._drive_target(command.ref)
        if why:
            return done(False, reason=why)
        if c.secure or raw.get("password") or tiers_mod.never_name(c.name):
            return done(False, reason=errors.SECURE_FIELD)
        if "disabled" in c.state:
            return done(False, reason=errors.CONTROL_DISABLED)
        P = platform.get()
        pid = int(self.scope.window.get("pid") or 0)
        kind = str(raw.get("kind") or "")
        click = self._sure_click(done, x, y, raw, focus_only=True, row=self._row_of(c.ref))

        async def send() -> ActResult:
            try:
                f = await asyncio.to_thread(P.focused) or {}
            except Exception:
                f = {}
            before = f
            if not _overlaps(f.get("rect"), raw.get("rect")):
                r = await click()
                if not r.ok:
                    return r
                await self._sleep(TYPE_FOCUS_S)
                f = await self._cursor_reaches(P, raw.get("rect"), x, y, click, box=raw, before=before)
                if f is None:
                    # the cursor is in another box: typing now would put the words there (live, 23 Dec: the phone
                    # number went into "Customer name:"). Nothing is typed; the planner looks again.
                    return done(False, reason=FOCUS_ELSEWHERE)
            if f.get("password") or f.get("secure"):
                return done(False, reason=errors.SECURE_FIELD)
            if str(f.get("kind") or "") in _NOT_FOR_TEXT and not _SUM.fullmatch(command.text or ""):
                return done(False, reason=NO_CURSOR)  # the click didn't put a cursor anywhere: letters would be keys
            where, held = await asyncio.to_thread(readback.cursor, P, raw, Held(f) if _takes_text(f) else None)
            if where == readback.NO_BOX and held is None:
                return done(False, reason=errors.SECURE_FIELD)  # the cursor has gone to a private field since
            if where == readback.ELSEWHERE and self._in_another_box(held.info, raw.get("rect"), before):
                return done(False, reason=FOCUS_ELSEWHERE)  # it has moved on to another box since
            had = str(f.get("value") or c.value or "")
            if had.strip() and kind in ("edit", "combobox", "searchbox", "textbox", "") and not raw.get("page"):
                try:
                    await asyncio.to_thread(P.input, "browser", what="key", key="cmd+a", pid=pid)
                except Exception:
                    pass
            held = held if where == readback.HERE else None  # words in another box are never "in"
            ok = await type_text(P, command.text, pid)
            if not ok:
                return done(False, reason=errors.NOT_SUPPORTED)
            seen, where, at = await self._holds(P, raw, held, command.text)
            if not seen and where == readback.UNKNOWN \
                    and not self._is_target(await self._at(P, x, y), raw, None):
                await self._pointer_away(P)  # what the pointer brought down covers the old place
                seen, where, at = await self._holds(P, raw, held, command.text)
            self._note_readback(where, seen)
            if not seen and (where == readback.ELSEWHERE or seen is False and where == readback.NO_BOX):
                return done(False, reason=FOCUS_ELSEWHERE)  # the cursor has left the box: nothing is set anywhere
            if seen is not False or raw.get("page"):  # a page is never set whole: that replaces all that is in it
                return done(True, changed=seen or None)
            # the box can be read and the words aren't in it (live, 23 Dec: "ok" and Amazon's search box stayed empty):
            # its value is set through Accessibility, on the box itself, and read once more
            try:
                if at is not None:
                    await asyncio.to_thread(P.set_on, at, command.text)
                else:  # the cursor can't be read, only the box's place is known: only while the box is still there
                    hit = await self._at(P, x, y)
                    if (hit.get("password") or hit.get("secure")) or (hit and not _same_place(hit, raw)):
                        return done(False, reason=TEXT_NOT_THERE)
                    await asyncio.to_thread(P.perform, {"rect": list(raw["rect"])}, "set_value", command.text)
            except Unsure:
                pass  # no answer in time: what the box holds says it
            except Exception:
                return done(False, reason=TEXT_NOT_THERE)
            seen, where, _ = await self._holds(P, raw, held, command.text)
            self._note_readback(where, seen)
            return done(True, changed=True) if seen else done(False, reason=TEXT_NOT_THERE)

        return await self._gate(command).run(command, c, self.scope.app, send)

    async def _pointer_click_ref(self, command: Command, done) -> ActResult:
        """click @N with another button, more presses or held keys: at the middle of that control on a fresh look,
        with the same checks as a click_at (the control's own name is the label)."""
        if command.ref is None:
            return done(False, reason=errors.NO_SUCH_CONTROL)
        obs = await self.observe()
        ref = self._now_is(command.ref)
        c, raw = obs.control(ref), self._raw.get(ref)
        if c is None or raw is None or not raw.get("rect"):
            return done(False, reason=errors.NO_SUCH_CONTROL)
        if "disabled" in c.state:
            return done(False, reason=errors.CONTROL_DISABLED)
        if c.secure:
            return done(False, reason=errors.SECURE_FIELD)
        x, y, w, h = raw["rect"]
        cx, cy = x + w / 2, y + h / 2
        pid = int(self.scope.window.get("pid") or 0)
        if pid <= 0 or not self._front_is_this_app(pid) or not self._in_window(cx, cy):
            return done(False, reason=errors.OFF_WINDOW)
        cx, cy, why = await self._free_point(raw)
        if why:
            return done(False, reason=why)
        # a plain left click (the fallback above) goes by the shell's plain click op
        send = self._sure_click(done, cx, cy, raw, how=command if command.pointer() else None, row=self._row_of(ref))
        return await self._gate(command).run(command, c, self.scope.app, send)

    async def _drag(self, command: Command, done) -> ActResult:
        """Press on what is named at the first point, move, let go at the second. Both points inside the app in front;
        what it picks up is checked like a click_at; it never lets go on a secure field or a sensitive region."""
        pid = int(self.scope.window.get("pid") or 0)
        pts = (command.x, command.y, command.x2, command.y2)
        if any(v is None for v in pts) or pid <= 0 or not self._front_is_this_app(pid) \
                or not self._in_window(command.x, command.y) or not self._in_window(command.x2, command.y2):
            return done(False, reason=errors.OFF_WINDOW)
        first: list = []
        why = await self._ends_check(command, first)
        if why:
            return done(False, reason=why)
        # bug 109: a start nothing names (a canvas) is held to the planner's picture, as a click_at is; not where a
        # drag of Oculiz's own has changed that picture since (the next stroke of a drawing)
        as_seen = None if self._moved_here(command.x, command.y) else self._as_seen(command, first[0])
        # bug 128: and the place it is let go, whatever is read there (a folder can have moved up a row since). Both
        # before the button goes down: from then on the end may look different, and nothing is left half dragged
        end_seen = None if self._moved_here(command.x2, command.y2) else self._as_pictured(command.x2, command.y2, moving=True)
        drag = self._sender("drag", done, x=command.x, y=command.y, x2=command.x2, y2=command.y2,
                            mods=list(command.mods), pid=pid)

        async def ready() -> str:
            """Just before a press: nobody stopped it, and both ends are still what they were."""
            why = self._halted() or await self._ends_check(command, first)
            for same in (as_seen, end_seen):
                if not why and same is not None and not await asyncio.to_thread(same):
                    why = SCREEN_CHANGED
            return why or self._halted()

        async def send() -> ActResult:
            P = platform.get()
            self.signals.expect(command.x, command.y)
            try:
                try:  # the pointer on the start first: moving it there can bring something else under it (bug 22)
                    await asyncio.to_thread(P.input, "pointer", what="move", x=command.x, y=command.y, pid=pid)
                    self._left_at = (command.x, command.y)
                    await self._sleep(POINTER_SETTLE_S)
                except Exception:
                    pass  # a shell that can't move it alone: what is there now is still checked
                why = await ready() or await clear_selection(P)
                if not why:
                    r = await drag()  # the shell presses, moves and lets go in one operation
                    if r.ok:
                        self._drags = [*getattr(self, "_drags", []), (self._frame(), pts)][-DRAGS_KEPT:]
                    return r
            finally:
                self.signals.done_acting()
            if why == errors.OFF_WINDOW:
                await self._pointer_away(P)
            return done(False, reason=why)

        async def clear_selection(P) -> str:
            # Live, 19 Dec: "make the second paragraph italic" dragged across words that were already selected, and
            # Word moved them to the end of the paragraph. A drag that starts on selected text moves it; a click
            # there first clears the selection, so the drag selects. (To move text the AI cuts and pastes.)
            in_sel = getattr(P, "in_text_selection", None)
            try:
                hit = bool(in_sel and await asyncio.to_thread(in_sel, command.x, command.y))
            except Exception:
                hit = False
            if not hit:
                return ""
            now = await self._at(P, command.x, command.y)  # the control the words belong to
            if now.get("kind") in _ACTS and not now.get("editable"):
                return SELECTED_ACTS  # a link would open: the planner clears the selection itself, where that is safe
            r = await self._sender_click(done, command.x, command.y)()
            if not r.ok:
                return r.reason  # still selected: a drag would move the text
            await self._sleep(POINTER_SETTLE_S)
            return await ready()  # the click may have opened or moved something

        return await self._gate(command).run(command, None, self.scope.app, send)

    async def _ends_check(self, command: Command, first: list) -> str:
        """Both ends of a drag, each checked like a click_at, and (once `first` has what was there) still the same thing
        there. What can't be read, or has neither a name nor a kind to tell it by, doesn't stop it. "" or a code."""
        now = []
        for i, (x, y, label) in enumerate(((command.x, command.y, command.text or ""), (command.x2, command.y2, ""))):
            why = await self._point_check(x, y, label, need_name=not i)
            if why:
                return why
            hit = dict(getattr(self, "_hit", None) or {})
            now.append(hit)
            if not first or _same_thing(first[i], hit) or (not i and self._label_names(command, hit)):
                continue
            name = " ".join(str(hit.get("name") or "").split())[:60]
            if name or str(hit.get("kind") or "control") != "control":
                self.at_point = name or f"a {hit['kind']}"
                return errors.OFF_WINDOW
        first[:] = first or now
        return ""

    async def _hover(self, command: Command, done) -> ActResult:
        pid = int(self.scope.window.get("pid") or 0)
        if command.x is None or command.y is None or pid <= 0 or not self._front_is_this_app(pid) \
                or not self._in_window(command.x, command.y):
            return done(False, reason=errors.OFF_WINDOW)
        send = self._sender("move", done, x=command.x, y=command.y, pid=pid)
        return await self._gate(command).run(command, None, self.scope.app, send)

    async def _scroll(self, command: Command, done) -> ActResult:
        """A scroll at a point (Drive), or, in Drive mode, at the middle of the window. The wheel goes to what is under
        the pointer, so without Drive (Background never moves the pointer) it stays not_supported, as before (F216)."""
        pid = int(self.scope.window.get("pid") or 0)
        at = self.scroll_point(command)
        if at is None or (command.x is None and not getattr(self, "drive", False)):
            return done(False, reason=errors.NOT_SUPPORTED)
        x, y = at
        if pid <= 0 or not self._front_is_this_app(pid) or not self._in_window(x, y):
            return done(False, reason=errors.OFF_WINDOW)
        n = command.amount or SCROLL_NOTCHES
        dx = {"left": -n, "right": n}.get(command.direction, 0)
        dy = {"up": -n, "down": n}.get(command.direction, 0)
        send = self._sender("scroll", done, x=x, y=y, dx=dx, dy=dy, pid=pid)
        return await self._gate(command).run(command, None, self.scope.app, send)

    def scroll_point(self, command: Command):
        """Where a scroll lands on the screen: its own point, else the middle of the task's window (what the wheel, or
        the browser's page scroll, moves). The engine shows Oculiz's pointer here too, so what you see is where it
        scrolls. None with no window."""
        if command.x is not None and command.y is not None:
            return command.x, command.y
        r = self.scope.window.get("rect") or ()
        if len(r) != 4 or r[2] <= 0 or r[3] <= 0:
            return None
        return r[0] + r[2] / 2, r[1] + r[3] / 2

    def _front_is_this_app(self, pid: int) -> bool:
        """The task's app is in front, so keys and clicks land in it. Live, 17 Dec: when it isn't (a page opened in a
        browser Windows kept behind, Oculiz's own box still up), bring the task's own window forward first; only if
        that fails is the step refused."""
        return self._app_in_front(pid) or escalate.bring_forward(platform.get(), self.scope,
                                                                 lambda: self._app_in_front(pid))

    def _app_in_front(self, pid: int) -> bool:
        """The window in front is the task's own, or one its app opened; not another window the app already had."""
        try:
            front = platform.get().windows().front or {}
        except Exception:
            return False
        others = getattr(self.scope, "already_open", None) or ()
        return int(front.get("pid") or 0) == pid and int(front.get("hwnd") or 0) not in others

    def _task_in_front(self) -> bool:
        return self._app_in_front(int(self.scope.window.get("pid") or 0))

    async def _send_key(self, timing=None, **args) -> bool:
        """A key through the shell. It says no, with nothing sent, when the task's app isn't the active one: Oculiz's
        own card or box still has the keyboard after an answer (live, 23 Dec: Enter right after a hand-over). The
        task's window is then brought forward (escalate.bring_forward: seen in front, and no more waiting on a floating
        window that can't be put behind) and the key sent once more. `timing` (keys.Timing): the parts timed."""
        P = platform.get()
        t = time.monotonic()
        ok = await asyncio.to_thread(P.input, "browser", **args)
        if timing is not None:
            timing.add("send", t)
            timing.count("sends")
        if ok:
            return True
        t = time.monotonic()
        shown = await asyncio.to_thread(escalate.bring_forward, P, self.scope, self._task_in_front)
        if timing is not None:
            timing.add("raise", t)
            timing.count("raises")
        if not shown:
            return False
        t = time.monotonic()
        ok = bool(await asyncio.to_thread(P.input, "browser", **args))
        if timing is not None:
            timing.add("send", t)
            timing.count("sends")
        return ok

    async def _focused_now(self) -> Optional[dict]:
        """The element with keyboard focus: read once per key press (bug 12), else fresh each time."""
        if getattr(self, "_key_focus", _UNREAD) is not _UNREAD:
            return self._key_focus
        timing, t = getattr(self, "_timing", None), time.monotonic()
        try:
            f = await asyncio.to_thread(platform.get().focused)
        except Exception:
            f = None
        if timing is not None:
            timing.add("focus", t)
            timing.count("focus_reads")
            self._key_focus = f
        return f

    async def typing_in(self) -> Optional[dict]:
        """The box the keyboard is in now, read fresh (bug 86): {name, box (is it a text box), secure, page (its address,
        in a browser)}, or None when it can't be read or is Oculiz's own. Read only."""
        try:
            held = await asyncio.to_thread(platform.get().hold_focused)
        except Exception:
            return None
        f = held.info if held is not None else None
        if not f or "oculiz" in str(f.get("name") or "").lower():
            return None
        return {"name": str(f.get("name") or ""), "box": str(f.get("kind") or "") in ("edit", "combobox", "document"),
                "secure": bool(f.get("password") or f.get("secure")), "page": ""}

    async def _focus_name(self) -> str:
        """The focused field's name ("Prompt", "Type a message"): whether Enter there sends (keys.sends)."""
        from .. import keys as keys_mod

        return keys_mod.field_name(await self._focused_now())

    async def _focus_kind(self) -> str:
        from .. import keys as keys_mod

        f = await self._focused_now()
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
    async def _step(self, raw: dict, kind: str, value: Optional[str], done, confirmed: bool = False,
                    row=None) -> ActResult:
        px, py = await asyncio.to_thread(escalate.press_point, self.host, raw["rect"])
        self.signals.expect(px, py)  # where the ladder will press: the visible part of the control
        try:
            out = await escalate.run_step(self.turn, self.host, fp_mod.fingerprint(raw), kind,
                                          label=str(raw.get("name") or ""), value=value, user_asked=self.user_asked,
                                          profile=self.profile, ours=self._ours, confirmed=confirmed, still=row)
        finally:
            self.signals.done_acting()
        self.last_outcome = out
        if out.over:
            self.at_point = out.over  # what of its own app's is over it, for the planner (bug 110)
        ok, changed, reason = self.result_of(out)
        if ok and changed:
            self._ours = out.ours
        if reason == errors.NOTHING_CHANGED and self.hand_to_user:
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
        if r == "covered":
            return False, None, errors.OFF_WINDOW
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
        t0 = self._clock()
        deadline = t0 + min(WAIT_FOR_S, self.limits.step_seconds)
        needle = (text or "").strip().lower()
        last, still_since = None, t0
        while True:
            if self.stop_requested():
                return done(False, reason=errors.STOPPED)
            obs = await self.observe()
            seen = " ".join([obs.title, obs.data_text, *(c.name for c in obs.controls)]).lower()
            if needle and needle in seen:
                return done(True, changed=False)
            now = self._clock()
            if seen != last:
                last, still_since = seen, now
            # Live, 22 Dec: "Customer reviews" was worded otherwise on the page; the wait held the task 20 s with
            # the page long loaded. Once the window has stopped changing for WAIT_SETTLED_S, the words aren't coming:
            # back to the planner, which looks and finds another way.
            if now >= deadline or (now - t0 >= WAIT_SETTLED_S and now - still_since >= WAIT_SETTLED_S):
                return done(False, reason=errors.STEP_TIMEOUT)
            await self._sleep(WAIT_POLL_S)


_CHANGING = re.compile(r"\b\d{1,2}[:.]\d{2}(?:\s*[ap]\.?m\.?)?\b|\b(?:yesterday|today|just now|\d+\s*(?:min|h|hr|d)s?(?: ago)?)\b"
                       r"|\b\d[\d,.]*\b", re.I)


async def _value_in(P, rect):
    """The value of the box at `rect` now, or None when it can't be read."""
    try:
        return await asyncio.to_thread(P.value_of, {"rect": list(rect)})
    except Exception:
        return None


async def type_text(P, text: str, pid: int = 0) -> bool:
    """Type where the cursor is: real key presses (one line), else the shell's paste. Real keys leave the clipboard as
    it was: live, 22 Dec, the screenshot waiting there for WhatsApp was lost when a name was typed into the search,
    because the paste puts back only text. `pid`: the task's app, which the keys go to. Text with a line break, or a shell that couldn't type it, is pasted."""
    if text and "\n" not in text and "\r" not in text:
        try:
            if await asyncio.to_thread(P.input, "keys", text=text, pid=pid):
                return True
        except Exception:
            pass
    try:
        return bool(await asyncio.to_thread(P.input, "type", text=text))
    except Exception:
        return False


_CLOCK = re.compile(r"\b\d{1,2}[:.]\d{2}(?:\s*[ap]\.?m\.?)?\b|\b(?:yesterday|today|just now)\b", re.I)


def _stable(name: str) -> str:
    """A name without its parts that change by themselves (a chat row's time, an unread count, a review count), and
    without a chat row's message preview: what still names the same thing a moment later."""
    head = re.split(r"\s[:\u2022|]\s|\s{2,}", name or "", maxsplit=1)[0]
    t = _CLOCK.search(head)
    if t and head[:t.start()].strip():
        head = head[:t.start()]  # a chat or mail row: its title, then the time, then who wrote the last message
    return " ".join(_CHANGING.sub(" ", head).split()).lower()


def _takes_text(f) -> bool:
    return bool(f) and (f.get("kind") in readback.TEXT_KINDS or bool(f.get("editable")))


def _same_focus(a: dict, b: dict) -> bool:
    """Two reads of the box with the cursor are the same box: about the same place, or its kind and name. A small box
    over a big one isn't the big one."""
    if a.get("rect") and b.get("rect") and iou(a["rect"], b["rect"]) >= 0.5:
        return True
    p, q = (" ".join(str(d.get("name") or "").split()).casefold() for d in (a, b))
    return bool(p) and p == q and a.get("kind") == b.get("kind")


def _same_thing(before, now) -> bool:
    """Is what is at a point now what was there a moment before? The same place, or the same name (a row that moved a
    little). A bar over a page overlaps what is under it, so overlapping isn't enough. True when it can't be told."""
    if not before or not before.get("rect") or not now.get("rect"):
        return True
    if all(abs(p - q) <= 4 for p, q in zip(before["rect"], now["rect"])):
        return True
    a, b = _stable(str(before.get("name") or "")), _stable(str(now.get("name") or ""))
    return bool(a and b) and (a == b or a in b or b in a or fp_mod.name_score(a, b) >= NAME_MIN)


def _same_control(now, want) -> bool:
    """What is at another point of `want` is `want` itself (its kind, its place, its name), or a plain cell of that row.
    Stricter than _same_place: a link or a checkbox inside a row has its own action, and a bar can overlap anything."""
    if not now or not want or not now.get("rect") or not want.get("rect"):
        return False
    (x, y, w, h), (wx, wy, ww, wh) = now["rect"], want["rect"]
    if now.get("kind") == "dataitem" and want.get("kind") == "listitem":
        return x >= wx - 4 and y >= wy - 4 and x + w <= wx + ww + 4 and y + h <= wy + wh + 4
    a, b = _stable(str(now.get("name") or "")), _stable(str(want.get("name") or ""))
    return now.get("kind") == want.get("kind") and a == b \
        and all(abs(p - q) <= 4 for p, q in zip(now["rect"], want["rect"]))


def _covers(hit, raw) -> bool:
    """What is at a control's middle is clearly another control over it, not the control, a part of it or what holds it
    (bug 104): it holds nothing itself, has another name, reaches outside the control and isn't in its place. Anything
    less clear (no name, no kind, inside it, a renamed control in the same place) isn't."""
    if not hit or not raw or not hit.get("rect") or not raw.get("rect"):
        return False
    kind, (x, y, w, h), (rx, ry, rw, rh) = hit.get("kind"), hit["rect"], raw["rect"]
    if kind not in _HOLDS_NOTHING or (kind == "edit" and h >= PAGE_TALL) \
            or raw.get("kind") not in _HOLDS_NOTHING | _SAME_ALL_OVER | {"combobox"}:
        return False
    a, b = _stable(str(hit.get("name") or "")), _stable(str(raw.get("name") or ""))
    if not a or not b or a in b or b in a or fp_mod.name_score(a, b) >= NAME_MIN:
        return False
    inside = x >= rx - 4 and y >= ry - 4 and x + w <= rx + rw + 4 and y + h <= ry + rh + 4
    return not inside and iou(hit["rect"], raw["rect"]) < 0.5


def _same_place(hit, raw: dict) -> bool:
    """What is at the control's old point now is still that control: nothing readable there (a canvas: the AI saw it),
    the same place, or a name that agrees once the parts that change on their own are left out."""
    if not hit:
        return True
    if _overlaps(hit.get("rect"), raw.get("rect")):
        return not _covers(hit, raw)
    a, b = _stable(str(hit.get("name") or "")), _stable(str(raw.get("name") or ""))
    if not a or not b:
        return not a  # a nameless thing at the point (an image inside a link) can be the control; a named other isn't
    return a == b or a in b or b in a or fp_mod.name_score(a, b) >= NAME_MIN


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

