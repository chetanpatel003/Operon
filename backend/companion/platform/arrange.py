"""Putting windows where the user asks: halves, quarters, thirds, full, the other screen, minimised, back. The windows are
moved by the system's own calls: no shortcut is pressed, the pointer never moves, and the window being typed in keeps
the keyboard.

Windows: SetWindowPos without activation. macOS: System Events' position and size."""

from __future__ import annotations

import ctypes
import os
import sys
import time

from .files import FilesError

# where -> (left, top, width, height), as parts of the screen's free area
AREAS = {
    "left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
    "top left": (0, 0, .5, .5), "top right": (.5, 0, .5, .5), "bottom left": (0, .5, .5, .5),
    "bottom right": (.5, .5, .5, .5), "center": (.15, .1, .7, .8),
    "left third": (0, 0, 1 / 3, 1), "middle third": (1 / 3, 0, 1 / 3, 1), "right third": (2 / 3, 0, 1 / 3, 1),
    "left two thirds": (0, 0, 2 / 3, 1), "right two thirds": (1 / 3, 0, 2 / 3, 1),
}
STATES = ("maximize", "minimize", "restore", "other screen")


def slot(area: tuple, where: str) -> tuple[int, int, int, int]:
    """(x, y, w, h) of a place in a free area (x, y, w, h)."""
    ax, ay, aw, ah = area
    fx, fy, fw, fh = AREAS[where]
    x, y = round(ax + aw * fx), round(ay + ah * fy)
    return x, y, round(ax + aw * (fx + fw)) - x, round(ay + ah * (fy + fh)) - y


# -- Windows -------------------------------------------------------------------------------------------------------------
class _Dpi:
    """Real pixels on every screen while this thread measures and moves windows."""

    def __enter__(self):
        u = ctypes.windll.user32
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        self.old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        return self

    def __exit__(self, *a):
        if self.old:
            ctypes.windll.user32.SetThreadDpiAwarenessContext(self.old)


def _win_list() -> list[dict]:
    """Every ordinary window, front to back, minimised ones too: hwnd, pid, process, app, title, minimized."""
    import psutil
    from ctypes import wintypes

    u, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
    out: list[dict] = []
    names: dict[int, str] = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(hwnd, _):
        if not u.IsWindowVisible(hwnd) or u.GetWindow(hwnd, 4):  # GW_OWNER: dialogs go with their window
            return True
        if u.GetWindowLongW(hwnd, -20) & 0x00000080:  # a tool window
            return True
        cloaked = ctypes.c_int(0)
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), 4)
        if cloaked.value:  # on another desktop, or a sleeping Store app
            return True
        title = ctypes.create_unicode_buffer(300)
        u.GetWindowTextW(hwnd, title, 300)
        cls = ctypes.create_unicode_buffer(100)
        u.GetClassNameW(hwnd, cls, 100)
        if not title.value or cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return True
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in names:
            try:
                names[pid.value] = psutil.Process(pid.value).name()
            except psutil.Error:
                names[pid.value] = ""
        name = names[pid.value]
        out.append({"hwnd": int(hwnd), "pid": int(pid.value), "process": name, "app": os.path.splitext(name)[0],
                    "title": title.value, "minimized": bool(u.IsIconic(hwnd))})
        return True

    u.EnumWindows(look, 0)
    return out


def _win_areas() -> list[tuple]:
    """Each screen's free area (without the taskbar), left to right."""
    from ctypes import wintypes

    class INFO(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

    u, out = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def look(mon, *_):
        i = INFO(size=ctypes.sizeof(INFO))
        u.GetMonitorInfoW(wintypes.HANDLE(mon), ctypes.byref(i))
        w = i.work
        out.append((w.left, w.top, w.right - w.left, w.bottom - w.top))
        return True

    u.EnumDisplayMonitors(None, None, look, 0)
    return sorted(out)


def _rect(hwnd: int, frame: bool = False) -> tuple:
    """(x, y, w, h); frame: only what can be seen (Windows 10 and 11 give windows an invisible border)."""
    from ctypes import wintypes

    r = wintypes.RECT()
    if not frame or ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r),
                                                               ctypes.sizeof(r)) != 0:
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _screen_of(rect: tuple, areas: list[tuple]) -> int:
    cx, cy = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2
    return min(range(len(areas)), key=lambda i: max(areas[i][0] - cx, 0, cx - areas[i][0] - areas[i][2])
               + max(areas[i][1] - cy, 0, cy - areas[i][1] - areas[i][3]))


def _win_place(hwnd: int, want: tuple) -> None:
    from ctypes import wintypes

    u, h = ctypes.windll.user32, wintypes.HWND(hwnd)
    if u.IsIconic(h) or u.IsZoomed(h):
        u.ShowWindow(h, 4)  # its normal size, without activating it
        time.sleep(0.05)
    for _ in range(2):  # the second time, the window has taken the new screen's scale and border
        out, seen = _rect(hwnd), _rect(hwnd, frame=True)
        left, top = seen[0] - out[0], seen[1] - out[1]
        u.SetWindowPos(h, None, want[0] - left, want[1] - top, want[2] + out[2] - seen[2], want[3] + out[3] - seen[3],
                       0x0010 | 0x0004)  # SWP_NOACTIVATE | SWP_NOZORDER
    _win_raise(hwnd)


