"""The "Oculiz is driving" bar for the desktop lane, on the companion overlay (frontend/driving-bar.js).

Events on the turn's stream, one type, "driving" (codes and words written here, never screen text):

    {"type": "driving", "state": "on",      "id", "app", "text"}   driving: Stop
    {"type": "driving", "state": "paused",  "id", "app", "text"}   the user is using the computer: Carry on, Stop
    {"type": "driving", "state": "handoff", "id", "screen", "label", "text"}   a step handed to Guide (handoff.py)
    {"type": "driving", "state": "off",     "id"}                  gone (stopped, finished or closed)

The bar's buttons answer over the existing card route (POST /api/companion/input_result with the bar's id): a
pending act.CONFIRMS entry that takes only "stop" and "carry_on". Esc needs nothing here: the shell's Esc stops the
turn (oc:escape -> /api/companion/stop -> turn.cancel), which the driver reads as stop_requested().

The bar follows the driver: a background task reads pause_requested() and stop_requested() every FOLLOW_S and
says when they change.
"""

from __future__ import annotations

import asyncio
from typing import Optional

from ... import act as act_mod

ANSWERS = ("stop", "carry_on")
FOLLOW_S = 0.2
TEXT = {
    "on": "Oculiz is driving {app}. Press Esc or Stop to stop it.",
    "paused": "Paused while you use the computer.",
}


class DrivingBar:
    def __init__(self, turn, driver, app: str = "") -> None:
        self.turn = turn
        self.driver = driver
        self.app = str(app or driver.scope.app or "the app")[:60]
        self.id = ""
        self.state = ""
        self._fut: Optional[asyncio.Future] = None
        self._task: Optional[asyncio.Task] = None

    def _emit(self, state: str, **more) -> None:
        self.state = state
        ev = {"type": "driving", "state": state, "id": self.id, **more}
        if state in TEXT:
            ev.update(app=self.app, text=TEXT[state].format(app=self.app))
        self.turn.emit(ev)

    def _open(self) -> None:
        self.id, self._fut = act_mod.CONFIRMS.open(ANSWERS, status=True)  # never holds the takeover watch

    async def show(self) -> None:
        if self._task is not None:
            return
        self._open()
        self._emit("paused" if self.driver.pause_requested() else "on")
        self._task = asyncio.create_task(self._follow())

    async def _follow(self) -> None:
        try:
            while True:
                if self._fut is not None and self._fut.done():
                    answer = self._fut.result()
                    act_mod.CONFIRMS.close(self.id)
                    if answer == "stop":
                        self.driver.stop()
                        self._emit("off", reason="stopped")
                        return
                    self.driver.carry_on()  # carry_on
                    self._open()
                    self._emit("on")
                if self.driver.stop_requested():
                    self._emit("off", reason="stopped")
                    return
                want = "paused" if self.driver.pause_requested() else "on"
                if self.state in ("on", "paused") and want != self.state:
                    self._emit(want)
                waits = [self._fut] if self._fut is not None and not self._fut.done() else []
                if waits:
                    await asyncio.wait(waits, timeout=FOLLOW_S)
                else:
                    await asyncio.sleep(FOLLOW_S)
        finally:
            act_mod.CONFIRMS.close(self.id)

    def handoff(self, screen, label: str, text: str) -> None:
        """Ring a step on screen for the user (handoff.py); the bar stays."""
        self.turn.emit({"type": "driving", "state": "handoff", "id": self.id, "screen": list(screen or []),
                        "label": str(label or "")[:80], "text": text})

    async def hide(self) -> None:
        t, self._task = self._task, None
        if t is not None:
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        if self.state and self.state != "off":
            self._emit("off", reason="closed")
        act_mod.CONFIRMS.close(self.id)
