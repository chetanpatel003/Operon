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
from .platform import proc
# Shared with every platform (not OS code); kept importable from here.
from .platform.shared import (MAX_ELEMENTS, _squash, _stem, iou, prioritise, query_words,  # noqa: F401
                              should_snap, name_from_id, timed)

# UIA control type ids worth pointing at.
_CT = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link",
    50007: "listitem", 50011: "menuitem", 50013: "radio", 50015: "slider", 50019: "tab",
    50024: "treeitem", 50029: "dataitem", 50031: "splitbutton", 50035: "header",
}
# Live, 18 Dec (Calculator): the walk read only controls, never text, so "Display is 351", a status line or a
# dialog's message never reached the engine: a press that changed only the display looked like no change, and the
# answer couldn't be read. Text is read too (kind "text": the DATA section and the change check), at most TEXT_MAX.
_TEXT, TEXT_MAX = 50020, 80
_CLICKABLE = {50000, 50002, 50003, 50005, 50007, 50011, 50013, 50019, 50024, 50029, 50031, 50035, 50004}

_P_RECT, _P_PID, _P_CTYPE, _P_NAME, _P_ENABLED, _P_OFFSCREEN = 30001, 30002, 30003, 30005, 30010, 30022
# Extra facts that make guidance exact: a field's placeholder/help text when it
# has no name, what's typed in it (never for passwords), and on/off/open state.
_P_HELP, _P_PASSWORD, _P_VALUE, _P_EXPAND, _P_SELECTED, _P_TOGGLE = 30013, 30019, 30045, 30070, 30079, 30086
# F19: LegacyIAccessible's state; STATE_SYSTEM_DEFAULT marks a dialog's default button.
_P_LEGACY_STATE, STATE_SYSTEM_DEFAULT = 30096, 0x100
_P_FOCUSABLE, _P_READONLY, _P_HAS_VALUE = 30009, 30046, 30043
_EXTRA = (_P_HELP, _P_PASSWORD, _P_VALUE, _P_EXPAND, _P_SELECTED, _P_TOGGLE, _P_LEGACY_STATE, _P_FOCUSABLE, _P_READONLY,
          _P_HAS_VALUE)
# A writing page: where a whole text is written (Notepad, a code editor, a mail's body). Live, 19 Dec: Windows calls
# Notepad's page a "document", not an "edit", and it fills most of its window, so it was left out twice over: the AI
# never saw where to write and clicked around an empty page for a minute. A web page or a PDF is a document too, but a
# read-only one. Typing into a page adds at the cursor; it never replaces what is written there (escalate.run_step).
_DOCUMENT = 50030
PAGE_MIN_H = 200  # a text box this tall (pixels) is a page too


def _doc_editable(focusable, read_only, has_value) -> bool:
    """It takes the keyboard and has a value that can be set (one without a value also says "not read-only")."""
    return focusable is True and has_value is True and read_only is False


def _is_page_doc(el) -> bool:
    """The same, for one element read on its own (what is at a point, what has the keyboard)."""
    try:
        return (el.CurrentControlType == _DOCUMENT and (el.CurrentClassName or "") not in _HEAVY_CLASSES
                and _doc_editable(bool(el.CurrentIsKeyboardFocusable), el.GetCurrentPropertyValue(_P_READONLY),
                                  el.GetCurrentPropertyValue(_P_HAS_VALUE)))
    except Exception:
        return False


_P_AUTOMATION_ID, _P_LEGACY_DESC = 30011, 30094
def role_of(ct: int, legacy_state) -> str:
    """F19: "default" for a button Windows marks as the dialog's default."""
    try:
        return "default" if ct == 50000 and int(legacy_state or 0) & STATE_SYSTEM_DEFAULT else ""
    except (TypeError, ValueError):
        return ""


def _cached(el, pid):
    try:
        v = el.GetCachedPropertyValue(pid)
    except Exception:
        return None
    return v if isinstance(v, (str, bool, int, float)) else None


def _own_id(el) -> tuple:
    """The control's id from Windows (a list of numbers), () when it has none."""
    try:
        return tuple(el.GetCachedPropertyValue(_P_RUNTIME_ID) or ())
    except Exception:
        return ()


