"""A window that the task's own last press brings up after the turn has stopped is still the task's (bug 148). Live,
25 Dec (eng-4f650a4a2e): "New Chat" was pressed, the user clicked, and the turn ended 1 ms after the press was logged:
too soon for its panel to be in the list of windows the task keeps for "continue".

For SETTLE_S after that press the app's windows are read on a thread of its own: the stop, the spoken line and the next
turn wait for nothing. A window that comes up then is the task's only when it is a panel (smaller than the app's own
windows): one of full size may be a document the user opened. A click of the user's after the stop ends it: what comes
up from then on may be theirs. Read only: nothing is clicked, raised or kept on disk."""

from __future__ import annotations

import logging
import threading
import time

from .. import platform
from ..autopilot.desktop.look import MAIN_SIZED, _area

log = logging.getLogger(__name__)

SETTLE_S = 1.5  # after the last press: a panel is up well within it (Oculiz's own check of a press waits as long)
EVERY_S = 0.1


class LateWindows:
    def __init__(self, task, driver, pressed_at: float) -> None:
        w = driver.scope.window
        self._task, self._pid, self._area = task, int(w.get("pid") or 0), _area(w)
        self._known = set(driver.scope.already_open) | {int(w.get("hwnd") or 0)}
        self._until = pressed_at + SETTLE_S
        self._watch = getattr(getattr(driver, "host", None), "watch", None)
        self._over = threading.Event()
        self._screen = platform.get()  # the one the task worked on, whatever is asked for later (bug 164)
        self._thread = threading.Thread(target=self._run, name="oculiz-late-windows", daemon=True)

    def start(self) -> "LateWindows":
        self._thread.start()
        return self

    def look(self) -> None:
        """One read; the next turn asks for it before it decides whose the open windows are."""
        if self._over.is_set() or time.monotonic() > self._until:
            return
        try:
            stack = self._screen.windows().stack
        except Exception:
            return
        got = {(self._pid, int(w.get("hwnd") or 0)) for w in stack
               if int(w.get("pid") or 0) == self._pid and w.get("hwnd") and int(w["hwnd"]) not in self._known
               and _area(w) < MAIN_SIZED * self._area}
        if got - self._task.opened_windows:
            self._task.opened_windows = self._task.opened_windows | got

    def _on_event(self, ev: dict) -> None:
        if (ev or {}).get("kind") == "click":
            self.look()  # what is up already came before it
            self._over.set()

    def _run(self) -> None:
        stop = None
        try:
            if callable(self._watch):
                stop = self._watch(("click",), self._on_event)
        except Exception:
            pass  # no word of the user's clicks: the time and the size still hold
        try:
            while not self._over.is_set() and time.monotonic() <= self._until:
                self.look()
                self._over.wait(EVERY_S)
        except Exception:
            log.exception("looking for the task's late windows failed")
        finally:
            self._over.set()
            if callable(stop):
                try:
                    stop()
                except Exception:
                    pass
