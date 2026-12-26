"""The real controls on screen on macOS, from the Accessibility API — the Mac
counterpart of uia.py (Windows UI Automation), with the same functions and
the same output, so everything above it (prompt, snapping, skills) is shared.

Coordinates are macOS points, global, top-left origin. Accessibility needs
the user to allow Oculiz in System Settings → Privacy & Security →
Accessibility; without it every function here quietly returns nothing and
the companion falls back to reading the screenshot.

Differences from Windows worth knowing:
  * The menu bar isn't part of any window: it's read with the front window.
  * An open menu belongs to the app, not to a window of its own.
  * Every attribute read is a round trip to the app, so attributes are
    fetched in one batch per element and the walk has a time budget.
"""

from __future__ import annotations

import concurrent.futures
import os
import threading
import time
from collections import deque

from ..same_name import fold
from . import macos
from .platform.shared import name_from_id

# Accessibility role → the control kinds used everywhere else.
_KIND = {
    "AXButton": "button", "AXMenuButton": "button", "AXDisclosureTriangle": "button", "AXPopUpButton": "combobox",
    "AXComboBox": "combobox", "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXTextField": "edit",
    "AXTextArea": "edit", "AXSearchField": "edit", "AXSecureTextField": "edit", "AXLink": "link", "AXMenuItem": "menuitem",
    "AXMenuBarItem": "menuitem", "AXRow": "listitem", "AXCell": "dataitem", "AXSlider": "slider", "AXIncrementor": "button",
    "AXColorWell": "button", "AXTab": "tab", "AXDockItem": "button",
}
PAGE_MIN_H = 200  # points: a text area this tall is a writing page (see uia.py)
_EDITABLE = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXSecureTextField"}
# Data surfaces with thousands of children (a spreadsheet grid, a long table): not entered.
_SKIP_SUBTREE = {"AXTable", "AXBrowser", "AXGrid", "AXLayoutArea", "AXStaticText", "AXImage", "AXTextArea"}
_ATTRS = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXHelp", "AXPlaceholderValue", "AXPosition",
          "AXSize", "AXEnabled", "AXSelected", "AXExpanded", "AXIdentifier", "AXChildren"]
MAX_VISITED = 2200
MAX_DEPTH = 30
WEB_VISITED = 6000   # PR F: a page walked from its AXWebArea (a YouTube watch page's player sits deep)
WEB_DEPTH = 60
WEB_TIMEOUT_S = 3.0

_executor: concurrent.futures.ThreadPoolExecutor | None = None
_lock = threading.Lock()
_inflight: concurrent.futures.Future | None = None


def _pool() -> concurrent.futures.ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = concurrent.futures.ThreadPoolExecutor(1, "oculiz-ax")
        return _executor


def _run(fn, timeout: float):
    """Run fn on the Accessibility thread; a stuck app never blocks the next read."""
    global _inflight, _executor
    with _lock:
        if _inflight is not None and not _inflight.done():
            _executor = None  # leave the stuck read behind; read on a fresh thread
    fut = _pool().submit(fn)
    with _lock:
        _inflight = fut
    try:
        return fut.result(timeout=timeout)
    except Exception:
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
    _run(lambda: __import__("ApplicationServices"), timeout=20)


# -- reading one element --------------------------------------------------------
def _is_axvalue(v) -> bool:
    return v is not None and "AXValue" in type(v).__name__


def _point(v):
    from ApplicationServices import AXValueGetValue, kAXValueCGPointType

    ok, p = AXValueGetValue(v, kAXValueCGPointType, None)
    return (p.x, p.y) if ok else None


def _size(v):
    from ApplicationServices import AXValueGetValue, kAXValueCGSizeType

    ok, s = AXValueGetValue(v, kAXValueCGSizeType, None)
    return (s.width, s.height) if ok else None


def _read(el) -> dict | None:
    """All the attributes Oculiz uses, in one round trip."""
    from ApplicationServices import AXUIElementCopyMultipleAttributeValues

    try:
        err, vals = AXUIElementCopyMultipleAttributeValues(el, _ATTRS, 0, None)
    except Exception:
        return None
    if err or vals is None:
        return None
    d = dict(zip(_ATTRS, list(vals)))
    out: dict = {}
    for k in ("AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXHelp", "AXPlaceholderValue", "AXIdentifier"):
        v = d.get(k)
        out[k] = "" if v is None or _is_axvalue(v) else str(v)
    v = d.get("AXValue")
    out["AXValue"] = None if v is None or _is_axvalue(v) else v
    for k in ("AXEnabled", "AXSelected", "AXExpanded"):
        v = d.get(k)
        out[k] = None if v is None or _is_axvalue(v) else bool(v)
    pos, size = d.get("AXPosition"), d.get("AXSize")
    p = _point(pos) if _is_axvalue(pos) else None
    s = _size(size) if _is_axvalue(size) else None
    out["rect"] = [int(round(p[0])), int(round(p[1])), int(round(s[0])), int(round(s[1]))] if p and s else None
    kids = d.get("AXChildren")
    out["children"] = list(kids) if kids is not None and not _is_axvalue(kids) else []
    return out


def _name(a: dict) -> str:
    for k in ("AXTitle", "AXDescription"):
        if a.get(k):
            return " ".join(a[k].split())[:60]
    v = a.get("AXValue")
    if isinstance(v, str) and v.strip() and a.get("AXRole") in ("AXButton", "AXMenuButton", "AXLink", "AXRadioButton", "AXTab"):
        return " ".join(v.split())[:60]
    for k in ("AXHelp", "AXPlaceholderValue"):
        if a.get(k):
            return " ".join(a[k].split())[:60]
    return ""


def _label(a: dict, kind: str) -> str:
    """_name, and for an icon-only button, link or tab the developer's own identifier read as words."""
    name = _name(a)
    ident = a.get("AXIdentifier") or ""
    if name or kind not in ("button", "link", "tab") or ":" in ident or ident.startswith(("_NS", "NS")):
        return name  # "_NS:12" and "NSToolbar..." are AppKit's, not a name
    return name_from_id(ident)


def _item(a: dict, keep_unnamed: bool) -> dict | None:
    role, sub = a.get("AXRole", ""), a.get("AXSubrole", "")
    kind = _KIND.get(role)
    if role == "AXRadioButton" and sub == "AXTabButton":
        kind = "tab"
    if role == "AXRow" and sub == "AXOutlineRow":
        kind = "treeitem"
    if not kind:
        return None
    name = _label(a, kind)
    if not name and keep_unnamed and kind in ("menuitem", "listitem", "button"):
        name = "(unlabelled)"
    if not name and kind not in ("edit", "combobox"):
        return None
    item = {"kind": kind, "name": name, "rect": a["rect"], "enabled": a.get("AXEnabled") is not False}
    state = []
    if a.get("AXSelected") and kind in ("tab", "listitem", "treeitem", "dataitem", "radio"):
        state.append("selected")
    v = a.get("AXValue")
    if kind == "checkbox" and v in (1, True):
        state.append("checked")
    if kind == "radio" and v in (1, True):
        state.append("selected")
    if a.get("AXExpanded") is not None and kind in ("combobox", "menuitem", "treeitem"):
        state.append("open" if a["AXExpanded"] else "closed")
    if state:
        item["state"] = state
    if role in _EDITABLE:
        if role == "AXSecureTextField" or sub == "AXSecureTextField":
            item["password"] = True
        elif isinstance(v, str) and v.strip() and v.strip() != name:
            item["value"] = " ".join(v.split())[:32]
    return item


