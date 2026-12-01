"""CPU priority for the backend process.

Oculiz's backend normally runs at below-normal priority, so the user's own
work (the mouse, typing, a video) always comes first. While it is doing
something the user is waiting on in real time (turning speech into text,
making and playing its voice), it runs at normal priority, so the voice
never stutters because another app is busy.
"""

from __future__ import annotations

import sys
import threading
from contextlib import contextmanager

_BELOW_NORMAL = 0x4000
_NORMAL = 0x20
_lock = threading.Lock()
_depth = 0


def _set(cls: int) -> None:
    if sys.platform != "win32" or "pytest" in sys.modules:
        return
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        k32.SetPriorityClass(k32.GetCurrentProcess(), cls)
    except Exception:
        pass


def background() -> None:
    _set(_BELOW_NORMAL)


@contextmanager
def interactive():
    """Normal priority for the duration (nested uses are counted)."""
    global _depth
    with _lock:
        _depth += 1
        if _depth == 1:
            _set(_NORMAL)
    try:
        yield
    finally:
        with _lock:
            _depth -= 1
            if _depth == 0:
                _set(_BELOW_NORMAL)
