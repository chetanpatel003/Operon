"""What Oculiz just opened comes to the front.

Live, 19 Dec: "open my downloads folder" said it was open while Windows kept the new window behind (only its taskbar button
flashed: an app in the background may not take the front by itself); the next words, "scroll down", went to Calculator. Every
open by Oculiz ends here, whatever opened it: the window whose title names the thing is found and shown. Windows and macOS
alike, through the platform layer."""

from __future__ import annotations

import os
import time

WITHIN_S = 3.0
EVERY_S = 0.15


def _titled(window: dict, name: str) -> bool:
    return name in " ".join(str((window or {}).get("title") or "").casefold().split())


def bring(opened: str, within: float = WITHIN_S, sleep=time.sleep, clock=time.monotonic) -> bool:
    """Wait for the window that shows `opened` (a path, a file's or a folder's name) and bring it to the front. False when
    none shows up in time: nothing is guessed. Blocking: run it in a thread."""
    from .. import platform

    base = os.path.basename(str(opened or "").replace("\\", "/").rstrip("/. "))  # a Windows path names its file on a Mac too
    name = " ".join((os.path.splitext(base)[0] or base).casefold().split())
    if len(name) < 2:
        return False
    P, end = platform.get(), clock() + within
    while True:
        try:
            wins = P.windows()
            if _titled(wins.front or {}, name):
                return True
            hit = next((w for w in wins.stack if _titled(w, name)), None)
            if hit is not None and P.show_window(hit):
                return True
        except Exception:
            return False
        if clock() >= end:
            return False
        sleep(EVERY_S)


def titles() -> dict:
    """Every window's title now, for bring_changed."""
    from .. import platform

    try:
        return {int(w.get("hwnd") or 0): str(w.get("title") or "") for w in platform.get().windows().stack}
    except Exception:
        return {}


def bring_changed(before: dict, wanted, within: float = WITHIN_S, sleep=time.sleep, clock=time.monotonic) -> bool:
    """The same for a page, whose name isn't known beforehand: the window of an app `wanted(process)` that is new, or
    shows something else than it did. None did in time: the app's top-most window, since a browser opens a link in the
    window used last. Live, 19 Dec: "play some lofi music" opened the video a paused tab already showed, so no title
    changed, Edge stayed behind the window in front, and Edge doesn't start a video in a tab that was never seen
    (38 s, and the AI opened YouTube a second time)."""
    from .. import platform

    P, end = platform.get(), clock() + within
    while True:
        try:
            for w in P.windows().stack:
                if wanted(str(w.get("process") or w.get("app") or "")) \
                        and before.get(int(w.get("hwnd") or 0)) != str(w.get("title") or ""):
                    return bool(P.show_window(w))
        except Exception:
            return False
        if clock() >= end:
            break
        sleep(EVERY_S)
    try:
        top = next((w for w in P.windows().stack if wanted(str(w.get("process") or w.get("app") or ""))), None)
        return bool(top is not None and P.show_window(top))
    except Exception:
        return False