# -- walking a window -------------------------------------------------------------
def _app(pid: int):
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetMessagingTimeout

    app = AXUIElementCreateApplication(pid)
    try:
        AXUIElementSetMessagingTimeout(app, 0.35)
    except Exception:
        pass
    return app


def _attr(el, name):
    from ApplicationServices import AXUIElementCopyAttributeValue

    try:
        err, v = AXUIElementCopyAttributeValue(el, name, None)
        return None if err else v
    except Exception:
        return None


SAME_BOUNDS = 80  # points, over x, y, width and height together: an AX window and a CGWindow this close are one window


def _off_by(a: dict | None, rect) -> float:
    """How far an AX window's bounds are from `rect`, in all (points); no bounds: never the one."""
    r = (a or {}).get("rect")
    return sum(abs(p - q) for p, q in zip(r, rect)) if r and rect else 1e9


def _hit_in(app, px: float, py: float):
    """The app's own element at a point, whatever another app shows above it (read only), or None."""
    from ApplicationServices import AXUIElementCopyElementAtPosition

    try:
        err, el = AXUIElementCopyElementAtPosition(app, float(px), float(py), None)
    except Exception:
        return None
    return None if err else el


def _windows(app, rect=None) -> list:
    """The app's windows. AXWindows can leave out one that is on the screen: bug 19, Chrome in full screen on a second
    display read 0 controls (on Chetan's Mac AXWindows was empty for a full-screen Chrome on a Space that wasn't the
    active one, while AXMainWindow named its window). When none listed has the bounds `rect`, the app's main and
    focused windows, the one with the keyboard and the ones under points of `rect` are added."""
    wins = list(_attr(app, "AXWindows") or [])
    if not rect or any(_off_by(_read(w), rect) < SAME_BOUNDS for w in wins):
        return wins

    def add(w) -> None:
        if w is not None and not any(_equal(w, have) for have in wins):
            wins.append(w)

    add(_attr(app, "AXMainWindow"))
    add(_attr(app, "AXFocusedWindow"))
    focus = _attr(app, "AXFocusedUIElement")
    add(_attr(focus, "AXWindow") if focus is not None else None)
    x, y, w, h = rect
    for fx, fy in ((0.5, 0.5), (0.5, 0.75), (0.25, 0.5), (0.75, 0.5)):  # a bubble or a dialog may be over the middle
        if any(_off_by(_read(have), rect) < SAME_BOUNDS for have in wins):
            break
        el = _hit_in(app, x + w * fx, y + h * fy)
        if el is not None:
            add(el if _attr(el, "AXRole") == "AXWindow" else _attr(el, "AXWindow"))
    return wins


def _window_for(app, rect, title: str = ""):
    """The AXWindow matching a CGWindow's bounds (else the focused window); with its `title` now, two windows with the
    same bounds are told apart."""
    wins = _windows(app, rect)
    if title and len(wins) > 1:
        read = [_read(w) or {} for w in wins]
        i = pick_window([{"rect": a.get("rect"), "title": a.get("AXTitle")} for a in read], rect, title)
        if i is not None:
            return wins[i]
    off = [_off_by(_read(w), rect) for w in wins]
    if off and min(off) < SAME_BOUNDS:
        return wins[off.index(min(off))]
    return _attr(app, "AXFocusedWindow") or (wins[0] if wins else None)


# F11: a row in a sidebar or outline (System Settings' sidebar, Finder's)
# has no title of its own; its label is the text of a child AXStaticText,
# which the walk never enters. Rows read that text, up to this many per walk.
MAX_ROW_LABELS = 80


def _child_label(children: list, depth: int = 3) -> str:
    """The first text under a row: a child AXStaticText's value or a named
    child, breadth-first, a few levels down."""
    level = list(children)[:8]
    for _ in range(depth):
        nxt = []
        for c in level:
            a = _read(c)
            if not a:
                continue
            if a.get("AXRole") == "AXStaticText":
                v = a.get("AXValue")
                text = v if isinstance(v, str) and v.strip() else a.get("AXTitle") or a.get("AXDescription")
                if text and str(text).strip():
                    return " ".join(str(text).split())[:60]
            elif a.get("AXTitle") or a.get("AXDescription"):
                return " ".join((a.get("AXTitle") or a.get("AXDescription")).split())[:60]
            nxt.extend(a["children"][:8])
        level = nxt
    return ""


def _walk(roots: list, bounds, budget: float, keep_unnamed: bool, out: list[dict], root: str = "window",
          max_visited: int = MAX_VISITED, max_depth: int = MAX_DEPTH, focus=None) -> None:
    """`focus`: the element with the keyboard; the one item that is it gets "focused" (bug 17)."""
    bx, by, bw, bh = bounds
    deadline = time.perf_counter() + budget
    # Each entry carries its path from the window (C2 fingerprints): "n:<child index>" per level.
    queue = deque((r, 0, [f"{root}:{i}"]) for i, r in enumerate(roots))
    visited = 0
    labelled = 0
    while queue and visited < max_visited and time.perf_counter() < deadline:
        el, depth, path = queue.popleft()
        visited += 1
        a = _read(el)
        if not a:
            continue
        r = a["rect"]
        role = a.get("AXRole", "")
        if role == "AXRow" and not _name(a) and labelled < MAX_ROW_LABELS:
            labelled += 1
            label = _child_label(a["children"])
            if label:
                a["AXTitle"] = label
        # a writing page (TextEdit, Notes) fills most of its window and is the one thing there to write in
        page = role == "AXTextArea" and bool(r) and r[3] >= PAGE_MIN_H
        if r and r[2] >= 4 and r[3] >= 4 and (page or r[2] * r[3] <= 0.6 * bw * bh):
            cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
            if bx <= cx < bx + bw and by <= cy < by + bh:
                it = _item(a, keep_unnamed)
                if it:
                    if page and not it.get("password"):
                        it["page"] = True  # typing adds at the cursor, never replaces (escalate.run_step)
                    it["path"] = path
                    if focus is not None and _equal(el, focus):  # the element itself: no call to the app
                        it["focused"], focus = True, None
                    out.append(it)
        inside = r is None or (r[2] > 0 and r[3] > 0 and r[0] < bx + bw and r[1] < by + bh and r[0] + r[2] > bx and r[1] + r[3] > by)
        if role not in _SKIP_SUBTREE and depth + 1 < max_depth and inside:
            for i, c in enumerate(a["children"]):
                queue.append((c, depth + 1, path + [f"n:{i}"]))


