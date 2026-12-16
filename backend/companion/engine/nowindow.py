"""G1: the engine with no usable window in front (nothing in front, Oculiz's own window, or a window that can't be read).

Only commands that act on the screen need a window. Everything else still runs: instant commands that need no screen,
the planner (text only, told no window is in front), answers, asks, opening a site or an app, and play. A screen
command then gets one line asking to bring the window forward. The request is never refused up front.

NoWindow is a Driver with an empty look and no hands: observe() gives no controls, act() refuses. The engine never
sends it a screen command (it says the line instead), and opens sites and apps through its opener (act() and the gate),
not through a driver.
"""

from __future__ import annotations

import time
from typing import Optional

from ..autopilot import errors
from ..autopilot.types import ActResult, Command, Control, Lane, Observation

NO_WINDOW_LINE = "Nothing I can work in is in front. Click into the app or page you want, then ask me again."
OWN_WINDOW_LINE = ("Oculiz's own window is in front. Click into the app or page you want me to work in, then ask me "
                   "again.")


class NoWindow:
    no_window = True
    lane = Lane.DESKTOP

    def __init__(self, turn=None, why: str = "none", line: str = "") -> None:
        self.turn = turn
        self.why = why  # none | own | unreadable
        self.line = line or (OWN_WINDOW_LINE if why == "own" else NO_WINDOW_LINE)
        self.closed = False

    async def observe(self) -> Observation:
        return Observation(lane=Lane.DESKTOP, controls=(), data_text="", title="", where="", window_id=None,
                           ts=time.time())

    async def act(self, command: Command) -> ActResult:
        return ActResult(False, reason=errors.NOT_SUPPORTED)

    async def find(self, fingerprint: dict) -> Optional[Control]:
        return None

    def pause_requested(self) -> bool:
        return False

    def stop_requested(self) -> bool:
        cancel = getattr(self.turn, "cancel", None)
        return bool(cancel is not None and cancel.is_set())

    async def close(self) -> None:
        self.closed = True
