"""Live, 20 Dec 2026 (Windows): a confirm card's hands-free listen never heard anything.

1. HoldRecorder.start() resets _floor to None until the first sound block arrives (on this PC the mic takes ~0.7 s to
   open), and speaking() read getattr(self, "_floor", 0.002): the attribute is there, so None * 3.2 raised.
2. That error skipped rec.stop(): the mic stayed open, so every later card answered "none" at once (rec.active) and
   "Hey Oculiz" stayed paused (it waits while the shared recorder is in use).
"""

from __future__ import annotations

import threading

import pytest

from backend.companion import routes
from backend.companion.recorder import HoldRecorder


def test_speaking_and_level_before_the_first_sound_block():
    r = HoldRecorder()
    r._floor = None  # as start() leaves it
    r._level = 0.0
    assert r.speaking() is False
    assert r.level() == 0.0


class Rec:
    active = False

    def __init__(self):
        self.stopped = 0

    def start(self):
        self.active = True
        return True

    def speaking(self):
        raise RuntimeError("the mic went away")

    def stop(self):
        self.stopped += 1
        self.active = False
        import numpy as np

        return np.array([], dtype="float32")


def test_the_mic_is_closed_whatever_happens_while_listening(monkeypatch):
    rec = Rec()
    monkeypatch.setattr(routes, "shared_recorder", lambda: rec)
    from backend.companion import act

    monkeypatch.setattr(act.CONFIRMS, "pending", lambda cid: True)
    with pytest.raises(RuntimeError):
        routes._hands_free_audio("c1", threading.Event())
    assert rec.stopped == 1 and rec.active is False