def mark_roles(items: list[dict], default_rect, cancel_rect) -> None:
    """F19: a dialog's default button (Return presses it) is role "default",
    its cancel button (Esc) "cancel", whatever their labels say or don't.
    Matched by rectangle; changes the items in place."""
    for it in items:
        if it.get("kind") != "button":
            continue
        if default_rect and it["rect"] == list(default_rect):
            it["role"] = "default"
        elif cancel_rect and it["rect"] == list(cancel_rect):
            it["role"] = "cancel"


def _mark_dialogs(w, out: list[dict]) -> None:
    """Phase 5: items in a sheet get dialog "sheet"; every item of a system
    dialog (an alert) gets "alert"."""
    if _attr(w, "AXSubrole") == "AXSystemDialog":
        for it in out:
            it["dialog"] = "alert"
        return
    for sh in [c for c in (_attr(w, "AXChildren") or []) if _attr(c, "AXRole") == "AXSheet"]:
        r = (_read(sh) or {}).get("rect")
        if not r:
            continue
        x, y, ww, hh = r
        for it in out:
            ix, iy, iw, ih = it["rect"]
            if x <= ix + iw / 2 <= x + ww and y <= iy + ih / 2 <= y + hh:
                it.setdefault("dialog", "sheet")


def _mark_dialog_buttons(w, out: list[dict]) -> None:
    """The window's (and its sheets') AXDefaultButton and AXCancelButton."""
    roots = [w] + [c for c in (_attr(w, "AXChildren") or []) if _attr(c, "AXRole") == "AXSheet"]
    for r in roots:
        d, c = _attr(r, "AXDefaultButton"), _attr(r, "AXCancelButton")
        dr = (_read(d) or {}).get("rect") if d is not None else None
        cr = (_read(c) or {}).get("rect") if c is not None else None
        if dr or cr:
            mark_roles(out, dr, cr)


def _menu_in(app, rect):
    """The open AXMenu shown in `rect` (a menu's own window), or None."""
    from ApplicationServices import AXUIElementCopyElementAtPosition

    if not rect:
        return None
    x, y, w, h = rect
    for f in (0.5, 0.25, 0.75):  # a separator line answers for no item
        try:
            err, el = AXUIElementCopyElementAtPosition(app, float(x + w / 2), float(y + h * f), None)
        except Exception:
            continue
        for _ in range(6):
            if err or el is None:
                break
            if _attr(el, "AXRole") == "AXMenu":
                return el
            el = _attr(el, "AXParent")
    return None


def _collect(win: dict, bounds, budget: float, keep_unnamed: bool) -> list[dict]:
    pid = win.get("pid") or macos.WINDOW_PID.get(win.get("hwnd") or 0)
    if not pid or pid in (os.getpid(), os.getppid()):
        return []
    app = _app(pid)
    out: list[dict] = []
    if win.get("popup"):
        # An open menu: the app's own menus (context menus) and the menu bar's open one.
        roots = [c for c in (_attr(app, "AXChildren") or []) if (_read(c) or {}).get("AXRole") == "AXMenu"]
        bar = _attr(app, "AXMenuBar")
        for item in (_attr(bar, "AXChildren") or []) if bar is not None else []:
            if _attr(item, "AXSelected"):
                roots += [c for c in (_attr(item, "AXChildren") or [])]
        _walk(roots, bounds, budget, True, out, root="menu")
        if not out:
            # A right-click menu usually hangs under the control that was clicked, not under the app: ask what is
            # inside the menu's own window and climb to its menu.
            menu = _menu_in(app, win.get("rect") or bounds)
            if menu is not None:
                _walk([menu], bounds, budget, True, out, root="menu")
        return out
    # Bug 60: by its title too, as _page finds it, so the controls and the address are the same window's
    w = _window_for(app, win.get("rect"), macos.WINDOW_TITLE.get(int(win.get("hwnd") or 0), ""))
    # Bug 17: the control with the keyboard is marked in the list. One read a look, of the app's own focus (what a key
    # sent to this app reaches; the system's answer is Oculiz's box while the user types there). None: it can't be read,
    # and nothing is marked; nor when it is no listed control (a page's text, the page itself, another window's).
    t0 = time.perf_counter()
    focus = _attr(app, "AXFocusedUIElement") if w is not None else None
    budget = max(0.1, budget - (time.perf_counter() - t0))
    if w is not None and win.get("web_root"):
        # PR F: a browser driven by Autopilot: walk the page itself (its AXWebArea), deeper and further than a
        # window walk (Chrome's window is ~2,640 nodes; the tab strip and toolbar would use up a window walk's budget)
        at = _attr(focus, "AXWindow") if focus is not None else None
        # the focus of another of the browser's windows says nothing about this one's page
        web = _web_above(focus, _read) if focus is not None and (at is None or _equal(at, w)) else None
        web = web or walk_page(w, _read)["web"]
        if web is not None:
            _walk([web[0]], bounds, budget, keep_unnamed, out, root="web", max_visited=WEB_VISITED, max_depth=WEB_DEPTH,
                  focus=focus)
            return out
    if w is not None:
        _walk([w], bounds, budget * 0.85, keep_unnamed, out, focus=focus)
        _mark_dialog_buttons(w, out)
        _mark_dialogs(w, out)
    # The menu bar (File, Edit, View…) belongs to the app, not the window.
    bar = _attr(app, "AXMenuBar")
    if bar is not None:
        _walk([bar], bounds, max(0.15, budget * 0.15), keep_unnamed, out, root="menubar")
    return out


def elements(hwnd: int, bounds: tuple[int, int, int, int], timeout: float = 0.9, keep_unnamed: bool = False,
             win: dict | None = None) -> list[dict]:
    """Visible controls of a window whose centre is inside `bounds`, in reading order."""
    if not hwnd and not win:
        return []
    win = win or {"hwnd": hwnd, "pid": macos.WINDOW_PID.get(hwnd), "rect": macos.WINDOW_RECT.get(hwnd),
                  "popup": hwnd in macos.POPUP_HWNDS}
    if win.get("web_root"):
        timeout = max(timeout, WEB_TIMEOUT_S)
    budget = max(0.2, timeout * 0.8)
    out = _run(lambda: _collect(win, bounds, budget, keep_unnamed), timeout) or []
    out.sort(key=lambda e: (round(e["rect"][1] / 12), e["rect"][0]))
    return out


# -- the Dock ---------------------------------------------------------------------
def _dock_list():
    from AppKit import NSRunningApplication

    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.dock")
    if not apps:
        return None
    app = _app(apps[0].processIdentifier())
    return next((c for c in (_attr(app, "AXChildren") or []) if _attr(c, "AXRole") == "AXList"), None)


def dock_frame(timeout: float = 0.4) -> list | None:
    """Where the Dock's icons are, or None."""
    def read():
        icons = _dock_list()
        return (_read(icons) or {}).get("rect") if icons is not None else None

    return _run(read, timeout)