# Containers whose children are data, not controls: a spreadsheet's grid or a
# big table exposes every cell (thousands), which made Excel time out with
# nothing at all. Cells are read from the screenshot instead.
_SKIP_SUBTREE = {50028, 50036}  # DataGrid, Table: walked within GRID_BUDGET (live, 17 Dec: they used to be skipped
# whole, so Spotify's track rows, an inbox's messages and a file list were never seen; a web app's list is virtualised
# to what is on screen, and the real sheet surfaces are skipped by class below)
GRID_BUDGET = 400  # controls read inside one grid or table
# Window classes of document surfaces (thousands of cells / runs of text);
# the ribbon, menus and panes around them are what guidance needs.
_HEAVY_CLASSES = {"EXCEL7", "_WwG", "paneClassDC"}
_P_CLASS = 30012
_P_RUNTIME_ID = 30000  # a control's own id: the same control met twice in one walk has the same one
MAX_DEPTH = 40  # Chromium apps nest deep: Spotify's "Play Perfect" button is 26 levels down
MAX_VISITED = 4000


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
        _state["uia"] = proc.com_object(UIA.CUIAutomation, interface=UIA.IUIAutomation)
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


def _answer(fn, timeout: float, broke, late):
    """What fn answered; `broke` when it raised or never began (nothing was done); `late` when it began and didn't answer
    in time (bug 111): it may have acted, or may act yet, so that is never "it didn't run"."""
    began, lock, given_up = [], threading.Lock(), []

    def go():
        with lock:
            if given_up:
                return (broke,)  # its turn came after nobody waited for it any more: it does nothing
            began.append(True)
        try:
            return (fn(),)
        except Exception:
            return (broke,)

    got = _run(go, timeout)
    with lock:
        given_up.append(True)
        return got[0] if got is not None else late if began else broke


def warm_up() -> None:
    """Create the COM object ahead of the first turn (first use generates
    the comtypes wrapper module, ~1s)."""
    _run(_uia, timeout=20)


def _rect_tuple(r) -> tuple[int, int, int, int]:
    return (int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top))


