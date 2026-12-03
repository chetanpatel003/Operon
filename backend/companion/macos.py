"""Displays, the pointer, windows and the clipboard on macOS (pyobjc).

Everything is in macOS *points* in the global, top-left-origin space that
CoreGraphics, CGWindowList and Accessibility all share, which is also what
the Mac companion overlays use (they run at scale 1). Window dicts have the
same shape as on Windows ({title, process, rect:[x, y, w, h], hwnd}); here
`hwnd` is the CGWindow number and `pid` is added, which ax.py needs.

Process names are mapped to their Windows equivalents where Oculiz already
knows the app ("Microsoft Excel" → "excel.exe"), so skills, Experts and
everything keyed on the app work the same on both platforms.
"""

from __future__ import annotations

import os
import subprocess

# App name on a Mac → the name Oculiz uses for that app everywhere else.
_ALIASES = {
    "microsoft excel": "excel.exe", "microsoft word": "winword.exe", "microsoft powerpoint": "powerpnt.exe",
    "microsoft outlook": "outlook.exe", "microsoft onenote": "onenote.exe", "microsoft teams": "teams.exe",
    "code": "code.exe", "visual studio code": "code.exe", "cursor": "cursor.exe",
    "google chrome": "chrome.exe", "microsoft edge": "msedge.exe", "firefox": "firefox.exe", "brave browser": "brave.exe",
    "opera": "opera.exe", "vivaldi": "vivaldi.exe", "arc": "arc.exe",
    "finder": "explorer.exe", "system settings": "systemsettings.exe", "system preferences": "systemsettings.exe",
    "terminal": "windowsterminal.exe", "iterm2": "windowsterminal.exe", "pycharm": "pycharm64.exe",
    "intellij idea": "idea64.exe", "webstorm": "webstorm64.exe", "android studio": "studio64.exe", "xcode": "xcode.app",
    "figma": "figma.exe", "notion": "notion.exe", "obsidian": "obsidian.exe", "slack": "slack.exe", "zoom.us": "zoom.exe",
    "adobe photoshop 2025": "photoshop.exe", "adobe photoshop 2026": "photoshop.exe", "adobe illustrator": "illustrator.exe",
    "tableau": "tableau.exe", "quickbooks": "qbw.exe", "tallyprime": "tallyprime.exe", "github desktop": "githubdesktop.exe",
    "notes": "notes.app", "pages": "pages.app", "numbers": "numbers.app", "keynote": "keynote.app", "safari": "safari.app",
    "mail": "mail.app", "calendar": "calendar.app",
}
# Never "the window the user means": Oculiz itself and macOS's own chrome.
_SKIP_OWNERS = {"Oculiz", "oculiz", "oculiz-backend", "Window Server", "Dock", "Control Center", "Notification Center",
                "SystemUIServer", "Spotlight", "WindowManager", "TextInputMenuAgent", "Wallpaper", "loginwindow",
                "screencaptureui", "AutoFill"}
_OWN_OVERLAYS = {"Oculiz Companion", "Oculiz Overlay", "Oculiz Quick Panel"}
# Window levels (CGWindowLayer): 0 = normal app windows; menus and popovers float above.
_POPUP_LAYERS = {3, 8, 19, 101, 102}

# CGWindow number → owning pid, for ax.py (filled whenever windows are listed).
WINDOW_PID: dict[int, int] = {}
WINDOW_RECT: dict[int, list[int]] = {}
POPUP_HWNDS: set[int] = set()


def process_key(owner: str) -> str:
    n = (owner or "").strip()
    return _ALIASES.get(n.lower(), (n.lower() + ".app") if n else "")


def monitors():
    from Quartz import CGDisplayBounds, CGGetActiveDisplayList, CGMainDisplayID

    from .displays import Monitor

    try:
        err, ids, count = CGGetActiveDisplayList(16, None, None)
    except Exception:
        return []
    if err or not ids:
        return []
    main = CGMainDisplayID()
    found = []
    for did in list(ids)[:count]:
        b = CGDisplayBounds(did)
        found.append((int(round(b.origin.x)), int(round(b.origin.y)), int(round(b.size.width)),
                      int(round(b.size.height)), did == main))
    found.sort(key=lambda m: (not m[4], m[0], m[1]))
    return [Monitor(i, x, y, w, h, 1.0, p) for i, (x, y, w, h, p) in enumerate(found)]


def cursor_pos() -> tuple[int, int]:
    try:
        from Quartz import CGEventCreate, CGEventGetLocation

        p = CGEventGetLocation(CGEventCreate(None))
        return int(round(p.x)), int(round(p.y))
    except Exception:
        return (0, 0)