def dock_elements(bounds, timeout: float = 0.6) -> list[dict]:
    """The Dock's icons whose centre is inside `bounds`. The Dock is no app window, so no window list has it."""
    def read():
        out: list[dict] = []
        icons = _dock_list()
        if icons is not None:
            _walk([icons], bounds, max(0.2, timeout * 0.8), False, out, root="dock")
        return out

    return _run(read, timeout) or []


# -- one point on screen ----------------------------------------------------------
def _element_at_point(px: float, py: float):
    from ApplicationServices import AXUIElementCopyElementAtPosition, AXUIElementCreateSystemWide, AXUIElementGetPid

    sysw = AXUIElementCreateSystemWide()
    try:
        err, el = AXUIElementCopyElementAtPosition(sysw, float(px), float(py), None)
    except Exception:
        return None, 0
    if err or el is None:
        return None, 0
    try:
        _e, pid = AXUIElementGetPid(el, None)
    except Exception:
        pid = 0
    pid = int(pid or 0)
    if pid in (os.getpid(), os.getppid()):
        # Oculiz's own overlay (a card, a bubble, a ring) is over the point: ask the app whose window is under it.
        # Live, 22 Dec: the press on Amazon's link was refused as "gone" because the overlay was on top.
        under = _under_pid(px, py)
        if under:
            try:
                err, el2 = AXUIElementCopyElementAtPosition(_app(under), float(px), float(py), None)
            except Exception:
                err, el2 = 1, None
            if not err and el2 is not None:
                return el2, under
    return el, pid


def _under_pid(px: float, py: float) -> int:
    """The process of the top ordinary window at the point that isn't Oculiz's, or 0."""
    try:
        from Quartz import (CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListExcludeDesktopElements,
                            kCGWindowListOptionOnScreenOnly)

        rows = CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements,
                                          kCGNullWindowID) or []
    except Exception:
        return 0
    mine = (os.getpid(), os.getppid())
    for w in rows:
        pid = int(w.get("kCGWindowOwnerPID") or 0)
        if pid in mine or int(w.get("kCGWindowLayer") or 0) != 0:
            continue
        b = w.get("kCGWindowBounds") or {}
        x, y = float(b.get("X", 0)), float(b.get("Y", 0))
        if x <= px < x + float(b.get("Width", 0)) and y <= py < y + float(b.get("Height", 0)):
            return pid
    return 0


def _ask(el, what: str, arg):
    """A parameterised attribute's answer, or None."""
    from ApplicationServices import AXUIElementCopyParameterizedAttributeValue

    try:
        err, v = AXUIElementCopyParameterizedAttributeValue(el, what, arg, None)
    except Exception:
        return None
    return v if not err else None


def _range(v) -> tuple[int, int] | None:
    from ApplicationServices import AXValueGetValue, kAXValueCFRangeType

    ok, r = AXValueGetValue(v, kAXValueCFRangeType, None) if v is not None else (False, None)
    return (int(r[0]), int(r[1])) if ok else None


def _selected_at(el, at) -> bool | None:
    """Is the text of `el` at the point `at` (an AXValue) selected? None: it has no selection to tell by."""
    sel = _range(_attr(el, "AXSelectedTextRange"))
    if sel is not None:
        here = _range(_ask(el, "AXRangeForPosition", at)) if sel[1] > 0 else None
        return None if sel[1] > 0 and here is None else bool(here and sel[0] <= here[0] < sel[0] + sel[1])
    marks = _attr(el, "AXSelectedTextMarkerRange")  # a web page: its text has places, not numbers
    if marks is None:
        return None
    from ApplicationServices import AXTextMarkerRangeCopyEndMarker, AXTextMarkerRangeCopyStartMarker

    def size(r) -> int:
        n = _ask(el, "AXLengthForTextMarkerRange", r) if r is not None else None
        return int(n) if n is not None else -1

    total, here = size(marks), _ask(el, "AXTextMarkerForPosition", at)
    if total <= 0 or here is None:
        return False if total == 0 else None
    before, after = (size(_ask(el, "AXTextMarkerRangeForUnorderedTextMarkers", [end, here]))
                     for end in (AXTextMarkerRangeCopyStartMarker(marks), AXTextMarkerRangeCopyEndMarker(marks)))
    return None if min(before, after) < 0 else before + after == total and after > 0


def _in_selection(px: float, py: float) -> bool:
    from ApplicationServices import AXValueCreate, kAXValueCGPointType
    from Quartz import CGPoint

    el, pid = _element_at_point(px, py)
    if el is None or pid in (os.getpid(), os.getppid()):
        return False
    at = AXValueCreate(kAXValueCGPointType, CGPoint(px, py))
    for _ in range(4):  # the text's own element, or the document around it
        if el is None or _attr(el, "AXSubrole") == "AXSecureTextField":
            return False
        got = _selected_at(el, at)
        if got is not None:
            return got
        el = _attr(el, "AXParent")
    return False


def in_selection(px: float, py: float, timeout: float = 0.5) -> bool:
    """Is the point on selected text? A drag from there would move the text. Read only; False when it can't be told."""
    return bool(_run(lambda: _in_selection(px, py), timeout))


def _clickable_ancestor(el):
    first = el
    for _ in range(6):
        if el is None:
            break
        a = _read(el)
        if a and a.get("AXRole") in _KIND:
            return el, a
        el = _attr(el, "AXParent")
    a = _read(first) if first is not None else None
    return first, a


def _element_at(px: float, py: float, keep: list | None = None) -> dict | None:
    """`keep`: a list the element itself is added to."""
    el, pid = _element_at_point(px, py)
    if el is None or pid in (os.getpid(), os.getppid()):
        return None
    el, a = _clickable_ancestor(el)
    if not a or not a.get("rect"):
        return None
    if keep is not None:
        keep.append(el)
    return _info(a, pid)


def _info(a: dict, pid: int) -> dict:
    role, sub = a.get("AXRole", ""), a.get("AXSubrole", "")
    if role == "AXRow" and not _name(a):  # named the way the list names it (F11), or a ring on it looks lost
        label = _child_label(a.get("children") or [])
        if label:
            a["AXTitle"] = label
    kind = _KIND.get(role, "control")
    return {"kind": kind, "name": _label(a, kind), "aid": a.get("AXIdentifier", "")[:80], "cls": role,
            "rect": a["rect"], "password": role == "AXSecureTextField" or sub == "AXSecureTextField",
            "editable": role in _EDITABLE, "pid": pid}


def element_at(px: float, py: float, timeout: float = 0.6) -> dict | None:
    return _run(lambda: _element_at(px, py), timeout)


def clickable_at(px: float, py: float, timeout: float = 0.35) -> dict | None:
    e = _run(lambda: _element_at(px, py), timeout)
    if not e or e["kind"] == "control":
        return None
    return {"rect": e["rect"], "kind": e["kind"], "name": e["name"]}


