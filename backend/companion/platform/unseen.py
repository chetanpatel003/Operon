"""Every picture Oculiz takes of the screen is of the user's screen, without what Oculiz drew on it (bug 151).

The overlay (pointer, ring, answer card) is an ordinary window to the user's own screenshots, so it is left out only
while Oculiz takes a picture. The companion page asked for that once, at the start of a turn; the shell forgets it after
12 s, so in a longer task the drawings stood in the planner's pictures, and the look before a click saw a "changed"
screen. The backend now asks the shell around each picture. With no shell (from source, tests) there is no overlay.

When it can't be done, the picture says so (Shot.drawn_on, drawn_on()): it may hold our own drawings."""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager

from .base import NoShell

WAIT_S = 0.15  # at most, for the windows to be out of view of a capture; asked TRIES times
TRIES = 2
STEP_S = 0.01
MARK = "oculiz_drawn_on"

log = logging.getLogger(__name__)


def mark(img, clean: bool):
    """A small picture (PIL) that may hold our own drawings carries that with it."""
    if img is not None and not clean:
        img.info[MARK] = True
    return img


def drawn_on(img) -> bool:
    return bool((getattr(img, "info", None) or {}).get(MARK))


class Unseen:
    """`with unseen() as clean:` around a capture. `gone`: whether the windows are out of view now (None: the platform
    can't tell, so the shell's word is taken)."""

    def __init__(self, shell, gone=None) -> None:
        self.shell, self.gone = shell, gone
        self._lock, self._users, self._asked = threading.Lock(), 0, False

    @contextmanager
    def __call__(self):
        with self._lock:  # a second picture meanwhile waits until they are out of view, and then keeps them so
            self._users += 1
            clean = any(self._hide() for _ in range(TRIES))
        if not clean:
            log.warning("Oculiz's own windows may be in this picture")
        try:
            yield clean
        finally:
            with self._lock:
                self._users -= 1
                if not self._users and self._asked:
                    self._asked = False
                    self._ask(False)

    def _ask(self, hidden: bool) -> bool | None:
        """Asked again for each picture: the shell forgets after 12 s. None: there is no shell."""
        if self.shell is None:
            return None
        try:
            return bool(self.shell.request("capture", hidden=hidden).get("ok"))
        except NoShell:
            return None
        except Exception:
            return False

    def _hide(self) -> bool:
        done = self._ask(True)
        self._asked = self._asked or done is not None  # a "no" may still have done some of it: it is taken back too
        if self.gone is None:
            return done is not False
        end = time.monotonic() + WAIT_S
        while True:
            try:
                if self.gone():
                    return True
            except Exception:
                return done is not False
            if done is None or time.monotonic() >= end:
                return False
            time.sleep(STEP_S)