def _collect(hwnd: int, bounds: tuple[int, int, int, int], budget: float, keep_unnamed: bool = False,
             ids: list | None = None) -> list[dict]:
    """Walk the window's control tree breadth-first, within a time budget. `ids` gets each listed control's own id, in
    the list's order.

    Breadth-first means the top-level structure (menus, ribbons, toolbars,
    tabs, side panels) is read before deep content, so even a partial walk
    of a huge app is useful.
    """
    uia = _uia()
    deadline = None  # the budget is for walking: it starts once the app first answers (waking it isn't walking)
    root = uia.ElementFromHandle(hwnd)
    walker = uia.ControlViewWalker
    cache = uia.CreateCacheRequest()
    for pid in (_P_RECT, _P_CTYPE, _P_NAME, _P_ENABLED, _P_OFFSCREEN, _P_CLASS, _P_AUTOMATION_ID, _P_LEGACY_DESC,
                _P_RUNTIME_ID, *_EXTRA):
        try:
            cache.AddProperty(pid)
        except Exception:
            pass
    bx, by, bw, bh = bounds
    out: list[dict] = []
    seen_names: set = set()
    texts = 0  # TEXT_MAX: the window's own words (a result, a status line, a dialog's message)
    queue = deque([(root, 0, None)])
    visited = 0
    grid_seen: dict = {}  # a grid's id -> controls read inside it
    # Live, 18 Dec (WhatsApp): an app built on a web view hands out the same page under several parents, so its 38
    # controls were read 462 times (2.6 s; the usual 0.9 s look ran out and came back empty). Each control has one id
    # of its own from Windows: it is read, and walked into, once.
    met: set = set()
    while queue and visited < MAX_VISITED and (deadline is None or time.perf_counter() < deadline):
        el, depth, grid = queue.popleft()
        if grid is not None and grid_seen.get(grid, 0) >= GRID_BUDGET:
            continue
        kids = _children(uia, walker, el, cache)
        if deadline is None:
            deadline = time.perf_counter() + budget
        for child in kids:
            if visited >= MAX_VISITED:
                break
            visited += 1
            rid = _own_id(child)
            if rid:
                if rid in met:
                    continue
                met.add(rid)
            if grid is not None:
                grid_seen[grid] = grid_seen.get(grid, 0) + 1
            try:
                ct = child.CachedControlType
                x, y, w, h = _rect_tuple(child.CachedBoundingRectangle)
                offscreen = bool(child.CachedIsOffscreen)
            except Exception:
                ct, x, y, w, h, offscreen = 0, 0, 0, 0, 0, True
            inside = w > 0 and h > 0 and x < bx + bw and y < by + bh and x + w > bx and y + h > by
            page = False
            if ct == _DOCUMENT and (_cached(child, _P_CLASS) or "") not in _HEAVY_CLASSES \
                    and _doc_editable(_cached(child, _P_FOCUSABLE), _cached(child, _P_READONLY), _cached(child, _P_HAS_VALUE)):
                ct, page = 50004, True
            elif ct == 50004 and h >= PAGE_MIN_H:
                page = True
            if ct == _TEXT and (texts >= TEXT_MAX or offscreen):
                ct = 0  # past the cap, or hidden: not read (it is still walked into below)
            if (ct in _CT or ct == _TEXT) and not offscreen and w >= 4 and h >= 4 and (page or w * h <= 0.6 * bw * bh):
                cx, cy = x + w / 2, y + h / 2
                if bx <= cx < bx + bw and by <= cy < by + bh:
                    try:
                        name = (child.CachedName or "").strip()
                    except Exception:
                        name = ""
                    if not name:
                        name = str(_cached(child, _P_HELP) or "").strip()  # a placeholder, e.g. "Search or type a URL"
                    if not name and ct in (50000, 50005, 50011, 50019, 50031):  # an icon-only button, link or tab
                        name = (str(_cached(child, _P_LEGACY_DESC) or "").strip()
                                or name_from_id(str(_cached(child, _P_AUTOMATION_ID) or "")))
                    if not name and keep_unnamed and ct in (50011, 50007, 50000):
                        name = "(unlabelled)"  # an owner-drawn menu: the model reads it from the screenshot
                    if ct == _TEXT and (not name or " ".join(name.split())[:60] in seen_names):
                        name = ""  # a control's own label (read first: the walk goes level by level): once is enough
                    if name or ct in (50004, 50003):
                        if ct == _TEXT:
                            texts += 1
                        try:
                            enabled = bool(child.CachedIsEnabled)
                        except Exception:
                            enabled = True
                        item = {"kind": "text" if ct == _TEXT else _CT.get(ct, "control"),
                                "name": " ".join(name.split())[:60 if ct != _TEXT else 160], "rect": [x, y, w, h],
                                "enabled": enabled}
                        state = []
                        if _cached(child, _P_SELECTED) is True and ct in (50019, 50007, 50024, 50029, 50013):
                            state.append("selected")
                        tog = _cached(child, _P_TOGGLE)
                        if ct in (50002, 50000, 50031) and tog == 1:
                            state.append("on" if ct != 50002 else "checked")
                        elif ct in (50000, 50031) and tog == 0:
                            state.append("off")  # a switch that is off is a switch too, never a plain button
                        exp = _cached(child, _P_EXPAND)
                        if ct in (50003, 50011, 50031, 50024) and exp in (0, 1):
                            state.append("open" if exp == 1 else "closed")
                        if state:
                            item["state"] = state
                        role = role_of(ct, _cached(child, _P_LEGACY_STATE))
                        if role:
                            item["role"] = role
                        if ct in (50004, 50003) and _cached(child, _P_PASSWORD) is not True:
                            val = str(_cached(child, _P_VALUE) or "").strip()
                            if val and val != name:
                                item["value"] = " ".join(val.split())[:32]
                        elif ct == 50004:
                            item["password"] = True
                        if page and not item.get("password"):
                            item["page"] = True
                        out.append(item)
                        if ids is not None:
                            ids.append(rid)
                        seen_names.add(item["name"][:60])
            # Go into anything on this display (or unsized but not hidden), except data grids
            # and document surfaces.
            heavy = (_cached(child, _P_CLASS) or "") in _HEAVY_CLASSES
            if not heavy and depth + 1 < MAX_DEPTH and (inside or (w == 0 and h == 0 and not offscreen)):
                queue.append((child, depth + 1, (visited if grid is None else grid) if ct in _SKIP_SUBTREE else grid))
    return out


_TREE_CHILDREN = 2  # TreeScope_Children


def _children(uia, walker, el, cache):
    """An element's children in the control view, with the cached properties, in their order.

    Speed (live, 19 Dec: a look at Word took 3 s; its 0.9 s read ran out and came back empty, then read again): asking
    the app for each child, then each next sibling, is one call into the app's process per control. FindAllBuildCache
    hands every child of an element over in one call. An app that can't answer it is walked one child at a time, as
    before."""
    try:
        kids = el.FindAllBuildCache(_TREE_CHILDREN, uia.ControlViewCondition, cache)
        n = kids.Length if kids is not None else 0
        return [kids.GetElement(i) for i in range(n)]
    except Exception:
        pass
    out = []
    try:
        child = walker.GetFirstChildElementBuildCache(el, cache)
        while child:
            out.append(child)
            child = walker.GetNextSiblingElementBuildCache(child, cache)
    except Exception:
        pass
    return out