def _value_at(px: float, py: float):
    el, pid = _element_at_point(px, py)
    if el is None or pid in (os.getpid(), os.getppid()):
        return None
    a = _read(el)
    # The point can land on a piece inside the box (the text an address field shows): the box itself holds the value.
    cur, up = el, a
    for _ in range(4):
        if up and up.get("AXRole") in _EDITABLE:
            a = up
            break
        cur = _attr(cur, "AXParent") if cur is not None else None
        up = _read(cur) if cur is not None else None
    if not a or a.get("AXRole") == "AXSecureTextField" or a.get("AXSubrole") == "AXSecureTextField":
        return None  # never read what's typed into a password box
    v = a.get("AXValue")  # whole: only the list of controls cuts it
    return v if isinstance(v, str) else None


def _value_on(el) -> str | None:
    a = _read(el)
    if not a or "AXSecureTextField" in (a.get("AXRole"), a.get("AXSubrole")):
        return None
    v = a.get("AXValue")
    return v if isinstance(v, str) else None


def value_on(el, timeout: float = 0.5) -> str | None:
    """What this element holds, wherever it is now."""
    return _run(lambda: _value_on(el), timeout)


def value_at(px: float, py: float, timeout: float = 0.5) -> str | None:
    return _run(lambda: _value_at(px, py), timeout)


def _set_value_at(px: float, py: float, text: str) -> bool | None:
    el, pid = _element_at_point(px, py)
    if el is None or pid in (os.getpid(), os.getppid()):
        return False
    return _set_on(el, text)


def _set_on(el, text: str) -> bool | None:
    from ApplicationServices import AXUIElementSetAttributeValue

    a = _read(el)
    if not a or a.get("AXRole") not in _EDITABLE or a.get("AXRole") == "AXSecureTextField" \
            or a.get("AXSubrole") == "AXSecureTextField":
        return False
    try:
        err = AXUIElementSetAttributeValue(el, "AXValue", text)
    except Exception:
        return False
    return None if err == _NO_ANSWER else err == 0


def set_value_at(px: float, py: float, text: str, timeout: float = 0.8) -> bool | None:
    """Was the value set? None: the app gave no answer in time, so it may be, or may be yet."""
    return _answer(lambda: _set_value_at(px, py, text), timeout, False, None)


def set_on(el, text: str, timeout: float = 0.8) -> bool | None:
    return _answer(lambda: _set_on(el, text), timeout, False, None)


# -- phase 5: focus, press, the focused element ------------------------------------
def _describe(el) -> dict | None:
    a = _read(el)
    if not a or not a.get("rect"):
        return None
    role, sub = a.get("AXRole", ""), a.get("AXSubrole", "")
    return {"kind": _KIND.get(role, "control"), "name": _name(a), "rect": a["rect"],
            "editable": role in _EDITABLE, "password": role == "AXSecureTextField" or sub == "AXSecureTextField"}


def _focused_el():
    """The element with the keyboard, or None. Bug 26: the system can fail to say (-25204, -25208 on a real Mac, now and
    then or for as long as some app is in front), and None left every check behind it blind (a password box, a text box).
    Then the app with the keyboard is asked itself, else the one whose window is in front; those two aren't always the
    same. Never Oculiz in the system's place."""
    from ApplicationServices import AXUIElementCreateSystemWide, AXUIElementGetPid

    system = AXUIElementCreateSystemWide()
    el = _attr(system, "AXFocusedUIElement")
    if el is not None:
        return el
    app = _attr(system, "AXFocusedApplication")
    pid = int(AXUIElementGetPid(app, None)[1] or 0) if app is not None else _front_pid()
    if pid and pid not in (os.getpid(), os.getppid()):
        el = _attr(_app(pid), "AXFocusedUIElement")
    return el if el is not None else _attr(system, "AXFocusedUIElement")


def _focused() -> dict | None:
    el = _focused_el()
    return _describe(el) if el is not None else None


def _front_pid() -> int:
    try:
        return int(macos.foreground_window().get("pid") or 0)  # by the window order: AppKit's own answer goes stale (F10)
    except Exception:
        return 0


def hold_focused(timeout: float = 0.5):
    """(what focused() says and its "value", the element itself), or None. Never Oculiz's own."""
    def go():
        from ApplicationServices import AXUIElementGetPid

        el = _focused_el()
        if el is None or int(AXUIElementGetPid(el, None)[1] or 0) in (os.getpid(), os.getppid()):
            return None
        info = _describe(el)
        return (dict(info, value=_value_on(el)), el) if info else None
    return _run(go, timeout)


def focused(timeout: float = 0.4) -> dict | None:
    """The element with keyboard focus (kind, name, rect, password), or None."""
    return _run(_focused, timeout)


# AXError codes that mean nothing was done (the element or action isn't there).
_NOT_DONE = {-25205, -25206, -25201, -25202, -25207, -25208}  # attribute/action unsupported, invalid element, ...
_NO_ANSWER = -25204  # kAXErrorCannotComplete: the app didn't answer in time (_app gives it 0.35 s). It may have acted


def _act_at(px: float, py: float, what: str) -> str:
    """"ran", "unsupported", "gone" or, for a press, "unsure" (the app didn't answer) on the control at a point."""
    el, pid = _element_at_point(px, py)
    if el is None or pid in (os.getpid(), os.getppid()):
        return "gone"
    el, a = _clickable_ancestor(el)
    return _do(el, what) if a else "gone"


def _do(el, what: str) -> str:
    from ApplicationServices import AXUIElementCopyActionNames, AXUIElementPerformAction, AXUIElementSetAttributeValue

    try:
        if what == "press":
            err, names = AXUIElementCopyActionNames(el, None)
            if err or "AXPress" not in (names or ()):
                return "unsupported"
            err = AXUIElementPerformAction(el, "AXPress")
            if err == _NO_ANSWER:
                return "unsure"
        else:
            err = AXUIElementSetAttributeValue(el, "AXFocused", True)
    except Exception:
        return "unsupported"
    return "unsupported" if err in _NOT_DONE else "ran"


_NO_VALUE = -25212  # kAXErrorNoValue: the app has nothing at that point


def _in_app_at(pid: int, px: float, py: float):
    """(error, element): what the app `pid` itself has at a point, whatever other apps have over it."""
    from ApplicationServices import AXUIElementCopyElementAtPosition

    try:
        return AXUIElementCopyElementAtPosition(_app(pid), float(px), float(py), None)
    except Exception:
        return 1, None


def _has_at(pid: int, px: float, py: float) -> bool | None:
    err, el = _in_app_at(pid, px, py)
    if err == _NO_VALUE:
        return False
    if err or el is None:
        return None
    return _attr(el, "AXRole") != "AXApplication"  # the app itself: none of its windows


def has_at(pid: int, px: float, py: float, timeout: float = 0.4) -> bool | None:
    """Has this app anything at a point: a control, a window? None when it can't be told."""
    return _run(lambda: _has_at(pid, px, py), timeout)


