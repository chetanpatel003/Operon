"""Test-only: OCULIZ_TEST_MUTE=1 silences every spoken line (the companion's
lines, the main window's voice, the natural voice) for headless runs and
smoke checks. The lines still happen: their start and end events, captions
and traces are the same, only no sound plays.

Guarded like the keychain test switch (keychain_vault.TEST_SWITCH): it works only together with
OCULIZ_FAKE_BRAIN=1. Set alone it is ignored, with a warning: a real
backend always speaks. No release path sets it
(tests/test_mute_test_switch.py)."""

from __future__ import annotations

import logging
import os

TEST_SWITCH = "OCULIZ_TEST_MUTE"
_warned = False


def muted() -> bool:
    global _warned
    if os.environ.get(TEST_SWITCH) != "1":
        return False
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return True
    if not _warned:
        _warned = True
        logging.getLogger("oculiz.voice").warning(
            "%s is set without OCULIZ_FAKE_BRAIN=1: ignored, speaking as normal", TEST_SWITCH)
    return False
