"""Monitors, the cursor and DPI on Windows, through ctypes (no extra deps).

Every rectangle here is in *physical* pixels on the virtual desktop — the
same space the Rust shell reports monitors in, and the space a screenshot is
taken in. The process has to be per-monitor DPI aware for that to hold
(otherwise Windows hands a DPI-unaware process scaled, "virtualized"
coordinates on any display that isn't at 100%), so enable_dpi_awareness()
runs once at backend startup.
"""

from __future__ import annotations

import sys

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


from .platform.base import Monitor  # noqa: E402  (the interface's data class; kept importable from here)


_dpi_done = False


def enable_dpi_awareness() -> None:
    """Per-monitor-v2 DPI awareness for this process (Windows 10 1703+),
    with older fallbacks. Must run before anything touches GDI/windows."""
    global _dpi_done
    if _dpi_done or not IS_WINDOWS:
        return
    _dpi_done = True
    import ctypes

    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == (HANDLE)-4
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def monitors() -> list[Monitor]:
    """All attached displays, primary first, then left-to-right."""
    if IS_MAC:
        from . import macos

        return macos.monitors() or _fallback_monitors()
    if not IS_WINDOWS:
        return _fallback_monitors()
    import ctypes
    from ctypes import wintypes

    enable_dpi_awareness()
    user32 = ctypes.windll.user32
    found: list[tuple[int, int, int, int, bool, float]] = []

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    MonitorEnumProc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    def _cb(hmon, _hdc, _rect, _lparam):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            scale = 1.0
            try:
                dpi_x, dpi_y = wintypes.UINT(), wintypes.UINT()
                # MDT_EFFECTIVE_DPI = 0
                if ctypes.windll.shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
                    scale = dpi_x.value / 96.0
            except Exception:
                pass
            found.append((r.left, r.top, r.right - r.left, r.bottom - r.top, bool(info.dwFlags & 1), scale))
        return True

    try:
        user32.EnumDisplayMonitors(None, None, MonitorEnumProc(_cb), 0)
    except Exception:
        return _fallback_monitors()
    found.sort(key=lambda m: (not m[4], m[0], m[1]))
    return [Monitor(i, x, y, w, h, round(s, 3), p) for i, (x, y, w, h, p, s) in enumerate(found)] or _fallback_monitors()


def _fallback_monitors() -> list[Monitor]:
    try:
        from PIL import ImageGrab

        w, h = ImageGrab.grab().size
    except Exception:
        w, h = 1920, 1080
    return [Monitor(0, 0, 0, w, h, 1.0, True)]


def cursor_pos() -> tuple[int, int]:
    if IS_MAC:
        from . import macos

        return macos.cursor_pos()
    if not IS_WINDOWS:
        return (0, 0)
    import ctypes
    from ctypes import wintypes

    enable_dpi_awareness()
    pt = wintypes.POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return (pt.x, pt.y)
    return (0, 0)


def monitor_at(px: float, py: float, mons: list[Monitor] | None = None) -> Monitor:
    mons = mons or monitors()
    for m in mons:
        if m.contains(px, py):
            return m
    # Off every display (shouldn't happen) — nearest by centre distance.
    return min(mons, key=lambda m: (m.x + m.w / 2 - px) ** 2 + (m.y + m.h / 2 - py) ** 2)


# Oculiz's own floating windows: never "the window the user means".
_OWN_OVERLAYS = {"Oculiz Companion", "Oculiz Overlay", "Oculiz Quick Panel"}


# Menus, dropdowns, ribbon galleries, autocomplete lists and pickers are their
# own small, untitled (often tool) windows on top of the app. They're exactly
# what a guided step opens, so they're read first.
_POPUP_CLASSES = {"#32768", "Net UI Tool Window", "Net UI Tool Window Layered", "ComboLBox", "DropDown",
                  "Xaml_WindowedPopupClass", "Popup", "SysListView32", "MsoCommandBarPopup", "NUIDialog",
                  "Chrome_WidgetWin_1", "Chrome_WidgetWin_2", "MozillaDropShadowWindowClass", "MozillaWindowClass",
                  "HwndWrapper[DefaultDomain;;]"}
_NOT_POPUPS = {"tooltips_class32", "IME", "MSCTFIME UI", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman",
               "WorkerW", "TaskListThumbnailWnd", "Windows.UI.Core.CoreWindow", "ForegroundStaging",
               "MultitaskingViewFrame", "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland"}


def _process_name(pid: int) -> str:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        size = wintypes.DWORD(520)
        buf = ctypes.create_unicode_buffer(520)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    finally:
        k32.CloseHandle(h)
    return ""