def _is_that(a: dict, want: dict) -> bool:
    """These attributes are the control `want` (a look's): its kind, its name and its place."""
    from .platform.shared import iou

    if not want.get("rect") or not a.get("rect") or iou(tuple(a["rect"]), tuple(want["rect"])) < 0.6:
        return False
    named = (str(want.get("kind") or ""), str(want.get("name") or ""))
    return any(c and (c["kind"], c["name"]) == named for c in (_info(dict(a), 0), _item(dict(a), True)))


def _act_in(pid: int, px: float, py: float, what: str, want: dict, value: str) -> str:
    if pid in (0, os.getpid(), os.getppid()):
        return "gone"
    err, el = _in_app_at(pid, px, py)
    if err or el is None:
        return "gone"
    el, a = _clickable_ancestor(el)
    if not a or not _is_that(a, want):
        return "gone"
    if "AXSecureTextField" in (a.get("AXRole"), a.get("AXSubrole")):
        return "unsupported"
    if what == "set_value":
        took = _set_on(el, value)
        return "unsure" if took is None else "ran" if took else "failed"
    return _do(el, what)


def act_in(pid: int, px: float, py: float, what: str, want: dict, value: str = "", timeout: float = 0.8) -> str:
    """Bug 34: press, focus or set_value on the control `want` of the app `pid`, with another app's window over it: the
    app is asked what it has at the point, and only `want` itself is acted on. As press_at, or "failed" (the value
    didn't take) or "unsure" (no answer in time: it may have run)."""
    return _run(lambda: _act_in(pid, px, py, what, want, value), timeout) or "unsure"


def _confirm_focused(pid: int, action: str) -> str:
    """AXConfirm (Enter) or AXCancel (Escape) on the element with the keyboard in the app `pid`: "ran", "unsupported" or
    "gone". Never on a password field, never in Oculiz itself."""
    from ApplicationServices import AXUIElementCopyActionNames, AXUIElementGetPid, AXUIElementPerformAction

    if pid <= 0 or pid in (os.getpid(), os.getppid()):
        return "gone"
    el = _attr(_app(pid), "AXFocusedUIElement")
    if el is None:
        return "gone"
    try:
        _e, owner = AXUIElementGetPid(el, None)
        if int(owner or 0) != pid:
            return "gone"
        if _attr(el, "AXRole") == "AXSecureTextField" or _attr(el, "AXSubrole") == "AXSecureTextField":
            return "unsupported"
        err, names = AXUIElementCopyActionNames(el, None)
        if err or action not in (names or ()):
            return "unsupported"
        err = AXUIElementPerformAction(el, action)
    except Exception:
        return "unsupported"
    return "unsupported" if err in _NOT_DONE else "ran"


def hold_at(px: float, py: float, timeout: float = 0.6):
    """(what element_at says, the element itself), or None."""
    def go():
        keep: list = []
        info = _element_at(px, py, keep)
        return (info, keep[0]) if info and keep else None
    return _run(go, timeout)


def _act_on(el, focus_only: bool = False) -> str:
    """What a click on this element would do, by an action it says it has: the cursor for a text box, else AXPress, else
    AXConfirm. "focus", "press" or "confirm", or "" when it has none. A text box is never confirmed: that is Enter."""
    from ApplicationServices import (AXUIElementCopyActionNames, AXUIElementGetPid, AXUIElementIsAttributeSettable,
                                     AXUIElementPerformAction, AXUIElementSetAttributeValue)

    try:
        _e, pid = AXUIElementGetPid(el, None)
        role = _attr(el, "AXRole")
        if int(pid or 0) in (0, os.getpid(), os.getppid()) or not role \
                or "AXSecureTextField" in (role, _attr(el, "AXSubrole")):
            return ""  # gone, Oculiz's own, or a private field
        if focus_only or role in _EDITABLE:
            err, can = AXUIElementIsAttributeSettable(el, "AXFocused", None)
            if not err and can and AXUIElementSetAttributeValue(el, "AXFocused", True) == 0:
                return "focus"
            if focus_only:
                return ""
        err, names = AXUIElementCopyActionNames(el, None)
        for action, did in (("AXPress", "press"), ("AXConfirm", "confirm")):
            if err or action not in (names or ()) or (did == "confirm" and role in _EDITABLE):
                continue
            return "" if AXUIElementPerformAction(el, action) in _NOT_DONE else did
    except Exception:
        pass
    return ""


def _show_menu(el) -> str:
    """A right click's own action: "menu" when the control showed its menu, "unsure" when the app didn't say, "" when
    nothing was done. Not in text: there the menu is about the word under the pointer."""
    from ApplicationServices import AXUIElementCopyActionNames, AXUIElementGetPid, AXUIElementPerformAction

    try:
        _e, pid = AXUIElementGetPid(el, None)
        role = _attr(el, "AXRole")
        if int(pid or 0) in (0, os.getpid(), os.getppid()) or not role or role in _EDITABLE \
                or _attr(el, "AXSubrole") == "AXSecureTextField":
            return ""  # gone, Oculiz's own, or a box
        err, names = AXUIElementCopyActionNames(el, None)
        if err or "AXShowMenu" not in (names or ()):
            return ""
    except Exception:
        return ""
    try:
        err = AXUIElementPerformAction(el, "AXShowMenu")
    except Exception:
        return "unsure"
    return "menu" if err == 0 else "" if err in _NOT_DONE else "unsure"


def act_on(el, focus_only: bool = False, timeout: float = 0.8, menu: bool = False) -> str:
    if menu:  # an app may answer only once the menu closes: no answer in time means it may well be open
        said = _run(lambda: _show_menu(el), timeout)
        return "unsure" if said is None else said
    # a press that gave no answer may have run; the cursor alone does nothing, so there it is only "not told"
    return _answer(lambda: _act_on(el, focus_only), timeout, "", "" if focus_only else "unsure")


def confirm_focused(pid: int, cancel: bool = False, timeout: float = 0.6) -> str:
    """Enter (or Escape) by Accessibility, delivered to the field itself: no key goes through the keyboard's stream, so
    it can't reach another window or a panel above the app. Live, 22 Dec: Enter as a key never reached Amazon's search.
    "unsure" (bug 63): no answer in time. The app may have taken it, or take it yet, so it is never pressed another way."""
    def go() -> str:
        try:
            return _confirm_focused(pid, "AXCancel" if cancel else "AXConfirm")
        except Exception:
            return "unsupported"  # it broke before the press

    return _run(go, timeout) or "unsure"


def press_at(px: float, py: float, timeout: float = 0.8) -> str:
    """"ran", "unsupported" or "gone" (nothing was pressed), or "unsure" (no answer in time: bug 111)."""
    return _answer(lambda: _act_at(px, py, "press"), timeout, "unsupported", "unsure")


def focus_at(px: float, py: float, timeout: float = 0.6) -> str:
    return _run(lambda: _act_at(px, py, "focus"), timeout) or "unsupported"


