"""The real controls on screen, from Windows UI Automation.

A vision model is good at *finding* the Export button in a screenshot and
only fair at giving its exact pixel box. UI Automation knows the exact box
of every control the foreground app exposes, so Oculiz uses it two ways:

  * elements(): a compact list of the foreground window's visible controls
    (name, kind, box in screenshot coordinates) goes into the prompt, so the
    model can copy an exact box instead of estimating one.
  * snap(): after the model answers, a ring/target box is snapped onto the
    real control under it (the control at its centre, walked up to the
    nearest clickable ancestor) when the two clearly agree.

All COM work happens on one dedicated MTA thread (UI Automation clients are
recommended to run in the MTA, and the IUIAutomation object is reused). The
tree is walked breadth-first within a time budget, so a huge app (Excel's
grid, a long web page) gives a useful partial list quickly instead of
nothing; spreadsheet grids and tables aren't entered at all.
"""

from __future__ import annotations

import concurrent.futures
import re
import sys
import threading
import time
from collections import deque

from .displays import IS_WINDOWS

# UIA control type ids worth pointing at.
_CT = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link",
    50007: "listitem", 50011: "menuitem", 50013: "radio", 50015: "slider", 50019: "tab",
    50024: "treeitem", 50029: "dataitem", 50031: "splitbutton", 50035: "header",
}
_CLICKABLE = {50000, 50002, 50003, 50005, 50007, 50011, 50013, 50019, 50024, 50029, 50031, 50035, 50004}

_P_RECT, _P_PID, _P_CTYPE, _P_NAME, _P_ENABLED, _P_OFFSCREEN = 30001, 30002, 30003, 30005, 30010, 30022
# Extra facts that make guidance exact: a field's placeholder/help text when it
# has no name, what's typed in it (never for passwords), and on/off/open state.
_P_HELP, _P_PASSWORD, _P_VALUE, _P_EXPAND, _P_SELECTED, _P_TOGGLE = 30013, 30019, 30045, 30070, 30079, 30086
_EXTRA = (_P_HELP, _P_PASSWORD, _P_VALUE, _P_EXPAND, _P_SELECTED, _P_TOGGLE)


def _cached(el, pid):
    try:
        v = el.GetCachedPropertyValue(pid)
    except Exception:
        return None
    return v if isinstance(v, (str, bool, int, float)) else None

# Containers whose children are data, not controls: a spreadsheet's grid or a
# big table exposes every cell (thousands), which made Excel time out with
# nothing at all. Cells are read from the screenshot instead.
_SKIP_SUBTREE = {50028, 50036}  # DataGrid, Table
# Window classes of document surfaces (thousands of cells / runs of text);
# the ribbon, menus and panes around them are what guidance needs.
_HEAVY_CLASSES = {"EXCEL7", "_WwG", "paneClassDC"}
_P_CLASS = 30012
MAX_DEPTH = 28
MAX_VISITED = 2600

MAX_ELEMENTS = 110

_executor: concurrent.futures.ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()
_state: dict = {}
_inflight: concurrent.futures.Future | None = None


def _com_init() -> None:
    import sys

    if "comtypes" not in sys.modules:
        # comtypes initialises COM on the thread that first imports it,
        # using sys.coinit_flags — make that the MTA here.
        sys.coinit_flags = 0  # COINIT_MULTITHREADED
    import comtypes

    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except OSError:
        pass  # this thread is already in an apartment; UIA works from either


def _pool() -> concurrent.futures.ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = concurrent.futures.ThreadPoolExecutor(1, "oculiz-uia", initializer=_com_init)
        return _executor


def _uia():
    """The IUIAutomation object (created once, on the UIA thread)."""
    if "uia" not in _state:
        import comtypes.client

        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as UIA  # noqa: N812

        _state["mod"] = UIA
        _state["uia"] = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
    return _state["uia"]


def _log(msg: str) -> None:
    try:
        from .. import paths

        with open(paths.data_dir() / "companion.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def _log_failure(e: BaseException) -> None:
    """UIA problems never break a turn, but they shouldn't be invisible."""
    if isinstance(e, concurrent.futures.TimeoutError):
        return
    import traceback

    _log("uia failed: " + "".join(traceback.format_exception(e)).strip().replace("\n", " | ")[-1500:])


def _run(fn, timeout: float):
    """Run fn on the UIA thread. If an earlier call is still stuck inside a
    slow app, don't queue behind it (that made every later read time out
    too): answer None straight away."""
    global _inflight
    if not IS_WINDOWS:
        return None
    global _executor
    with _executor_lock:
        busy = _inflight is not None and not _inflight.done()
        if busy:
            # A read is stuck inside a slow app. Leave that thread to finish on
            # its own and read on a fresh one, so this question still gets the
            # real controls (before: every later read came back empty).
            _log("uia: a slow app is still answering an earlier read; reading on a fresh thread")
            _executor = None
    future = _pool().submit(fn)
    with _executor_lock:
        _inflight = future
    try:
        return future.result(timeout=timeout)
    except Exception as e:
        _log_failure(e)
        return None


def warm_up() -> None:
    """Create the COM object ahead of the first turn (first use generates
    the comtypes wrapper module, ~1s)."""
    _run(_uia, timeout=20)


def _rect_tuple(r) -> tuple[int, int, int, int]:
    return (int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top))


