"""Is the ringed control still where the ring is? (Guide.)

While a walkthrough waits for the user, the overlay asks this a few times a second, so that after a keyboard
scroll, a dragged window or a page that finished loading late the ring moves with its control or is taken down.
Nothing read here is stored, logged or sent anywhere, no model is called, and only a position is answered.

A target on a real control is checked by asking the screen what is at the ring. A target on read text or on a
guess has no control to ask about: it only follows its window.
"""

from __future__ import annotations

from . import platform
from .platform import shared

SAME_PX = 3  # smaller differences are rounding between the control list and the hit-test


def _norm(name) -> str:
    return " ".join(str(name or "").split()).casefold()[:60]


def _centre_in(rect, x: float, y: float) -> bool:
    return bool(rect) and rect[0] <= x < rect[0] + rect[2] and rect[1] <= y < rect[1] + rect[3]


def _windows() -> list[dict]:
    wins = platform.get().windows()
    return [*wins.popups, *wins.stack]


def make(screen: list, source: str, control: dict | None, controls: list[dict]) -> dict | None:
    """What the overlay sends back to check(): where the ring is, and what to look for there."""
    if source not in ("control", "text", "guess") or not screen:
        return None
    out: dict = {"screen": [float(v) for v in screen]}
    name = _norm((control or {}).get("name")) if source == "control" else ""
    if name:
        kind = str(control.get("kind") or "")
        twins = sum(_norm(c.get("name")) == name and str(c.get("kind") or "") == kind for c in controls)
        out.update(name=str(control["name"])[:80], kind=kind, unique=twins == 1)
    x, y, w, h = out["screen"]
    win = next((v for v in _windows() if _centre_in(v.get("rect"), x + w / 2, y + h / 2)), None)
    if win is not None:
        out.update(hwnd=int(win.get("hwnd") or 0), window=[float(v) for v in win["rect"]])
    return out if "name" in out or "window" in out else None


def _at(was: list, now: list) -> dict:
    if all(abs(a - b) <= SAME_PX for a, b in zip(was, now)):
        return {"state": "there"}
    return {"state": "moved", "screen": [float(v) for v in now]}


def _similar_size(a: list, b: list) -> bool:
    return abs(a[2] - b[2]) <= max(8, a[2] * 0.25) and abs(a[3] - b[3]) <= max(8, a[3] * 0.25)


def check(a: dict) -> dict:
    """{"state": "there" | "moved" | "gone" | "unknown"}; "moved" carries the new "screen" box (and "window")."""
    screen = [float(v) for v in a.get("screen") or []]
    if len(screen) != 4:
        return {"state": "unknown"}
    P = platform.get()
    name, kind = _norm(a.get("name")), str(a.get("kind") or "")
    hwnd, window = int(a.get("hwnd") or 0), a.get("window")
    win = next((v for v in _windows() if int(v.get("hwnd") or 0) == hwnd), None) if hwnd else None
    if not name:
        if not window or not hwnd:
            return {"state": "unknown"}
        if win is None or not win.get("rect"):
            return {"state": "gone"}
        rect = win["rect"]
        if abs(rect[2] - window[2]) > SAME_PX or abs(rect[3] - window[3]) > SAME_PX:
            return {"state": "gone"}  # resized: what was inside may be anywhere now
        dx, dy = rect[0] - window[0], rect[1] - window[1]
        out = _at(screen, [screen[0] + dx, screen[1] + dy, screen[2], screen[3]])
        if out["state"] == "moved":
            out["window"] = [float(v) for v in rect]
        return out
    x, y, w, h = screen
    hit = P.element_at(x + w / 2, y + h / 2, full=True)  # any element: plain text may be there now
    if not hit:
        return {"state": "unknown"}  # the screen couldn't be read just now: leave the ring alone
    box = list(hit.get("rect") or [0, 0, 0, 0])
    if _norm(hit.get("name")) == name and _similar_size(screen, box):
        return _at(screen, box)
    # A badge or counter changes a name without moving the control.
    from . import script

    if shared.iou(tuple(screen), tuple(box)) >= 0.9 and script.names_agree(name, hit.get("name", "")) is True:
        return {"state": "there"}
    # Something else is there now. Look for the control again, but only if there was just one with that name:
    # after a scroll, "the other Edit button" must not be taken for the one that was meant.
    if a.get("unique") and win is not None:
        found = [c for c in P.snapshot(win, win.get("rect"), timeout=0.8) or []
                 if _norm(c.get("name")) == name and str(c.get("kind") or "") == kind]
        if len(found) == 1:
            out = _at(screen, found[0]["rect"])
            if out["state"] == "moved" and win.get("rect"):
                out["window"] = [float(v) for v in win["rect"]]
            return out
    return {"state": "gone"}