# -- PR B (uix/own-browser): the user's own browser's page, read only ----------------------------------------------------
# PR F (fix/chrome-read), from a read-only check on Chetan's real Chrome (15 Dec 2026): Chrome's page IS readable with
# no switch (about 2,640 nodes in the real window, one AXWebArea); the old walk never went below the window (it looked
# for children under "AXChildren", which _read keeps as "children") and stopped at 600 nodes. Now: the focused element's
# ancestors first (a fast path), else a depth-first walk of the real window's children, up to PAGE_NODES, skipping the
# tab strip and toolbar once Back and the address field are found. AXManualAccessibility is never set on a browser.
_ADDRESS_IDS = ("WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD",)  # Safari
_ADDRESS_NAMES = ("address and search bar", "address bar", "smart search field", "search or enter address")
_BACK_NAMES = ("back",)
_CHROME_ROLES = ("AXToolbar", "AXTabGroup")  # skipped once Back and the address field are found
PAGE_NODES = 5000
PAGE_TIMEOUT_S = 3.0  # the real tree is ~2,640 nodes; the proof run on Chetan's Chrome measures the read


def walk_page(root, read, max_nodes: int = PAGE_NODES, max_depth: int = 60) -> dict:
    """The page's parts under `root`: {"web": (el, attrs) | None, "back": dict | None, "address": dict | None,
    "seen": n}. `read(el)` is _read (attrs with "children"). Pure apart from `read`, so a recorded tree tests it."""
    web, back, address, seen = None, None, None, 0
    stack = [(root, 0)]
    while stack and seen < max_nodes:
        el, depth = stack.pop()
        seen += 1
        a = read(el)
        if not a:
            continue
        role = a.get("AXRole", "")
        name = _name(a).strip().lower()
        ident = str(a.get("AXIdentifier") or "")
        if role == "AXWebArea":
            if web is None:
                web = (el, a)
            if back is not None and address is not None:
                break
            continue  # the page's own controls come from the snapshot, filtered by its rect
        if role == "AXButton" and back is None and name in _BACK_NAMES and a.get("rect"):
            back = {"kind": "button", "name": _name(a), "rect": a["rect"]}
        if role in ("AXTextField", "AXComboBox") and address is None and a.get("rect") and (
                ident in _ADDRESS_IDS or name in _ADDRESS_NAMES):
            address = {"kind": "edit", "name": _name(a), "rect": a["rect"]}
        if web is not None and back is not None and address is not None:
            break
        if role in _CHROME_ROLES and back is not None and address is not None:
            continue
        if depth < max_depth:
            for ch in reversed(a.get("children") or []):  # depth-first, in screen order
                stack.append((ch, depth + 1))
    return {"web": web, "back": back, "address": address, "seen": seen}


def _web_above(focus, read, hops: int = 80):
    """The fast path: the AXWebArea among the focused element's ancestors, (el, attrs), or None."""
    cur, n = focus, 0
    while cur is not None and n < hops:
        a = read(cur)
        if a and a.get("AXRole") == "AXWebArea":
            return cur, a
        cur, n = _attr(cur, "AXParent"), n + 1
    return None


def focused_window_rect(pid: int, timeout: float = 0.3):
    """PR F: the app's AXFocusedWindow bounds [x, y, w, h] (read only), or None."""
    def go():
        w = _attr(_app(pid), "AXFocusedWindow")
        a = _read(w) if w is not None else None
        return a.get("rect") if a else None
    return _run(go, timeout)


def pick_window(wins: list[dict], rect, title: str = ""):
    """The index in `wins` ({"rect", "title"}) of the window with these bounds; two with the same bounds (both filling
    the screen) are told apart by title. None when that leaves no single one: the wrong window is never raised."""
    if not rect:
        return None
    hits = [i for i, w in enumerate(wins) if w.get("rect") and all(abs(a - b) <= 4 for a, b in zip(w["rect"], rect))]
    if len(hits) > 1:
        want = fold(title)
        names = {i: fold(wins[i].get("title")) for i in hits}
        # an app may add its own name to one of the two ("Cart" / "Cart - Google Chrome")
        hits = [i for i in hits if want and names[i] and (names[i].startswith(want) or want.startswith(names[i]))]
    return hits[0] if len(hits) == 1 else None


def _raise_window(pid: int, rect, title: str) -> bool:
    from ApplicationServices import AXUIElementPerformAction, AXUIElementSetAttributeValue

    if pid <= 0 or pid in (os.getpid(), os.getppid()):
        return False
    app = _app(pid)
    wins = _windows(app, rect)
    read = [_read(w) or {} for w in wins]
    i = pick_window([{"rect": a.get("rect"), "title": a.get("AXTitle")} for a in read], rect, title)
    if i is None:
        return False
    AXUIElementSetAttributeValue(wins[i], "AXMain", True)
    ok = AXUIElementPerformAction(wins[i], "AXRaise") == 0
    AXUIElementSetAttributeValue(app, "AXFrontmost", True)
    return ok


def raise_window(pid: int, rect, title: str = "", timeout: float = 0.8) -> bool:
    """One window of an app, by its bounds and title, in front of the app's others and the app in front."""
    return bool(_run(lambda: _raise_window(pid, rect, title), timeout))


def _set_on_window(pid: int, rect, title: str, name: str, value) -> bool:
    from ApplicationServices import AXUIElementSetAttributeValue

    wins = _windows(_app(pid), rect)
    read = [_read(w) or {} for w in wins]
    i = pick_window([{"rect": a.get("rect"), "title": a.get("AXTitle")} for a in read], rect, title)
    return i is not None and AXUIElementSetAttributeValue(wins[i], name, value) == 0


def restore_window(pid: int, rect, title: str = "", timeout: float = 0.8) -> bool:
    """One window of an app, out of the Dock if it was minimised there."""
    if pid <= 0 or pid in (os.getpid(), os.getppid()):
        return False
    return bool(_run(lambda: _set_on_window(pid, rect, title, "AXMinimized", False), timeout))


def unhide(pid: int, timeout: float = 0.3) -> bool:
    """An app hidden with Cmd+H, shown again."""
    from ApplicationServices import AXUIElementSetAttributeValue

    if pid <= 0 or pid in (os.getpid(), os.getppid()):
        return False
    return bool(_run(lambda: AXUIElementSetAttributeValue(_app(pid), "AXHidden", False) == 0, timeout))


def window_item(menus: list[list[str]], title: str):
    """(menu, item) of a window in its app's Window menu, by its exact title. Only the last two menus are read (Window,
    then Help, in every language): nowhere else can an item by that name be something other than a window. None: it
    isn't there, or two are named so."""
    want = fold(title)
    hits = [(m, i) for m in range(max(0, len(menus) - 2), len(menus)) for i, name in enumerate(menus[m])
            if want and fold(name) == want]
    return hits[0] if len(hits) == 1 else None


