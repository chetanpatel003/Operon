"""Stop everything: Esc twice within one second, or the user taking over the mouse or keyboard.

Once stopped, it stays stopped for that task. Stopping releases anything Oculiz holds down (the driver's
`release_all()` when it has one; Autopilot's drivers press keys atomically, so there is usually nothing held) and
cancels the task's turn, so a card that is up closes as cancelled.

Input takeover stops the engine in every mode, Background included (decision: the safest reading; Background only
means Oculiz doesn't move the pointer). Oculiz's own synthetic input never counts: the shell tags it and drops it
before it reaches the watch.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

ESC_WINDOW_S = 1.0
TAKEOVER_KINDS = ("click", "key_pressed", "mouse_moved")


class KillSwitch:
    def __init__(self, *, window_s: float = ESC_WINDOW_S, clock: Callable[[], float] = time.monotonic,
                 release: Optional[Callable[[], object]] = None, cancel: Optional[threading.Event] = None) -> None:
        self.window_s = window_s
        self._clock = clock
        self._release = release
        self._cancel = cancel
        self._last_esc: Optional[float] = None
        self._stopped = threading.Event()
        self.reason = ""
        self.released = 0

    def on_escape(self, at: Optional[float] = None) -> bool:
        """One Esc press. True when it was the second within the window (everything stops)."""
        t = self._clock() if at is None else at
        if self._last_esc is not None and 0 <= t - self._last_esc <= self.window_s:
            self.trigger("escape_twice")
            return True
        self._last_esc = t
        return False

    def on_input(self, kind: str, key: str = "") -> bool:
        """A watch event from the user (never Oculiz's own). Esc goes to on_escape; anything else is a takeover."""
        if kind == "key_pressed" and key.lower() in ("escape", "esc"):
            return self.on_escape()
        if kind in TAKEOVER_KINDS:
            self.trigger(f"takeover:{kind}")
            return True
        return False

    def trigger(self, reason: str) -> None:
        if self._stopped.is_set():
            return
        self.reason = reason
        self._stopped.set()
        if self._cancel is not None:
            self._cancel.set()
        self.release()

    def release(self) -> None:
        if self._release is None:
            return
        try:
            self._release()
            self.released += 1
        except Exception:
            pass

    def stopped(self) -> bool:
        return self._stopped.is_set()
