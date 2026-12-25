"""Control helpers shared by every platform, above the OS code: which
controls to keep for the model, and whether a model's box and a real
control's box describe the same thing. Moved from uia.py (phase 2)."""

from __future__ import annotations

import re
import time

from ...same_name import words as name_words

MAX_ELEMENTS = 110
COVER_SHARE = 0.05  # with no point asked about: a window over less of the task's window than this isn't what covers it


def cover_of(above: list[dict], front: dict | None, window: dict, point=None) -> dict | None:
    """Which window of another app is in the way of `window`: over `point`, else over the window, or in front of it.
    `above`: the windows over it, front to back, each with its "level" (0: an ordinary window) and "floating" (kept
    above every app's ordinary windows, so bringing `window` forward can't uncover it). None when nothing is, or when
    it is a window of its own app (a dialog, a menu), or when the point isn't in the window at all."""
    pid, rect = int(window.get("pid") or 0), window.get("rect")
    if not pid or not rect:
        return None

    def over(r) -> float:
        w = min(r[0] + r[2], rect[0] + rect[2]) - max(r[0], rect[0])
        h = min(r[1] + r[3], rect[1] + rect[3]) - max(r[1], rect[1])
        return max(0, w) * max(0, h)

    def holds(r) -> bool:
        return r[0] <= point[0] < r[0] + r[2] and r[1] <= point[1] < r[1] + r[3]

    above = [w for w in above if w.get("rect")]
    other = front if front and front.get("hwnd") and int(front.get("pid") or 0) not in (0, pid) else None
    hit = next((w for w in above if other and w.get("hwnd") == other["hwnd"]), other)
    if point is not None:
        if not holds(rect):
            return None
        there = next((w for w in above if holds(w["rect"])), None)
        if there is not None:
            hit = there
    elif hit is None:
        most = max(above, key=lambda w: over(w["rect"]), default=None)
        hit = most if most and over(most["rect"]) >= COVER_SHARE * rect[2] * rect[3] else None
    if hit is None or int(hit.get("pid") or 0) in (0, pid):
        return None
    app = str(hit.get("app") or hit.get("process") or "")
    title = str(hit.get("title") or "")
    return {"app": app, "title": "" if title == app else title, "level": int(hit.get("level") or 0),
            "floating": bool(hit.get("floating")), "rect": hit.get("rect"), "hwnd": int(hit.get("hwnd") or 0),
            "pid": int(hit.get("pid") or 0)}

_STOP = {"the", "and", "for", "how", "can", "where", "what", "this", "that", "with", "from", "into", "get", "want",
         "need", "make", "show", "tell", "find", "button", "exactly", "please", "highlight", "click", "here", "there",
         "does", "doing", "use", "using", "you", "your", "its", "which", "should", "would", "could", "about"}


def _stem(w: str) -> str:
    for suf in ("ing", "ers", "ies", "ed", "es", "er", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def query_words(text: str) -> set[str]:
    # "PivotTable" -> "Pivot Table", "e-mail" -> "email": app names often join words.
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text or "").replace("-", "")
    return {_stem(w) for w in name_words(text) if len(w) >= 3 and w not in _STOP}


def _squash(text: str) -> str:
    return "".join(name_words(text))


def prioritise(controls: list[dict], query: str, limit: int) -> list[dict]:
    """Keep the controls the question is about, then fill up in reading
    order. The result stays in reading order (it's numbered for the model)."""
    if len(controls) <= limit:
        return controls
    words = query_words(query)
    squashed = _squash(query)
    keep: set[int] = set()
    if words:
        def hit(c: dict) -> bool:
            name = c.get("name") or ""
            sq = _squash(name)
            return bool(words & query_words(name)) or (len(sq) >= 4 and sq in squashed)
        hits = [i for i, c in enumerate(controls) if hit(c)]
        keep.update(hits[: limit // 2])
    # Whatever is in an open menu or dropdown is always kept: it's what the user is looking at.
    keep.update(i for i, c in enumerate(controls) if c.get("popup"))
    for i in range(len(controls)):
        if len(keep) >= limit:
            break
        keep.add(i)
    return [c for i, c in enumerate(controls) if i in keep]


def iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def should_snap(model_box, real_box) -> bool:
    """Whether a model's estimated box and a real control's box describe the
    same thing: they overlap well, or the model's box sits inside a control
    that isn't much bigger than it (a loose ring around a button's label)."""
    if iou(model_box, real_box) >= 0.3:
        return True
    mx, my, mw, mh = model_box
    rx, ry, rw, rh = real_box
    inside = rx - 6 <= mx and ry - 6 <= my and mx + mw <= rx + rw + 6 and my + mh <= ry + rh + 6
    return inside and rw * rh <= 6 * max(1.0, mw * mh)


def timed(fn, *args, **kwargs):
    """(result, milliseconds) — for the turn's latency log."""
    t0 = time.perf_counter()
    r = fn(*args, **kwargs)
    return r, round((time.perf_counter() - t0) * 1000)


_ID_PREFIX = {"btn", "button", "lnk", "img", "ico", "icon", "cmd", "mnu", "tsb", "tb"}


def name_from_id(identifier: str) -> str:
    """An unnamed control's own identifier read as words ("btnExportPdf" -> "Export Pdf"); "" for ids that are
    numbers, GUIDs or noise."""
    s = (identifier or "").strip()
    if not s or len(s) > 40 or re.search(r"\d{3,}|[{}<>/\\]|[0-9a-f]{8}-", s, re.I):
        return ""
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s.replace("_", " ").replace("-", " ").replace(".", " ")).split()
    words = [w for w in words if w.lower() not in _ID_PREFIX and not w.isdigit()]
    if not words or sum(len(w) for w in words) < 3:
        return ""
    return " ".join(words)