def _pick_in_window_menu(pid: int, title: str) -> bool:
    from ApplicationServices import AXUIElementPerformAction

    bar = _attr(_app(pid), "AXMenuBar")
    tops = list(_attr(bar, "AXChildren") or []) if bar is not None else []
    items = [[] for _ in tops]
    for m in range(max(0, len(tops) - 2), len(tops)):
        for menu in _attr(tops[m], "AXChildren") or []:
            items[m] += list(_attr(menu, "AXChildren") or [])
    at = window_item([[str(_attr(i, "AXTitle") or "") for i in menu] for menu in items], title)
    return at is not None and AXUIElementPerformAction(items[at[0]][at[1]], "AXPress") == 0


def pick_in_window_menu(pid: int, title: str, timeout: float = 1.5) -> bool:
    """Choose a window in its app's own Window menu, which goes to it wherever it is (another Space too)."""
    if pid <= 0 or not title or pid in (os.getpid(), os.getppid()):
        return False
    return bool(_run(lambda: _pick_in_window_menu(pid, title), timeout))


def is_active(pid: int, timeout: float = 0.3) -> bool | None:
    """The app is the active one, as it says itself (read only); None when it can't be read."""
    got = _run(lambda: _attr(_app(pid), "AXFrontmost"), timeout) if pid > 0 else None
    return None if got is None else bool(got)


def make_active(pid: int, timeout: float = 0.3) -> bool:
    """An app made the active one, none of its windows raised."""
    if pid <= 0 or pid in (os.getpid(), os.getppid()):
        return False
    from ApplicationServices import AXUIElementSetAttributeValue

    return bool(_run(lambda: AXUIElementSetAttributeValue(_app(pid), "AXFrontmost", True) == 0, timeout))


def _equal(a, b) -> bool:
    try:
        from CoreFoundation import CFEqual

        return bool(CFEqual(a, b))
    except Exception:
        return a is b


def _url_of(el) -> str:
    v = _attr(el, "AXURL")
    if v is None:
        return ""
    try:
        return str(v.absoluteString())
    except Exception:
        return str(v) if isinstance(v, str) else ""


def _focus_of(el) -> dict:
    """The focused element as a key's rules need it, for both reads below: its role, whether it is a secure field, and
    its name (as focused() names it: bug 62, whether Enter there sends)."""
    f = (_read(el) if el is not None else None) or {}
    return {"secure_focus": "AXSecureTextField" in (f.get("AXRole"), f.get("AXSubrole")),
            "focus_role": str(f.get("AXRole") or ""), "focus_name": _name(f)}


def _page(pid: int, rect, title: str = "") -> dict | None:
    app = _app(pid)
    win = _window_for(app, rect, title)
    if win is None:
        return None
    focus = _attr(app, "AXFocusedUIElement")
    # the focus of another of the browser's windows says nothing about this one's page (as in _collect)
    at = _attr(focus, "AXWindow") if focus is not None else None
    fast = _web_above(focus, _read) if focus is not None and (at is None or _equal(at, win)) else None
    found = walk_page(win, _read)
    web = found["web"] or fast
    if web is None:
        return None
    el, a = web
    inside = False
    if focus is not None:
        cur, hops = focus, 0
        while cur is not None and hops < 80:
            if _equal(cur, el):
                inside = True
                break
            cur, hops = _attr(cur, "AXParent"), hops + 1
    return {"url": _url_of(el), "title": a.get("AXTitle") or "", "web_rect": a.get("rect"), "focus_in_page": inside,
            **_focus_of(focus),
            "back": found["back"], "address": found["address"], "nodes": found["seen"]}


def browser_page(pid: int, rect=None, timeout: float = PAGE_TIMEOUT_S, title: str = "") -> dict | None:
    """A browser window's page: {url, web_rect, focus_in_page, secure_focus, focus_role, focus_name, back,
    address, nodes, title}, or None (no web area readable, or Accessibility isn't allowed). Read only."""
    return _run(lambda: _page(pid, rect, title), timeout)


# Bug 12 (24 Dec): a key press read the whole page twice (browser_page walks the browser's tab strip and toolbar to find
# Back and the address field) only to learn where the keyboard is: cmd+a took 1,070 ms on a Google results page. A key
# needs only the focused element and the web area above it, a few calls whatever the page's size.
FOCUS_TIMEOUT_S = 0.5


def _page_focus(pid: int, rect, title: str = "") -> dict | None:
    app = _app(pid)
    win = _window_for(app, rect, title)
    focus = _attr(app, "AXFocusedUIElement") if win is not None else None
    web, cur, hops, top = None, focus, 0, None
    while cur is not None and hops < 80:  # up from the focused element: the outermost page (not a frame's), its window
        role = _attr(cur, "AXRole")
        if role == "AXWebArea":
            web = cur
        elif role == "AXWindow":
            top = cur
            break
        cur, hops = _attr(cur, "AXParent"), hops + 1
    if web is None or top is None or not _equal(top, win):
        return None  # focus outside any page (the address bar), in another window, or unreadable: the whole read decides
    a = _read(web) or {}
    return {"url": _url_of(web), "web_rect": a.get("rect"), "focus_in_page": True, **_focus_of(focus)}


def page_focus(pid: int, rect=None, timeout: float = FOCUS_TIMEOUT_S, title: str = "") -> dict | None:
    """Where the keyboard is in a browser window's page, without walking the window: {url, web_rect, focus_in_page
    (always True), secure_focus, focus_role, focus_name}, or None when focus isn't inside this window's page (or can't
    be read), so the caller reads the whole page (browser_page). Read only."""
    return _run(lambda: _page_focus(pid, rect, title), timeout)


# -- PR F: AXManualAccessibility, only for Electron apps (they show no tree without it); never a browser -------------------
_ELECTRON: dict[int, str] = {}  # pid -> "on" | "unsupported" | "not_electron" | "failed": tried once per process
_ERR_UNSUPPORTED = -25205       # kAXErrorAttributeUnsupported (what Chrome answers)


def is_electron(pid: int) -> bool:
    try:
        from AppKit import NSRunningApplication

        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        url = app.bundleURL() if app is not None else None
        path = str(url.path()) if url is not None else ""
    except Exception:
        return False
    import os

    return bool(path) and os.path.isdir(os.path.join(path, "Contents", "Frameworks", "Electron Framework.framework"))


def _electron_on(pid: int) -> str:
    if not is_electron(pid):
        return "not_electron"
    from ApplicationServices import AXUIElementSetAttributeValue

    try:
        err = AXUIElementSetAttributeValue(_app(pid), "AXManualAccessibility", True)
    except Exception:
        return "failed"
    err = err[0] if isinstance(err, tuple) else err
    return "on" if not err else "unsupported" if err == _ERR_UNSUPPORTED else "failed"


def electron_accessibility(pid: int, timeout: float = 0.5) -> str:
    """Switch an Electron app's tree on, once per process; the answer is remembered ("unsupported" is never retried)."""
    if pid <= 0:
        return "failed"
    if pid not in _ELECTRON:
        _ELECTRON[pid] = _run(lambda: _electron_on(pid), timeout) or "failed"
    return _ELECTRON[pid]
