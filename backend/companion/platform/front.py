"""The front app, read locally (Part B of intent-first routing): app, window title and the focused control's role.

`read(p)` builds it from the platform's own reads (`windows().front` and `focused()`), so every implementation
(macOS AX, Windows UIA, the recorded fake) answers the same way. It reads no field values: the focused control
gives its role only. Errors give None. Aim: 50 ms or less (window list plus one focused-element read).

Only the platform layer calls OS code; the session asks `platform.get().front_app()` through its host.
"""

from __future__ import annotations

import hashlib
import os
import time

FIELDS = ("app_id", "app_name", "window_title", "focused_role")


def read(p) -> dict | None:
    t0 = time.perf_counter()
    try:
        w = p.windows().front or {}
    except Exception:
        return None
    app_id = str(w.get("bundle_id") or w.get("process") or w.get("app") or "")
    if not app_id:
        return None
    try:
        f = p.focused() or {}
    except Exception:
        f = {}
    return {"app_id": app_id, "app_name": str(w.get("app") or w.get("owner") or ""),
            "window_title": str(w.get("title") or ""), "focused_role": str(f.get("kind") or f.get("role") or ""),
            "ms": round((time.perf_counter() - t0) * 1000)}


def title_hash(title: str) -> str:
    """The window title, hashed: the task keeps this, never the title."""
    return hashlib.sha256((title or "").encode("utf-8")).hexdigest()[:16]


def seen(front: dict | None, now: float | None = None) -> dict:
    """What the task keeps about the front app when its screen note is written (screen_seen)."""
    f = front or {}
    return {"app_id": f.get("app_id", ""), "window_title_hash": title_hash(f.get("window_title", "")),
            "at": time.time() if now is None else now}


def stale(task, front: dict | None) -> bool:
    """True when the front app, or its window's title, differs from when the task's screen note was written.
    No note yet: True (nothing was seen). The front app unreadable: False (no reason to look again)."""
    if front is None:
        return False
    s = getattr(task, "screen_seen", None) or {}
    if not s:
        return True
    return front.get("app_id", "") != s.get("app_id", "") or \
        title_hash(front.get("window_title", "")) != s.get("window_title_hash", "")


def real_os_under_test() -> bool:
    """A test that didn't install a platform must not read the real screen (the recorded fake still answers)."""
    return "PYTEST_CURRENT_TEST" in os.environ
