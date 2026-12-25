"""The platform layer (docs/companion-architecture.md, section 8): seven
operations behind one interface, with a macOS, a Windows and a fake
(recorded-fixture) implementation.

    windows()               what is open, what is in front, which display each window is on
    snapshot(window, area)  the controls of a window: role, name, box, state, value, path
    element_at(x, y)        the control at a point
    perform(element, act)   an accessibility action: press, set_value, expand, select
    input(kind, ...)        synthetic click / type / key (the fallback; carried out by the Rust shell)
    watch(kinds, callback)  window opened, focus changed, value changed, user input
    capture(display)        a screenshot of a display, without Oculiz's own windows

Every coordinate at the interface is in logical screen points. Each
implementation converts inside (Retina pixels on macOS, DPI scale on Windows).

Profiles, the loop, the router and the session never import OS modules; they
call `get()` (tests/test_platform_imports.py checks this). Backends are
imported lazily, so importing `platform.base` never pulls in OS code.
"""

from __future__ import annotations

import os
import sys
import threading

from .base import Platform

_current: Platform | None = None


_LOCK = threading.RLock()


def get() -> Platform:
    """The platform the backend runs on (or the one a test installed)."""
    global _current
    p = _current
    if p is None:
        with _LOCK:  # bug 164: one made on a thread never goes over the one installed meanwhile
            if _current is None:
                _current = _default()
            p = _current
    return p


def install(p: Platform | None) -> Platform | None:
    """Use `p` from now on (tests: a FakePlatform). Returns the previous one;
    None resets to the default."""
    global _current
    with _LOCK:
        prev, _current = _current, p
    return prev


def _default() -> Platform:
    if os.environ.get("OCULIZ_PLATFORM") == "none":  # no screen access (as on Linux); for tests
        from .base import NoPlatform

        return NoPlatform()
    if sys.platform == "darwin":
        try:
            from .mac import MacPlatform

            return MacPlatform()
        except ImportError:
            pass
    if sys.platform == "win32":
        try:
            from .win import WinPlatform

            return WinPlatform()
        except ImportError:
            pass
    from .base import NoPlatform

    return NoPlatform()