def elements(hwnd: int, bounds: tuple[int, int, int, int], timeout: float = 0.9, keep_unnamed: bool = False) -> list[dict]:
    """Visible controls of window `hwnd` whose centre is inside `bounds`
    (physical x, y, w, h), in physical coordinates, in reading order.
    Whatever was found within the time; [] when UIA is unavailable."""
    return _listed(hwnd, bounds, timeout, keep_unnamed)


FOCUS_READ_S = 0.2


def _focus_id() -> tuple:
    """The own id of the control with the keyboard, in one call; () when it has none."""
    uia = _uia()
    cache = uia.CreateCacheRequest()
    cache.AddProperty(_P_RUNTIME_ID)
    el = uia.GetFocusedElementBuildCache(cache)
    return _own_id(el) if el else ()


def _listed(hwnd: int, bounds: tuple[int, int, int, int], timeout: float, keep_unnamed: bool) -> list[dict]:
    if not hwnd:
        return []
    budget = max(0.2, timeout * 0.8)
    ids: list = []
    out = _run(lambda: _collect(hwnd, bounds, budget, keep_unnamed, ids), timeout) or []
    # Bug 17: the control with the keyboard is marked in the list, by its own id. A read of its own, after the walk: the
    # keyboard may be in another app that doesn't answer, and that costs the mark, never the list. Unreadable, or no
    # listed control (a page's text, another window's): nothing is marked.
    focus = _run(_focus_id, FOCUS_READ_S) if out else None
    if focus and focus in ids:
        out[ids.index(focus)]["focused"] = True
    out.sort(key=lambda e: (round(e["rect"][1] / 12), e["rect"][0]))
    return out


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


def _in_selection(px: int, py: int) -> bool:
    uia = _uia()
    UIA = _state["mod"]
    el = uia.ElementFromPoint(UIA.tagPOINT(px, py))
    walker = uia.ControlViewWalker
    for _ in range(4):  # the text's own element, or the document around it
        if el is None:
            return False
        p = el.GetCurrentPattern(10014)  # TextPattern
        if p:
            tp = p.QueryInterface(UIA.IUIAutomationTextPattern)
            at = tp.RangeFromPoint(UIA.tagPOINT(px, py))
            sel = tp.GetSelection()
            for i in range(sel.Length if sel else 0):
                r = sel.GetElement(i)
                if not r.GetText(1):
                    continue  # just the cursor
                # 0 = Start, 1 = End: the selection starts at or before the point and ends after it
                if r.CompareEndpoints(0, at, 0) <= 0 and r.CompareEndpoints(1, at, 0) > 0:
                    return True
            return False
        el = walker.GetParentElement(el)
    return False


def _document_text(hwnd: int, cap: int) -> str:
    uia = _uia()
    UIA = _state["mod"]
    root = uia.ElementFromHandle(hwnd)
    if root is None:
        return ""
    # the window's document (a web page, an editor's text): the first Document element (control type 50030) that
    # has the Text pattern (10014); its whole range in one call, the parts not on the screen too
    cond = uia.CreatePropertyCondition(30003, 50030)
    for doc in _iter_found(root.FindAll(4, cond)):
        p = doc.GetCurrentPattern(10014)
        if not p:
            continue
        text = p.QueryInterface(UIA.IUIAutomationTextPattern).DocumentRange.GetText(cap) or ""
        if text.strip():
            return text
    return ""


def _iter_found(arr):
    for i in range(min(8, arr.Length if arr else 0)):
        yield arr.GetElement(i)


def document_text(hwnd: int, cap: int = 12000, timeout: float = 1.2) -> str:
    """The whole text of the window's document or page (on the screen or scrolled away), at most cap characters, or
    "". A secure field's value is never in it (the app leaves it out of the text)."""
    if not hwnd:
        return ""
    return _run(lambda: _document_text(int(hwnd), int(cap)), timeout) or ""


def in_selection(px: float, py: float, timeout: float = 0.5) -> bool:
    """Is the physical point on text that is selected? A drag that starts there moves the text (Word, Notepad,
    most editors) instead of selecting. False when it can't tell."""
    return bool(_run(lambda: _in_selection(int(px), int(py)), timeout))


