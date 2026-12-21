"""F102: a Files turn's clock, and the progress feed of a long read.

Clock: the turn's time limit counts the model calls, the commands and the changes, never the time a card waits for
the user (act.CONFIRMS.waited()). Each command also gets its own limit; a read's walk is given a deadline
(time.monotonic()) that is the sooner of the two.

Feed: a read that runs longer than `after` seconds shows the progress card (F84: title, a status line, Stop), and
the lines its steps report (one per folder counted) appear on it one by one. Lines that come before then are shown
all at once when the card appears. Its callbacks may be called from the walk's thread."""

from __future__ import annotations

import threading
import time
import uuid

LINES_MAX = 40  # lines sent (the card keeps the newest 12 in view)


class Clock:
    def __init__(self, turn_s: float, command_s: float, stream_after_s: float, search_s: float | None = None):
        from .. import act as act_mod

        self._confirms = act_mod.CONFIRMS
        self.turn_s, self.command_s, self.stream_after_s = turn_s, command_s, stream_after_s
        self.search_s = search_s if search_s is not None else command_s  # a name search may take this long
        self.credit_s = 0.0  # time spent in searches: like a card's wait, it isn't the turn's time
        self.t0 = time.monotonic()
        self.w0 = self._confirms.waited()

    def used(self) -> float:
        """Seconds of work so far: wall time less the time cards waited for an answer."""
        return time.monotonic() - self.t0 - (self._confirms.waited() - self.w0) - self.credit_s

    def left(self) -> float:
        return self.turn_s - self.used()

    def over(self) -> bool:
        return self.left() <= 0

    def search_deadline(self) -> float:
        """time.monotonic() by which a search starting now must end: its own limit, not the turn's time left."""
        return time.monotonic() + self.search_s

    def credit(self, seconds: float) -> None:
        """Give back time a search used, so a long search doesn't leave the turn out of time for its answer."""
        self.credit_s += max(0.0, seconds)

    def command_deadline(self) -> float:
        """time.monotonic() by which the command starting now must end."""
        return time.monotonic() + max(0.0, min(self.command_s, self.left()))


class Feed:
    def __init__(self, emit, title: str, after: float):
        self.emit, self.title, self.after = emit, title, after
        self.t0 = time.monotonic()
        self.id = uuid.uuid4().hex[:8]
        self.lines: list[str] = []
        self.step = "Counting…"
        self.shown = False
        self._lock = threading.Lock()

    def _send(self) -> None:
        self.emit({"type": "progress", "id": self.id, "title": self.title, "step": self.step[:120],
                   "lines": list(self.lines[:LINES_MAX]), "n": 1, "of": 1})

    def tick(self) -> None:
        """Show the card once the read has run `after` seconds (called while waiting on it)."""
        with self._lock:
            if not self.shown and time.monotonic() - self.t0 >= self.after:
                self.shown = True
                self._send()

    def line(self, text: str) -> None:
        with self._lock:
            self.lines.append(text)
            if not self.shown and time.monotonic() - self.t0 >= self.after:
                self.shown = True
            if self.shown:
                self._send()

    def status(self, text: str) -> None:
        with self._lock:
            self.step = text
            if self.shown:
                self._send()

    def close(self) -> None:
        with self._lock:
            if self.shown:
                self.emit({"type": "progress_end", "id": self.id})
            self.shown = False
            self.after = float("inf")