def _collect(hwnd: int, bounds: tuple[int, int, int, int], budget: float, keep_unnamed: bool = False) -> list[dict]:
    """Walk the window's control tree breadth-first, within a time budget.

    Breadth-first means the top-level structure (menus, ribbons, toolbars,
    tabs, side panels) is read before deep content, so even a partial walk
    of a huge app is useful.
    """
    uia = _uia()
    deadline = time.perf_counter() + budget
    root = uia.ElementFromHandle(hwnd)
    walker = uia.ControlViewWalker
    cache = uia.CreateCacheRequest()
    for pid in (_P_RECT, _P_CTYPE, _P_NAME, _P_ENABLED, _P_OFFSCREEN, _P_CLASS, *_EXTRA):
        try:
            cache.AddProperty(pid)
        except Exception:
            pass
    bx, by, bw, bh = bounds
    out: list[dict] = []
    queue = deque([(root, 0)])
    visited = 0
    while queue and visited < MAX_VISITED and time.perf_counter() < deadline:
        el, depth = queue.popleft()
        try:
            child = walker.GetFirstChildElementBuildCache(el, cache)
        except Exception:
            continue
        while child and visited < MAX_VISITED:
            visited += 1
            try:
                ct = child.CachedControlType
                x, y, w, h = _rect_tuple(child.CachedBoundingRectangle)
                offscreen = bool(child.CachedIsOffscreen)
            except Exception:
                ct, x, y, w, h, offscreen = 0, 0, 0, 0, 0, True
            inside = w > 0 and h > 0 and x < bx + bw and y < by + bh and x + w > bx and y + h > by
            if ct in _CT and not offscreen and w >= 4 and h >= 4 and w * h <= 0.6 * bw * bh:
                cx, cy = x + w / 2, y + h / 2
                if bx <= cx < bx + bw and by <= cy < by + bh:
                    try:
                        name = (child.CachedName or "").strip()
                    except Exception:
                        name = ""
                    if not name:
                        name = str(_cached(child, _P_HELP) or "").strip()  # a placeholder, e.g. "Search or type a URL"
                    if not name and keep_unnamed and ct in (50011, 50007, 50000):
                        name = "(unlabelled)"  # an owner-drawn menu: the model reads it from the screenshot
                    if name or ct in (50004, 50003):
                        try:
                            enabled = bool(child.CachedIsEnabled)
                        except Exception:
                            enabled = True
                        item = {"kind": _CT.get(ct, "control"), "name": " ".join(name.split())[:60], "rect": [x, y, w, h],
                                "enabled": enabled}
                        state = []
                        if _cached(child, _P_SELECTED) is True and ct in (50019, 50007, 50024, 50029, 50013):
                            state.append("selected")
                        tog = _cached(child, _P_TOGGLE)
                        if ct in (50002, 50000, 50031) and tog == 1:
                            state.append("on" if ct != 50002 else "checked")
                        exp = _cached(child, _P_EXPAND)
                        if ct in (50003, 50011, 50031, 50024) and exp in (0, 1):
                            state.append("open" if exp == 1 else "closed")
                        if state:
                            item["state"] = state
                        if ct in (50004, 50003) and _cached(child, _P_PASSWORD) is not True:
                            val = str(_cached(child, _P_VALUE) or "").strip()
                            if val and val != name:
                                item["value"] = " ".join(val.split())[:32]
                        elif ct == 50004:
                            item["password"] = True
                        out.append(item)
            # Go into anything on this display (or unsized but not hidden), except data grids
            # and document surfaces.
            heavy = (_cached(child, _P_CLASS) or "") in _HEAVY_CLASSES
            if ct not in _SKIP_SUBTREE and not heavy and depth + 1 < MAX_DEPTH and (inside or (w == 0 and h == 0 and not offscreen)):
                queue.append((child, depth + 1))
            try:
                child = walker.GetNextSiblingElementBuildCache(child, cache)
            except Exception:
                break
    return out


def elements(hwnd: int, bounds: tuple[int, int, int, int], timeout: float = 0.9, keep_unnamed: bool = False) -> list[dict]:
    """Visible controls of window `hwnd` whose centre is inside `bounds`
    (physical x, y, w, h), in physical coordinates, in reading order.
    Whatever was found within the time; [] when UIA is unavailable."""
    if not hwnd:
        return []
    budget = max(0.2, timeout * 0.8)
    out = _run(lambda: _collect(hwnd, bounds, budget, keep_unnamed), timeout) or []
    out.sort(key=lambda e: (round(e["rect"][1] / 12), e["rect"][0]))
    return out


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
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 3 and w not in _STOP}


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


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