def clickable_at(px: float, py: float, timeout: float = 0.35) -> dict | None:
    """The clickable control at a physical screen point, or None."""
    r = _run(lambda: _clickable_at(int(px), int(py)), timeout)
    if not r:
        return None
    rect, kind, name = r
    return {"rect": rect, "kind": kind, "name": name}


# -- teaching skills -------------------------------------------------------------
# What the user clicked while teaching Oculiz a skill: the control itself
# (name, kind, automation id), so the step can be found again later even if
# the window moved or the layout changed.
_P_AID = 30011


def _element_at(px: int, py: int, keep: list | None = None) -> dict | None:
    # keep: a list the element itself is added to
    import ctypes

    uia = _uia()
    UIA = _state["mod"]
    el = uia.ElementFromPoint(UIA.tagPOINT(px, py))
    if el is None:
        return None
    walker = uia.ControlViewWalker
    own_pid = ctypes.windll.kernel32.GetCurrentProcessId()
    first, clickable = el, False
    for _ in range(6):
        if not el:  # comtypes gives a NULL pointer, not None, above the top of the tree
            break
        try:
            if el.CurrentProcessId == own_pid:
                return None
            ct = el.CurrentControlType
            if ct in _CLICKABLE:
                clickable = True
                break
            el = walker.GetParentElement(el)
        except Exception:
            return None
    if not clickable:
        el = first  # plain text or empty space: what is there, not some pane far above it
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
        page = _is_page_doc(el)
        if keep is not None:
            keep.append(el)
        return {"kind": "edit" if page else _CT.get(ct, "control"), "name": name or help_text, "aid": aid, "cls": cls,
                "rect": [x, y, w, h], "password": password, "editable": page or ct in (50004, 50003)}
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
    return None if el is None else _value_on(el)


def _value_on(el) -> str | None:
    UIA = _state["mod"]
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


def value_on(el, timeout: float = 0.5) -> str | None:
    """What this element holds, wherever it is now."""
    return _run(lambda: _value_on(el), timeout)


def value_at(px: float, py: float, timeout: float = 0.5) -> str | None:
    """What's typed in the field at a point (None for password boxes or
    controls without a value)."""
    return _run(lambda: _value_at(int(px), int(py)), timeout)


# The errors that say an app didn't answer in time, or its answer was lost: UIA_E_TIMEOUT, RPC_E_CALL_CANCELED and
# RPC_S_CALL_FAILED. It may have acted (bug 111). Any other error: it didn't.
_NO_ANSWER = {-2146233083, -2147418110, -2147023170}


def _no_answer(e: Exception) -> bool:
    return getattr(e, "hresult", None) in _NO_ANSWER


def _set_value_at(px: int, py: int, text: str) -> bool | None:
    uia = _uia()
    UIA = _state["mod"]
    el = uia.ElementFromPoint(UIA.tagPOINT(px, py))
    return False if el is None else _set_on(el, text)


def _set_on(el, text: str) -> bool | None:
    UIA = _state["mod"]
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
    except Exception as e:
        return None if _no_answer(e) else False


def set_on(el, text: str, timeout: float = 0.8) -> bool | None:
    return _answer(lambda: _set_on(el, text), timeout, False, None)


def set_value_at(px: float, py: float, text: str, timeout: float = 0.8) -> bool | None:
    """Type into the field at a point the accessible way (ValuePattern), for
    "Do it for me" skill runs. Never touches password boxes. None: no answer in time, so it may be
    set, or may be yet."""
    return _answer(lambda: _set_value_at(int(px), int(py), text), timeout, False, None)


# -- macOS: the same functions, from the Accessibility API (ax.py) ------------------
if sys.platform == "darwin":
    from . import ax as _ax

    warm_up = _ax.warm_up  # noqa: F811
    elements = _ax.elements  # noqa: F811
    clickable_at = _ax.clickable_at  # noqa: F811
    element_at = _ax.element_at  # noqa: F811
    value_at = _ax.value_at  # noqa: F811
    set_value_at = _ax.set_value_at  # noqa: F811


# -- phase 5: focus, press, the focused element ------------------------------------
_INVOKE, _TOGGLE, _SELECTION_ITEM, _EXPAND = 10000, 10015, 10010, 10005


