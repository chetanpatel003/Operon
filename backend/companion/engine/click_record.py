"""What really happened to each click, for the engine's trace: codes and numbers only, never a name, a title, an address
or a place on the screen. It changes nothing Oculiz does; it is there to show why a click was lost (26 Dec: a click
"ok" in the trace did nothing on the screen, and nothing said where it went).

sent      where macOS took the press down and up (`task`: the task's window; `task_app`: another window of its app, a
          menu say; `oculiz`; `other`), who had the keyboard before and after, whether Oculiz's overlay was letting
          clicks through, which of the shell's two ways it went, and how long since the user last clicked on Oculiz.
          `hush_ms`: from asking the overlay to let clicks through to the press. This record's own question is part of
          it (up to 60 ms), so a click that used to be lost may land while this is on: with `through_before` false (the
          overlay was set to catch clicks when asked) that is a sign of the overlay, not a repair. `hushed_already`: it
          was still asked to from the pointer's move there. null: not known. From the shell (src-tauri/src/companion_mac.rs, `receipt`).
reaction  when the window's title or the app's set of windows first changed after the press, which of the two, and when
          they went quiet. `before`: they were changing before the press already. From the window list alone, on a
          thread of its own: it doesn't share the Accessibility reader the click needs. A change inside a page that
          keeps its title isn't seen here; the next `look`'s `same` says whether that look differs from the last one."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

from .. import platform

log = logging.getLogger(__name__)

EVERY_S = 0.1
WATCH_S = 3.0      # after the press
GIVE_UP_S = 20.0   # no press came (a card, a refusal): the watch ends


def _whose(at, own: int, pid: int, hwnd: int) -> Optional[str]:
    try:
        p, w = int(at[0]), int(at[1])
    except (TypeError, ValueError, IndexError):
        return None
    if not p:
        return "nobody"  # the event was seen, with no app named for it (None: no such event was seen)
    if own and p == own:
        return "oculiz"
    if pid and p == pid:
        return "task" if hwnd and w == hwnd else "task_app"
    return "other"


def landed(told: dict) -> Optional[str]:
    """Whose window took the press: by its down, else (live, 27 Dec: a first click's down named nobody) by its up."""
    return next((told[k] for k in ("down", "up") if told.get(k) not in (None, "nobody")), None)


def codes(receipt: dict, window: dict) -> dict:
    """The shell's receipt as the trace keeps it: whose window, never which."""
    pid, hwnd = int(window.get("pid") or 0), int(window.get("hwnd") or 0)
    own = int(receipt.get("own") or 0)

    def keys(when: str) -> Optional[str]:
        mine, front = receipt.get(f"keys_{when}"), int(receipt.get(f"front_{when}") or 0)
        if mine is None:
            return None
        return "oculiz" if mine else "task_app" if pid and front == pid else "other"

    flag = lambda k: receipt[k] if isinstance(receipt.get(k), bool) else None  # noqa: E731
    ms = lambda k: int(receipt[k]) if type(receipt.get(k)) in (int, float) else None  # noqa: E731
    return {"route": "pointer" if receipt.get("route") == "pointer" else "click",
            "down": _whose(receipt.get("down"), own, pid, hwnd), "up": _whose(receipt.get("up"), own, pid, hwnd),
            "keys_before": keys("before"), "keys_after": keys("after"), "through": flag("through"),
            "own_click_ms": ms("own_click_ms"), "hush_ms": ms("hush_ms"),
            "through_before": flag("through_before"), "hushed_already": flag("hushed_already")}


class ClickRecord:
    """One action's record: made just before it, `sent()` when it is over. Never raises, never waits."""

    def __init__(self, window: dict, event: Callable[..., object]) -> None:
        self._window, self._event = dict(window or {}), event
        self._pid = int(self._window.get("pid") or 0)
        self._screen = platform.get()  # the one the click goes to, whatever is asked for later (bug 164)
        self._over, self._lock = threading.Event(), threading.Lock()
        self._pressed: Optional[float] = None
        self.landed: Optional[str] = None  # whose window took the press; None: not known (watch.py)
        self._seen: list = []  # (when, titles by window) each time it differs from the one before
        self._thread: Optional[threading.Thread] = None

    def start(self) -> "ClickRecord":
        self._take()  # one left from an earlier click isn't this one's
        if self._pid and self._read() is not None:
            self._thread = threading.Thread(target=self._run, name="oculiz-click-record", daemon=True)
            self._thread.start()
        return self

    def sent(self, waited: bool = False) -> None:
        """`waited`: the target was ringed for a moment before the press (Engine._waits), kept to compare the two."""
        got = self._take()
        if not got:
            self._over.set()  # no click was sent
            return
        try:
            told = codes(got, self._window)
            self.landed = landed(told)
            self._event("sent", **told, waited=bool(waited))
        except Exception:
            log.exception("a click's record couldn't be written")
        self._pressed = float(got.get("at") or time.monotonic())

    @property
    def signed(self) -> bool:
        """The window's title or the app's windows changed after the press, and weren't changing before it."""
        at, seen = self._pressed, list(self._seen)
        return at is not None and len(seen) > 1 and seen[-1][0] > at and sum(t <= at for t, _ in seen) == 1

    def end(self) -> None:
        """The next action begins, or the task is over."""
        self._over.set()

    def _take(self) -> Optional[dict]:
        try:
            got = self._screen.click_receipt()
        except Exception:
            return None
        return got if isinstance(got, dict) else None

    def _read(self) -> Optional[dict]:
        try:
            return self._screen.windows_of(self._pid)
        except Exception:
            return None

    def _run(self) -> None:
        try:
            t0 = time.monotonic()
            while not self._over.is_set():
                now, wins = time.monotonic(), self._read()
                if wins is not None and (not self._seen or wins != self._seen[-1][1]):
                    self._seen.append((now, wins))
                if now - (self._pressed or t0) >= (WATCH_S if self._pressed else GIVE_UP_S):
                    break
                self._over.wait(EVERY_S)
            if self._pressed is not None:
                self._event("reaction", **self._reaction(time.monotonic()))
        except Exception:
            log.exception("watching what a click did failed")

    def _reaction(self, now: float) -> dict:
        at = self._pressed or now
        was = [s for s in self._seen if s[0] <= at]
        changes = [(t, wins, self._seen[i][1]) for i, (t, wins) in enumerate(self._seen[1:]) if t > at]
        out: dict = {"before": len(was) > 1, "changes": len(changes), "watched_ms": int((now - at) * 1000)}
        if len(was) > 1:  # what changed last before the press: its own page, or Oculiz's pointer on the target
            out.update(before_ms=int((at - was[-1][0]) * 1000),
                       before_kind="windows" if was[-1][1].keys() != was[-2][1].keys() else "title")
        if changes:
            t, wins, last = changes[0]
            out.update(first_ms=int((t - at) * 1000), kind="windows" if wins.keys() != last.keys() else "title",
                       quiet_ms=int((changes[-1][0] - at) * 1000))
        return out