def _clickable_at(px: int, py: int) -> tuple[list[int], str, str] | None:
    import ctypes

    uia = _uia()
    UIA = _state["mod"]
    pt = UIA.tagPOINT(px, py)
    el = uia.ElementFromPoint(pt)
    if el is None:
        return None
    walker = uia.ControlViewWalker
    own_pid = ctypes.windll.kernel32.GetCurrentProcessId()
    for _ in range(6):
        if el is None:
            break
        try:
            ct = el.CurrentControlType
            if ct in _CLICKABLE:
                if el.CurrentProcessId == own_pid:
                    return None
                x, y, w, h = _rect_tuple(el.CurrentBoundingRectangle)
                if w >= 4 and h >= 4:
                    return [x, y, w, h], _CT.get(ct, "control"), (el.CurrentName or "")[:60]
                return None
            el = walker.GetParentElement(el)
        except Exception:
            return None
    return None


def clickable_at(px: float, py: float, timeout: float = 0.35) -> dict | None:
    """The clickable control at a physical screen point, or None."""
    r = _run(lambda: _clickable_at(int(px), int(py)), timeout)
    if not r:
        return None
    rect, kind, name = r
    return {"rect": rect, "kind": kind, "name": name}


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


# -- teaching skills -------------------------------------------------------------
# What the user clicked while teaching Oculiz a skill: the control itself
# (name, kind, automation id), so the step can be found again later even if
# the window moved or the layout changed.
_P_AID = 30011


def _element_at(px: int, py: int) -> dict | None:
    import ctypes

    uia = _uia()
    UIA = _state["mod"]
    el = uia.ElementFromPoint(UIA.tagPOINT(px, py))
    if el is None:
        return None
    walker = uia.ControlViewWalker
    own_pid = ctypes.windll.kernel32.GetCurrentProcessId()
    first = el
    for _ in range(6):
        if el is None:
            break
        try:
            if el.CurrentProcessId == own_pid:
                return None
            ct = el.CurrentControlType
            if ct in _CLICKABLE:
                break
            el = walker.GetParentElement(el)
        except Exception:
            return None
    if el is None:
        el = first
    try:
        ct = el.CurrentControlType
        x, y, w, h = _rect_tuple(el.CurrentBoundingRectangle)
        name = " ".join((el.CurrentName or "").split())[:80]
        try:
            aid = (el.CurrentAutomationId or "")[:80]
        except Exception:
            aid = ""
        try:
            cls = (el.CurrentClassName or "")[:60]
        except Exception:
            cls = ""
        password = False
        try:
            password = bool(el.CurrentIsPassword)
        except Exception:
            pass
        help_text = ""
        if not name:
            try:
                help_text = " ".join((el.CurrentHelpText or "").split())[:80]
            except Exception:
                pass
        return {"kind": _CT.get(ct, "control"), "name": name or help_text, "aid": aid, "cls": cls,
                "rect": [x, y, w, h], "password": password, "editable": ct in (50004, 50003)}
    except Exception:
        return None


def element_at(px: float, py: float, timeout: float = 0.6) -> dict | None:
    """The control the user clicked at a physical screen point (walked up to
    the nearest clickable ancestor), or None for Oculiz's own windows."""
    return _run(lambda: _element_at(int(px), int(py)), timeout)


def _value_at(px: int, py: int) -> str | None:
    uia = _uia()
    UIA = _state["mod"]
    el = uia.ElementFromPoint(UIA.tagPOINT(px, py))
    if el is None:
        return None
    try:
        if el.CurrentIsPassword:
            return None  # never read what's typed into a password box
    except Exception:
        pass
    try:
        pattern = el.GetCurrentPattern(10002)  # ValuePattern
        if pattern:
            vp = pattern.QueryInterface(UIA.IUIAutomationValuePattern)
            return str(vp.CurrentValue or "")
    except Exception:
        return None
    return None


def value_at(px: float, py: float, timeout: float = 0.5) -> str | None:
    """What's typed in the field at a point (None for password boxes or
    controls without a value)."""
    return _run(lambda: _value_at(int(px), int(py)), timeout)


def _set_value_at(px: int, py: int, text: str) -> bool:
    uia = _uia()
    UIA = _state["mod"]
    el = uia.ElementFromPoint(UIA.tagPOINT(px, py))
    if el is None:
        return False
    try:
        if el.CurrentIsPassword:
            return False
        pattern = el.GetCurrentPattern(10002)
        if not pattern:
            return False
        vp = pattern.QueryInterface(UIA.IUIAutomationValuePattern)
        if vp.CurrentIsReadOnly:
            return False
        vp.SetValue(text)
        return True
    except Exception:
        return False


def set_value_at(px: float, py: float, text: str, timeout: float = 0.8) -> bool:
    """Type into the field at a point the accessible way (ValuePattern), for
    "Do it for me" skill runs. Never touches password boxes."""
    return bool(_run(lambda: _set_value_at(int(px), int(py), text), timeout))


# -- macOS: the same functions, from the Accessibility API (ax.py) ------------------
if sys.platform == "darwin":
    from . import ax as _ax

    warm_up = _ax.warm_up  # noqa: F811
    elements = _ax.elements  # noqa: F811
    clickable_at = _ax.clickable_at  # noqa: F811
    element_at = _ax.element_at  # noqa: F811
    value_at = _ax.value_at  # noqa: F811
    set_value_at = _ax.set_value_at  # noqa: F811
