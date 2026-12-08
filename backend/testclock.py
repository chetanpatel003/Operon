"""Test-only: OCULIZ_TEST_CLOCK=<seconds> moves Oculiz's clock forward by that
many seconds for the things that wait days (the 30-day trash card, its 7-day
snooze, the 30-day undo journal and "What Oculiz did" log). Guarded like the
other test switches: only with OCULIZ_FAKE_BRAIN=1, never in a packaged build
(sys.frozen); otherwise ignored, with a warning (tests/test_test_clock_switch.py)."""

from __future__ import annotations

import logging
import os
import sys
import time

TEST_SWITCH = "OCULIZ_TEST_CLOCK"
_warned = False


def offset() -> float:
    global _warned
    v = os.environ.get(TEST_SWITCH)
    if not v:
        return 0.0
    why = ("in a packaged build" if getattr(sys, "frozen", False)
           else "without OCULIZ_FAKE_BRAIN=1" if os.environ.get("OCULIZ_FAKE_BRAIN") != "1" else "")
    if why:
        if not _warned:
            _warned = True
            logging.getLogger("oculiz").warning("%s is set %s: ignored, using the real clock", TEST_SWITCH, why)
        return 0.0
    try:
        return float(v)
    except ValueError:
        return 0.0


def now() -> float:
    return time.time() + offset()
