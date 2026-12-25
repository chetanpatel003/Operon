"""Pause and stop for the desktop driver (docs/ui-executor-design.md, "Limits and control").

Stop: Esc (the shell's Esc -> the overlay's oc:escape -> POST /api/companion/stop, which sets the turn's cancel
event), the driving bar's Stop, or "stop" (the loop calls stop()). Once stopped, it stays stopped.

Pause: the user uses the computer while Oculiz drives.
  - a click or a key press from the shell's watch (Rust drops Oculiz's own input, tagged OCULIZ_INJECTED; a click
    at the point Oculiz itself just clicked is ignored as well, in case one ever comes through);
  - the mouse moved away from where Oculiz left it: the cursor is read every POLL_S seconds and compared with the
    point Oculiz left it at (its own click's point, or where it was when driving started or carried on). While
    Oculiz itself is acting (expect()/done_acting()), the cursor is Oculiz's and isn't compared.
Only carry_on() (the bar's "Carry on", or the user saying it) ends a pause.

Not a takeover: answering one of Oculiz's own cards. While a card waits (act.CONFIRMS), and for CARD_GRACE_S after it
is answered, the mouse, clicks and keys are the user answering Oculiz; the point Oculiz left the cursor at is taken
again where it is then. Live, 19 Dec: "open wikipedia page of doom" asked "Doctor Doom or Avengers: Doomsday?", the user
moved the mouse to the card and clicked Doctor Doom, and the task stopped (takeover:mouse) instead of opening it.

pause_requested() and stop_requested() are plain flag reads (the Driver protocol); the polling runs on a thread,
and tick() does one poll by hand (tests).
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

POLL_S = 0.25            # how often the cursor is read while driving
MOVE_TOLERANCE = 6       # logical points the cursor may drift (a touchpad's jitter) before it counts as the user's
# Freefall parity: Settings → Engine → Pointer tolerance "Assistive" (a head pointer, an eye tracker, a gamepad or a
# shaky hand): drift this far is not taking over; a deliberate move past it, a click or a key still is. Only a click
# on its Settings row sets it (settings_only route); not in settings._DEFAULTS, so the generic save drops it.
TOLERANCE_KEY = "engine_pointer_tolerance"
TOLERANCES = ("normal", "assistive")
ASSISTIVE_TOLERANCE = 80


def move_tolerance() -> float:
    try:
        from .... import settings

        return ASSISTIVE_TOLERANCE if settings.load().get(TOLERANCE_KEY) == "assistive" else MOVE_TOLERANCE
    except Exception:
        return MOVE_TOLERANCE
CARD_GRACE_S = 1.5       # after a card is answered: the click that answered it, and the hand moving back, are not a takeover
OWN_CLICK_S = 1.0        # a click event this soon after Oculiz's own click, at that point, is Oculiz's
WATCH_KINDS = ("click", "key_pressed")


class Signals:
    def __init__(self, cursor: Callable[[], tuple], cancel: Optional[threading.Event] = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._cursor = cursor
        self._cancel = cancel
        self._clock = clock
        self._stopped = False
        self._paused = False
        self.why = ""                       # what paused it: mouse, click or key (codes only, for the trace)
        self.last_event: Optional[dict] = None  # the event that paused it (kind and point; never which key)
        self.watching = False               # the shell tells us of the user's clicks and keys
        self.user_at: dict = {}             # "click" / "key" -> when the user last did it (not on Oculiz's own card)
        self.card_event_at = -1e9          # the user's last click or key while a card held the watch (bug 114)
        self._ref: Optional[tuple] = None  # where Oculiz left the cursor
        self._acting = 0
        self._own_click: Optional[tuple] = None  # (x, y, at)
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._halt = threading.Event()
        self._unwatch: Optional[Callable[[], None]] = None
        self.move_tol = move_tolerance()  # read once, when driving starts

    # -- the checks (Driver protocol) ------------------------------------------------------------------------------
    def stop_requested(self) -> bool:
        return self._stopped or bool(self._cancel is not None and self._cancel.is_set())

    def pause_requested(self) -> bool:
        return self._paused

    # -- the user ----------------------------------------------------------------------------------------------------
    def stop(self) -> None:
        self._stopped = True

    def pause(self, why: str = "user") -> None:
        with self._lock:
            if not self._paused:
                self._paused, self.why = True, why

    def carry_on(self) -> None:
        with self._lock:
            self._paused, self.why = False, ""
            self._ref = self._read()

    # -- Oculiz's own input ---------------------------------------------------------------------------------------
    def expect(self, x: Optional[float] = None, y: Optional[float] = None) -> None:
        """Oculiz is about to act (and may click at x, y): the cursor is Oculiz's until done_acting()."""
        with self._lock:
            self._acting += 1
            if x is not None and y is not None:
                self._own_click = (float(x), float(y), self._clock())

    def click_at(self, x: float, y: float) -> None:
        """The click Oculiz is about to make goes here instead of where expect() said."""
        with self._lock:
            self._own_click = (float(x), float(y), self._clock())

    def done_acting(self) -> None:
        with self._lock:
            self._acting = max(0, self._acting - 1)
            if not self._acting:
                self._ref = self._read()  # where Oculiz left it

    def on_event(self, ev: dict) -> None:
        kind = (ev or {}).get("kind")
        if _card_up():
            if kind in WATCH_KINDS:
                self.card_event_at = time.monotonic()
            return  # the user answering Oculiz's card (a click on it, Enter, Esc), not taking over
        self.last_event = {k: (ev or {}).get(k) for k in ("kind", "x", "y")}  # for the trace: never which key
        if kind == "click":
            oc = self._own_click
            if oc is not None and self._clock() - oc[2] <= OWN_CLICK_S \
                    and abs(float(ev.get("x", 1e9)) - oc[0]) <= MOVE_TOLERANCE \
                    and abs(float(ev.get("y", 1e9)) - oc[1]) <= MOVE_TOLERANCE:
                return
            self.user_at["click"] = self._clock()
            self.pause("click")
        elif kind == "key_pressed":
            self.user_at["key"] = self._clock()
            self.pause("key")

    # -- the cursor ----------------------------------------------------------------------------------------------------
    def _read(self) -> Optional[tuple]:
        try:
            x, y = self._cursor()
            return float(x), float(y)
        except Exception:
            return None

    def tick(self) -> None:
        """One poll: the mouse moved away from where Oculiz left it -> pause."""
        with self._lock:
            if self._acting or self._paused:
                return
            now = self._read()
            if now is None:
                return
            if self._ref is None or _card_up():
                self._ref = now  # a card is up (or was just answered): where the user's hand is now is the new point
                return
            if abs(now[0] - self._ref[0]) > self.move_tol or abs(now[1] - self._ref[1]) > self.move_tol:
                self._paused, self.why = True, "mouse"
                self.last_event = {"kind": "mouse", "from": list(self._ref), "to": list(now)}

    def start(self, watch=None, poll: bool = True) -> None:
        """Start watching: the shell's clicks and keys through `watch(kinds, callback)` (the host's), and the cursor
        on a thread every POLL_S seconds."""
        self._ref = self._read()
        if watch is not None:
            try:
                self._unwatch = watch(WATCH_KINDS, self.on_event)
                self.watching = self._unwatch is not None
            except Exception:
                self._unwatch = None
        if poll and self._thread is None:
            def run() -> None:
                while not self._halt.wait(POLL_S):
                    self.tick()

            self._thread = threading.Thread(target=run, name="oculiz-driving-pause", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._halt.set()
        if self._unwatch is not None:
            try:
                self._unwatch()
            except Exception:
                pass
            self._unwatch = None
        t, self._thread = self._thread, None
        if t is not None and t is not threading.current_thread():
            t.join(timeout=1.0)


def _card_up() -> bool:
    try:
        from ... import act

        return act.CONFIRMS.up(CARD_GRACE_S)
    except Exception:
        return False
