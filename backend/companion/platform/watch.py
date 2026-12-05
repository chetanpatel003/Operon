"""watch() by polling (phase 2): window opened, focus changed and value
changed, from a short poll of windows() and one element's value. User input
(key pressed, clicks) comes from the Rust shell over its socket (step f).
Accessibility / UI Automation observers are a later phase."""

from __future__ import annotations

import threading
from typing import Callable

POLL_S = 0.5


class Poller:
    def __init__(self, platform, kinds, callback: Callable[[dict], None], element: dict | None = None,
                 interval: float = POLL_S) -> None:
        self.p, self.kinds, self.cb, self.element, self.interval = platform, set(kinds), callback, element, interval
        self._stop = threading.Event()
        self._seen: set = set()
        self._front = None
        self._value = None
        self._primed = False
        self._thread = threading.Thread(target=self._run, name="oculiz-watch", daemon=True)

    def start(self) -> Callable[[], None]:
        self._thread.start()
        return self.stop

    def stop(self) -> None:
        self._stop.set()

    def tick(self) -> list[dict]:
        """One poll; the events it found (also sent to the callback)."""
        events: list[dict] = []
        try:
            wins = self.p.windows()
        except Exception:
            return events
        ids = {w.get("hwnd") for w in wins.stack if w.get("hwnd")}
        front = (wins.front.get("hwnd"), wins.front.get("process"))
        if self._primed:
            if "window_opened" in self.kinds:
                for w in wins.stack:
                    if w.get("hwnd") and w["hwnd"] not in self._seen:
                        events.append({"kind": "window_opened", "window": dict(w)})
            if "focus_changed" in self.kinds and front != self._front:
                events.append({"kind": "focus_changed", "window": dict(wins.front)})
        self._seen, self._front = ids, front
        if "value_changed" in self.kinds and self.element and hasattr(self.p, "value_of"):
            v = self.p.value_of(self.element)
            if self._primed and v != self._value:
                events.append({"kind": "value_changed", "element": {k: self.element.get(k) for k in ("kind", "name")}})
            self._value = v
        self._primed = True
        for e in events:
            try:
                self.cb(e)
            except Exception:
                pass
        return events

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.tick()