def _win_raise(hwnd: int) -> None:
    """Seen, on top of the others, without taking the keyboard (on top for a moment, then an ordinary window)."""
    from ctypes import wintypes

    for after in (-1, -2):  # HWND_TOPMOST, HWND_NOTOPMOST
        ctypes.windll.user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(after), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


def _win_arrange(win: dict, where: str) -> bool:
    from ctypes import wintypes

    u, hwnd = ctypes.windll.user32, int(win["hwnd"])
    h = wintypes.HWND(hwnd)
    if where == "minimize":
        u.ShowWindow(h, 7)  # SW_SHOWMINNOACTIVE
        return bool(u.IsIconic(h))
    if where == "restore":
        u.ShowWindow(h, 4)
        return not u.IsIconic(h)
    if where == "maximize":
        u.ShowWindow(h, 3)
        return bool(u.IsZoomed(h))
    areas, was_max = _win_areas(), bool(u.IsZoomed(h))
    at = _screen_of(_rect(hwnd), areas)
    if where == "other screen":
        if len(areas) < 2:
            raise FilesError("missing", "I only see one screen.")
        if u.IsIconic(h) or was_max:
            u.ShowWindow(h, 4)
        to, (x, y, w, hh) = (at + 1) % len(areas), _rect(hwnd, frame=True)
        a, b = areas[at], areas[to]
        w, hh = min(w, b[2]), min(hh, b[3])
        x = b[0] + min(max(0, x - a[0]), b[2] - w)
        y = b[1] + min(max(0, y - a[1]), b[3] - hh)
        _win_place(hwnd, (x, y, w, hh))
        if was_max:
            u.ShowWindow(h, 3)
        return _screen_of(_rect(hwnd), areas) == to
    want = slot(areas[at], where)
    _win_place(hwnd, want)
    got = _rect(hwnd, frame=True)
    # an app with a smallest size of its own may stay larger: its corner is what counts
    return all(abs(got[i] - want[i]) <= 12 for i in (0, 1)) or abs(got[0] + got[2] - want[0] - want[2]) <= 12


# -- macOS ---------------------------------------------------------------------------------------------------------------
def _mac_areas() -> list[tuple]:
    from AppKit import NSScreen

    screens = NSScreen.screens()
    top = screens[0].frame().size.height
    out = []
    for s in screens:
        f = s.visibleFrame()
        out.append((int(f.origin.x), int(top - f.origin.y - f.size.height), int(f.size.width), int(f.size.height)))
    return sorted(out)


def _mac_window(pid: int) -> str:
    return f'tell application "System Events" to tell (first process whose unix id is {int(pid)})'


def _mac_arrange(win: dict, where: str) -> bool:
    from . import recipes

    tell = _mac_window(win["pid"])
    if where in ("minimize", "restore"):
        recipes._osa(f'{tell}\nset value of attribute "AXMinimized" of window 1 to {str(where == "minimize").lower()}\n'
                     'end tell')
        return True
    got = recipes._osa(f'{tell}\nset p to position of window 1\nset s to size of window 1\nreturn (item 1 of p as text) & '
                       '" " & (item 2 of p) & " " & (item 1 of s) & " " & (item 2 of s)\nend tell').split()
    rect = tuple(int(float(v)) for v in got)
    areas = _mac_areas()
    at = _screen_of(rect, areas)
    if where == "other screen":
        if len(areas) < 2:
            raise FilesError("missing", "I only see one screen.")
        b = areas[(at + 1) % len(areas)]
        want = (b[0] + 40, b[1] + 40, min(rect[2], b[2] - 80), min(rect[3], b[3] - 80))
    else:
        want = areas[at] if where == "maximize" else slot(areas[at], where)
    for _ in range(2):
        recipes._osa(f'{tell}\nset position of window 1 to {{{want[0]}, {want[1]}}}\n'
                     f'set size of window 1 to {{{want[2]}, {want[3]}}}\nend tell')
    recipes._osa(f'{tell}\nperform action "AXRaise" of window 1\nend tell')
    return True


# -- both ----------------------------------------------------------------------------------------------------------------
def windows() -> list[dict]:
    """The user's windows, front to back, with minimised ones on Windows."""
    if sys.platform == "win32":
        with _Dpi():
            return _win_list()
    from . import get

    return [w for w in get().windows().stack or [] if isinstance(w, dict)]


def arrange(win: dict, where: str) -> bool:
    """Put one window (from windows()) somewhere: an AREAS name or one of STATES. True: it's there."""
    if where not in AREAS and where not in STATES:
        raise ValueError(where)
    if sys.platform == "win32":
        with _Dpi():
            return _win_arrange(win, where)
    if sys.platform == "darwin":
        return _mac_arrange(win, where)
    raise FilesError("failed", "I can't move windows on this computer.")


def rest(keep: list[dict]) -> int:
    """Minimise every window but these. How many went."""
    n, ids = 0, {w["hwnd"] for w in keep}
    for w in windows():
        if w["hwnd"] not in ids and not w.get("minimized"):
            n += bool(arrange(w, "minimize"))
    return n