def popup_windows(area: tuple[int, int, int, int], limit: int = 2) -> list[dict]:
    """Open menus / dropdowns / pickers on this display, topmost first: the
    small untitled windows stacked above the first real app window."""
    if IS_MAC:
        from . import macos

        return macos.popup_windows(area, limit)
    if not IS_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    ax, ay, aw, ah = area
    hits: list[int] = []
    own_pid = ctypes.windll.kernel32.GetCurrentProcessId()
    WS_POPUP, WS_EX_TRANSPARENT = 0x80000000, 0x20

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _l):
        if not user32.IsWindowVisible(h) or user32.IsIconic(h):
            return True
        if user32.GetWindowLongW(h, -20) & WS_EX_TRANSPARENT:
            return True
        r = wintypes.RECT()
        if not user32.GetWindowRect(h, ctypes.byref(r)):
            return True
        w, hh = r.right - r.left, r.bottom - r.top
        ix = max(0, min(r.right, ax + aw) - max(r.left, ax))
        iy = max(0, min(r.bottom, ay + ah) - max(r.top, ay))
        if ix < 24 or iy < 12:
            return True
        cloaked = ctypes.c_int(0)
        try:
            ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        except Exception:
            pass
        if cloaked.value:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == own_pid:
            return True
        if _process_name(pid.value) in ("oculiz.exe", "oculiz-backend.exe", "msedgewebview2.exe"):
            return True
        cls = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(h, cls, 128)
        n = user32.GetWindowTextLengthW(h)
        tb = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(h, tb, n + 1)
        title = tb.value
        if title in _OWN_OVERLAYS or cls.value in _NOT_POPUPS:
            return True
        small = w * hh < 0.6 * aw * ah
        popupish = (cls.value in _POPUP_CLASSES or bool(user32.GetWindowLongW(h, -16) & WS_POPUP)) and not title
        if popupish and small:
            hits.append(int(h))
            return len(hits) < limit
        # The first real, titled app window (not an always-on-top overlay from
        # some other tool): anything below it isn't an open menu.
        topmost = bool(user32.GetWindowLongW(h, -20) & 0x8)
        if title and not topmost and (not small or w * hh > 0.15 * aw * ah):
            return False
        return True

    user32.EnumWindows(cb, 0)
    return [dict(_window_info(h), popup=True) for h in hits]


def app_windows(area: tuple[int, int, int, int], limit: int = 3) -> list[dict]:
    """Real app windows overlapping `area` (physical x, y, w, h), topmost
    first, that are mostly visible on it."""
    if IS_MAC:
        from . import macos

        return macos.app_windows(area, limit)
    if not IS_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    ax, ay, aw, ah = area
    hits: list[int] = []
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW, WS_EX_TRANSPARENT = 0x80, 0x20

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _l):
        if not user32.IsWindowVisible(h) or user32.IsIconic(h):
            return True
        if user32.GetWindowLongW(h, GWL_EXSTYLE) & (WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT):
            return True
        r = wintypes.RECT()
        if not user32.GetWindowRect(h, ctypes.byref(r)):
            return True
        ix = max(0, min(r.right, ax + aw) - max(r.left, ax))
        iy = max(0, min(r.bottom, ay + ah) - max(r.top, ay))
        if ix * iy < 0.08 * aw * ah:
            return True
        cloaked = ctypes.c_int(0)
        try:
            ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        except Exception:
            pass
        if cloaked.value:
            return True
        n = user32.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(h, b, n + 1)
        if not b.value or b.value in _OWN_OVERLAYS or b.value == "Program Manager":
            return True
        hits.append(int(h))
        return len(hits) < limit

    user32.EnumWindows(cb, 0)
    return [_window_info(h) for h in hits]


def _on_area(rect, area, min_visible: int = 20) -> bool:
    """Enough of a window is on the display to be seen (a hidden auto-hide taskbar leaves a 2 px strip)."""
    if area is None:
        return True
    ax, ay, aw, ah = area
    left, top, right, bottom = rect
    return min(right, ax + aw) - max(left, ax) >= min_visible and min(bottom, ay + ah) - max(top, ay) >= min_visible


def shell_surfaces(area: tuple[int, int, int, int] | None = None, desktop: bool = False) -> list[dict]:
    """The taskbar(s) on `area` and, when asked, the desktop's icon list. The taskbar's buttons are under its
    XAML child (reading the tray window itself returns nothing); the icons are a list view under Progman or,
    with a wallpaper slideshow, under a WorkerW."""
    if not IS_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]

    def child(parent, cls):
        return user32.FindWindowExW(parent, None, cls, None)

    def entry(hwnd, title: str, surface: str, shown_by=None) -> dict | None:
        r = wintypes.RECT()
        if not hwnd or not user32.IsWindowVisible(shown_by or hwnd) or not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        if not _on_area((r.left, r.top, r.right, r.bottom), area):
            return None
        return {"hwnd": int(hwnd), "title": title, "process": "explorer.exe", "surface": surface,
                "rect": [r.left, r.top, r.right - r.left, r.bottom - r.top]}

    out = []
    for cls in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        tray = None
        while True:
            tray = user32.FindWindowExW(None, tray, cls, None)
            if not tray:
                break
            bar = child(tray, "Windows.UI.Composition.DesktopWindowContentBridge") or tray
            # The XAML child says it is hidden even while its buttons are on screen: the tray window decides.
            out.append(entry(bar, "Taskbar", "taskbar", shown_by=tray))
    if desktop:
        view, parent = None, None
        progman = user32.FindWindowExW(None, None, "Progman", None)
        view = child(progman, "SHELLDLL_DefView") if progman else None
        while not view:
            parent = user32.FindWindowExW(None, parent, "WorkerW", None)
            if not parent:
                break
            view = child(parent, "SHELLDLL_DefView")
        if view:
            out.append(entry(child(view, "SysListView32"), "Desktop", "desktop"))
    return [w for w in out if w]