def _list_windows() -> list[dict]:
    """On-screen windows, front to back."""
    from Quartz import (CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListExcludeDesktopElements,
                        kCGWindowListOptionOnScreenOnly)

    try:
        infos = CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements,
                                           kCGNullWindowID) or []
    except Exception:
        return []
    own = {os.getpid(), os.getppid()}
    out = []
    for w in infos:
        try:
            owner = str(w.get("kCGWindowOwnerName") or "")
            pid = int(w.get("kCGWindowOwnerPID") or 0)
            if pid in own or owner in _SKIP_OWNERS:
                continue
            b = w.get("kCGWindowBounds") or {}
            x, y, ww, hh = int(b.get("X", 0)), int(b.get("Y", 0)), int(b.get("Width", 0)), int(b.get("Height", 0))
            if ww < 8 or hh < 8 or float(w.get("kCGWindowAlpha", 1) or 0) < 0.05:
                continue
            title = str(w.get("kCGWindowName") or "")
            if title in _OWN_OVERLAYS:
                continue
            num = int(w.get("kCGWindowNumber") or 0)
            WINDOW_PID[num] = pid
            WINDOW_RECT[num] = [x, y, ww, hh]
            out.append({"title": title or owner, "process": process_key(owner), "rect": [x, y, ww, hh], "hwnd": num,
                        "pid": pid, "layer": int(w.get("kCGWindowLayer") or 0), "owner": owner})
        except Exception:
            continue
    return out


def _public(w: dict, **extra) -> dict:
    # "app" is the real Mac name ("Finder"); "process" is Oculiz's internal key
    # ("explorer.exe"), which must never reach the model: it reads as Windows.
    return {"title": w["title"], "process": w["process"], "app": w.get("owner", ""), "rect": w["rect"],
            "hwnd": w["hwnd"], "pid": w["pid"], **extra}


def _overlap(rect, area) -> int:
    x, y, w, h = rect
    ax, ay, aw, ah = area
    ix = max(0, min(x + w, ax + aw) - max(x, ax))
    iy = max(0, min(y + h, ay + ah) - max(y, ay))
    return ix * iy


def window_at(px: float, py: float) -> dict:
    for w in _list_windows():
        x, y, ww, hh = w["rect"]
        if w["layer"] == 0 and ww >= 120 and hh >= 80 and x <= px < x + ww and y <= py < y + hh:
            return _public(w)
    return {"title": "", "process": "", "rect": None, "hwnd": 0}


def foreground_window() -> dict:
    try:
        from AppKit import NSWorkspace

        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        pid = int(app.processIdentifier()) if app else 0
        name = str(app.localizedName() or "") if app else ""
    except Exception:
        pid, name = 0, ""
    for w in _list_windows():
        if w["pid"] == pid and w["layer"] == 0:
            return _public(w)
    if pid:
        return {"title": name, "process": process_key(name), "app": name, "rect": None, "hwnd": 0, "pid": pid}
    return {"title": "", "process": "", "rect": None, "hwnd": 0}


def app_windows(area: tuple[int, int, int, int], limit: int = 3) -> list[dict]:
    ax, ay, aw, ah = area
    out = []
    for w in _list_windows():
        if w["layer"] != 0 or _overlap(w["rect"], area) < 0.08 * aw * ah:
            continue
        out.append(_public(w))
        if len(out) >= limit:
            break
    return out


def popup_windows(area: tuple[int, int, int, int], limit: int = 2) -> list[dict]:
    """Open menus, dropdowns and popovers on this display (they float above app windows)."""
    ax, ay, aw, ah = area
    out = []
    for w in _list_windows():
        if w["layer"] not in _POPUP_LAYERS:
            continue
        x, y, ww, hh = w["rect"]
        if _overlap(w["rect"], area) < 24 * 12 or ww * hh > 0.6 * aw * ah:
            continue
        POPUP_HWNDS.add(w["hwnd"])
        out.append(_public(w, popup=True))
        if len(out) >= limit:
            break
    return out


def set_clipboard(text: str) -> bool:
    try:
        return subprocess.run(["/usr/bin/pbcopy"], input=text.encode("utf-8"), timeout=3).returncode == 0
    except Exception:
        return False


def permissions() -> dict:
    """What the companion needs on a Mac, and whether it has it."""
    ax = screen = False
    try:
        from ApplicationServices import AXIsProcessTrusted

        ax = bool(AXIsProcessTrusted())
    except Exception:
        pass
    try:
        from Quartz import CGPreflightScreenCaptureAccess

        screen = bool(CGPreflightScreenCaptureAccess())
    except Exception:
        pass
    return {"accessibility": ax, "screen_recording": screen}


SETTINGS_PANES = {
    "accessibility": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "screen_recording": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    "microphone": "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
}


def open_settings(pane: str) -> bool:
    url = SETTINGS_PANES.get(pane)
    if not url:
        return False
    try:
        subprocess.Popen(["/usr/bin/open", url])
        return True
    except Exception:
        return False