def _focused(keep: list | None = None) -> dict | None:
    # keep: a list the element itself is added to
    uia = _uia()
    el = uia.GetFocusedElement()
    if el is None:
        return None
    try:
        x, y, w, h = _rect_tuple(el.CurrentBoundingRectangle)
        pw = False
        try:
            pw = bool(el.CurrentIsPassword)
        except Exception:
            pass
        kind = "edit" if _is_page_doc(el) or _caret_live(el) else _CT.get(el.CurrentControlType, "control")
        if keep is not None:
            keep.append(el)
        return {"kind": kind, "name": " ".join((el.CurrentName or "").split())[:80],
                "rect": [x, y, w, h], "password": pw,
                "read_only": kind != "edit" and el.CurrentControlType == _DOCUMENT
                and el.GetCurrentPropertyValue(_P_READONLY) is True}  # a web page or a PDF itself
    except Exception:
        return None


_TEXT_PATTERN2 = 10024


def _caret_live(el) -> bool:
    """A document showing a live text cursor: words typed now go there. Live, 19 Dec: Word's page says it is read-only and
    has no value (it isn't a text box), so "write a letter" clicked into it and then refused to type. A web page or a PDF
    has no live cursor (unless the user turned on caret browsing, and then typing there is what it is for)."""
    try:
        if el.CurrentControlType != _DOCUMENT:
            return False
        p = el.GetCurrentPattern(_TEXT_PATTERN2)
        if not p:
            return False
        active, _range = p.QueryInterface(_state["mod"].IUIAutomationTextPattern2).GetCaretRange()
        return bool(active)
    except Exception:
        return False


def hold_focused(timeout: float = 0.5):
    """(what focused() says and its "value", the element itself), or None. Never Oculiz's own."""
    def go():
        import ctypes

        keep: list = []
        info = _focused(keep)
        if not info or not keep or keep[0].CurrentProcessId == ctypes.windll.kernel32.GetCurrentProcessId():
            return None
        return dict(info, value=_value_on(keep[0])), keep[0]
    return _run(go, timeout)


def focused(timeout: float = 0.4) -> dict | None:
    """The element with keyboard focus (physical pixels), or None."""
    return _run(_focused, timeout)


def _act_at(px: int, py: int, what: str) -> str:
    """"ran", "unsupported" or "gone" for press or focus on the control at a point."""
    uia = _uia()
    UIA = _state["mod"]
    el = uia.ElementFromPoint(UIA.tagPOINT(px, py))
    if el is None:
        return "gone"
    if what == "focus":
        try:
            el.SetFocus()
            return "ran"
        except Exception:
            return "unsupported"
    return _press(el)


def _press(el) -> str:
    """"ran", "unsupported" or "unsure" (the app didn't answer): the first of these patterns the element has."""
    UIA = _state["mod"]
    try:
        for pid, iface, call in ((_INVOKE, "IUIAutomationInvokePattern", "Invoke"),
                                 (_TOGGLE, "IUIAutomationTogglePattern", "Toggle"),
                                 (_SELECTION_ITEM, "IUIAutomationSelectionItemPattern", "Select"),
                                 (_EXPAND, "IUIAutomationExpandCollapsePattern", "Expand")):
            p = el.GetCurrentPattern(pid)
            if p:
                getattr(p.QueryInterface(getattr(UIA, iface)), call)()
                return "ran"
    except Exception as e:
        return "unsure" if _no_answer(e) else "unsupported"
    return "unsupported"


def hold_at(px: float, py: float, timeout: float = 0.6):
    """(what element_at says, the element itself), or None."""
    def go():
        keep: list = []
        info = _element_at(int(px), int(py), keep)
        return (info, keep[0]) if info and keep else None
    return _run(go, timeout)


def _act_on(el, focus_only: bool = False) -> str:
    """What a click on this element would do: the cursor for a text box, else the pattern it has. "focus", "press" or ""."""
    try:
        if el.CurrentIsPassword:
            return ""
        if focus_only or _is_page_doc(el) or el.CurrentControlType in (50004, 50003):  # Edit, ComboBox
            if el.CurrentIsKeyboardFocusable:
                el.SetFocus()
                return "focus"
            if focus_only:
                return ""
    except Exception:
        return ""
    did = _press(el)
    return "press" if did == "ran" else did if did == "unsure" else ""


def act_on(el, focus_only: bool = False, timeout: float = 0.8) -> str:
    return _answer(lambda: _act_on(el, focus_only), timeout, "", "" if focus_only else "unsure")


def press_at(px: float, py: float, timeout: float = 0.8) -> str:
    return _answer(lambda: _act_at(int(px), int(py), "press"), timeout, "unsupported", "unsure")


def focus_at(px: float, py: float, timeout: float = 0.6) -> str:
    return _run(lambda: _act_at(int(px), int(py), "focus"), timeout) or "unsupported"