def windows_above(hwnd: int) -> list[dict]:
    """The windows over this one (all of them when it isn't there), top first, in physical pixels: any that can be
    seen and takes clicks, also an always-on-top one ("floating") or a tool window."""
    if not IS_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    out: list[dict] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _l):
        if int(h) == int(hwnd or 0):
            return False
        ex = user32.GetWindowLongW(h, -20)
        if not user32.IsWindowVisible(h) or user32.IsIconic(h) or ex & 0x20:  # WS_EX_TRANSPARENT: clicks go through
            return True
        cloaked = ctypes.c_int(0)
        try:
            ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        except Exception:
            pass
        info = _window_info(h) if not cloaked.value else {}
        if not info or info["title"] in _OWN_OVERLAYS or info["rect"][2] < 8 or info["rect"][3] < 8:
            return True
        top = bool(ex & 0x8)  # WS_EX_TOPMOST
        out.append(dict(info, level=int(top), floating=top))
        return len(out) < 40

    user32.EnumWindows(cb, 0)
    return out


def window_at(px: float, py: float) -> dict:
    """The topmost real app window at a physical screen point (skipping
    Oculiz's overlays, tool windows, hidden and cloaked windows)."""
    if IS_MAC:
        from . import macos

        return macos.window_at(px, py)
    if not IS_WINDOWS:
        return {"title": "", "process": "", "rect": None, "hwnd": 0}
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[int] = []
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW, WS_EX_TRANSPARENT = 0x80, 0x20

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _l):
        if not user32.IsWindowVisible(h) or user32.IsIconic(h):
            return True
        ex = user32.GetWindowLongW(h, GWL_EXSTYLE)
        if ex & (WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT):
            return True
        r = wintypes.RECT()
        if not user32.GetWindowRect(h, ctypes.byref(r)):
            return True
        if not (r.left <= px < r.right and r.top <= py < r.bottom) or r.right - r.left < 120 or r.bottom - r.top < 80:
            return True
        cloaked = ctypes.c_int(0)
        try:
            ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        except Exception:
            pass
        if cloaked.value:
            return True
        n = user32.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(h, b, n + 1)
        if b.value in _OWN_OVERLAYS or not b.value or b.value == "Program Manager":
            return True
        found.append(int(h))
        return False  # EnumWindows goes top to bottom: the first hit is on top

    user32.EnumWindows(cb, 0)
    return _window_info(found[0]) if found else {"title": "", "process": "", "rect": None, "hwnd": 0}


def foreground_window() -> dict:
    """Title, process name and rect of the window the user is working in."""
    if IS_MAC:
        from . import macos

        return macos.foreground_window()
    if not IS_WINDOWS:
        return {"title": "", "process": "", "rect": None, "hwnd": 0}
    import ctypes

    hwnd = ctypes.windll.user32.GetForegroundWindow()
    if not hwnd:
        return {"title": "", "process": "", "rect": None, "hwnd": 0}
    return _window_info(hwnd)


def _window_info(hwnd: int) -> dict:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    process = ""
    pid = wintypes.DWORD()
    try:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            try:
                size = wintypes.DWORD(520)
                pbuf = ctypes.create_unicode_buffer(520)
                if k32.QueryFullProcessImageNameW(h, 0, pbuf, ctypes.byref(size)):
                    process = pbuf.value.replace("/", "\\").rsplit("\\", 1)[-1]
            finally:
                k32.CloseHandle(h)
    except Exception:
        pass
    # Jarvis (17 Dec 2026): the pid too. Without it every window looked like "no window" to the engine (entry's
    # _front_driver needs hwnd and pid), and the desktop driver's input, which the shell sends only to the app in front
    # by its pid, had nothing to aim at: on Windows the engine never once saw or touched the user's screen.
    return {
        "title": buf.value,
        "process": process,
        "app": process[:-4] if process.lower().endswith(".exe") else process,
        "rect": [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top],
        "hwnd": int(hwnd),
        "pid": int(pid.value or 0),
        # another app's overlay or tool window (always-on-top, click-through, never activated: an assistant's
        # overlay, a screen recorder's frame): never the app a task works in
        "overlay": bool(user32.GetWindowLongW(hwnd, -20) & (0x80 | 0x20 | 0x08000000)),
    }
