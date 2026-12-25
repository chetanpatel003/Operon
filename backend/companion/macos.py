"""Displays, the pointer, windows and the clipboard on macOS (pyobjc).

Everything is in macOS *points* in the global, top-left-origin space that
CoreGraphics, CGWindowList and Accessibility all share, which is also what
the Mac companion overlays use (they run at scale 1). Window dicts have the
same shape as on Windows ({title, process, rect:[x, y, w, h], hwnd}); here
`hwnd` is the CGWindow number and `pid` is added, which ax.py needs.

Windows carry the app's real name ("app"), its bundle id and its app id from
backend/apps.py ("process": "finder"), never a Windows process name (F12).

The front app is the owner of the frontmost normal window in CGWindowList's
z-order (F10): NSWorkspace.frontmostApplication goes stale in a process with
no AppKit run loop, which is what the backend is. Oculiz's own windows (its
type box, overlays) are never the front window: the user's app behind them is
(F21).
"""

from __future__ import annotations

import os

from .. import apps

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
WINDOW_TITLE: dict[int, str] = {}  # as the last window list had it (bug 60: which of two same-size windows)
POPUP_HWNDS: set[int] = set()


_BUNDLES: dict[int, str] = {}


def process_key(owner: str, bundle_id: str = "") -> str:
    """The app id Oculiz keys things on (backend/apps.py)."""
    return apps.for_mac(owner, bundle_id)


def bundle_id(pid: int) -> str:
    if pid in _BUNDLES:
        return _BUNDLES[pid]
    bid = ""
    try:
        from AppKit import NSRunningApplication

        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        bid = str(app.bundleIdentifier() or "") if app else ""
    except Exception:
        pass
    _BUNDLES[pid] = bid
    return bid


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
                      int(round(b.size.height)), did == main, _backing_scale(did, b.size.width)))
    found.sort(key=lambda m: (not m[4], m[0], m[1]))
    return [Monitor(i, x, y, w, h, s, p) for i, (x, y, w, h, p, s) in enumerate(found)]


def _backing_scale(did, width_pt: float) -> float:
    """Device pixels per point (2.0 on a Retina display)."""
    try:
        from Quartz import CGDisplayCopyDisplayMode, CGDisplayModeGetPixelWidth

        px = CGDisplayModeGetPixelWidth(CGDisplayCopyDisplayMode(did))
        return round(px / width_pt, 2) if px and width_pt else 1.0
    except Exception:
        return 1.0


def cursor_pos() -> tuple[int, int]:
    try:
        from Quartz import CGEventCreate, CGEventGetLocation

        p = CGEventGetLocation(CGEventCreate(None))
        return int(round(p.x)), int(round(p.y))
    except Exception:
        return (0, 0)


def window_infos(on_screen_only: bool = True) -> list:
    """CGWindowList's window dicts, front to back (all Spaces when not on_screen_only)."""
    from Quartz import (CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListExcludeDesktopElements,
                        kCGWindowListOptionAll, kCGWindowListOptionOnScreenOnly)

    opts = (kCGWindowListOptionOnScreenOnly if on_screen_only else kCGWindowListOptionAll) | kCGWindowListExcludeDesktopElements
    try:
        return list(CGWindowListCopyWindowInfo(opts, kCGNullWindowID) or [])
    except Exception:
        return []


def _list_windows() -> list[dict]:
    """On-screen windows, front to back."""
    return parse_windows(window_infos(), {os.getpid(), os.getppid()}, bundle_id)


def parse_windows(infos, own_pids: set[int], bundle_of=lambda pid: "") -> list[dict]:
    """Window dicts from CGWindowList's, front to back, without Oculiz's own
    windows and macOS's chrome. Pure apart from `bundle_of`."""
    own = set(own_pids)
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
            WINDOW_TITLE[num] = title
            bid = bundle_of(pid) or ""
            if apps.for_mac(owner, bid) in apps.OWN:
                continue  # Oculiz itself, however it was started (F21)
            out.append({"title": title or owner, "process": process_key(owner, bid), "rect": [x, y, ww, hh], "hwnd": num,
                        "pid": pid, "layer": int(w.get("kCGWindowLayer") or 0), "owner": owner, "bundle_id": bid,
                        "on_screen": bool(w.get("kCGWindowIsOnscreen", True))})
        except Exception:
            continue
    return out


def overlay_unseen(infos) -> bool:
    """None of Oculiz's own drawings on the screen would be in a picture taken now (NSWindowSharingNone is 0)."""
    return all(int(w.get("kCGWindowSharingState", 0) or 0) == 0 for w in infos
               if str(w.get("kCGWindowName") or "") in _OWN_OVERLAYS)


def floating_over(infos, own_pids: set[int], window: dict, point, bundle_of=lambda pid: "") -> list[int]:
    """The apps (pids) whose floating windows (above level 0) are over `window` at `point`, front first. macOS's own
    (the Dock, a notification) are in it: whether they have anything there is the caller's to ask. Oculiz's never are.
    It ends at the task app's own window: what is under its menu or dialog is not in the way."""
    mine, out = int(window.get("pid") or 0), []
    for w in infos:
        try:
            b, pid = w.get("kCGWindowBounds") or {}, int(w.get("kCGWindowOwnerPID") or 0)
            x, y = float(b.get("X", 0)), float(b.get("Y", 0))
            if not (x <= point[0] < x + float(b.get("Width", 0)) and y <= point[1] < y + float(b.get("Height", 0))):
                continue
            if int(w.get("kCGWindowLayer") or 0) <= 0 or pid == mine:
                break
            if pid in own_pids or pid in out or float(w.get("kCGWindowAlpha", 1) or 0) < 0.05 \
                    or str(w.get("kCGWindowName") or "") in _OWN_OVERLAYS \
                    or apps.for_mac(str(w.get("kCGWindowOwnerName") or ""), bundle_of(pid) or "") in apps.OWN:
                continue
            out.append(pid)
        except Exception:
            continue
    return out


def _public(w: dict, **extra) -> dict:
    # "app" is the real Mac name ("Finder"); "process" is Oculiz's internal key
    # ("explorer.exe"), which must never reach the model: it reads as Windows.
    return {"title": w["title"], "process": w["process"], "app": w.get("owner", ""), "bundle_id": w.get("bundle_id", ""),
            "rect": w["rect"], "hwnd": w["hwnd"], "pid": w["pid"], **extra}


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


def is_helper(w: dict) -> bool:
    """PR F (fix/chrome-read): a window an app keeps for itself, not one the user works in. Chrome keeps three: strips
    36-47 px tall, two of them above the top of the screen (subrole AXUnknown, no children). Off layer 0, under 100 px
    tall or 200 px wide, or wholly above the screen."""
    x, y, ww, hh = w["rect"]
    return w.get("layer", 0) != 0 or hh < 100 or ww < 200 or y + hh <= 0


def _strip_of(w: dict, big: dict) -> bool:
    """Is `w` a short strip across the top of `big`, a bigger window of the same app? Live, 19 Dec: Chrome in full
    screen keeps a 132 px window (title "Google Chrome") over its page's top, and it sometimes came first in the
    window list or was the focused window, so the engine bound to it and read 0 controls in a page of 75. A strip is
    as wide as the window below (a dialog is not), a quarter of its height at most, and starts at its top."""
    if w is big or w["pid"] != big["pid"] or w.get("layer", 0) != 0 or big.get("layer", 0) != 0:
        return False
    x, y, ww, hh = w["rect"]
    bx, by, bw, bh = big["rect"]
    return (bw * bh >= 3 * ww * hh and ww >= 0.9 * bw and abs(x - bx) <= 0.05 * bw and hh <= 0.25 * bh
            and by - 8 <= y and y + hh <= by + 0.3 * bh)


def main_window(w: dict, wins: list[dict]) -> dict:
    """`w`, or the bigger window of its app that it is a strip across the top of (the biggest, if several)."""
    bigs = [b for b in wins if not is_helper(b) and _strip_of(w, b)]
    return max(bigs, key=lambda b: b["rect"][2] * b["rect"][3]) if bigs else w


def app_behind(stack: list[dict], skip) -> dict | None:
    """The window the user was working in when Oculiz's own window (or another app's overlay) is in front: the first
    window behind it that `skip` doesn't name and that isn't a helper strip, as the whole window it is a strip of.
    Live, 19 Dec, in the real app (typing in the orb puts Oculiz in front): the stack was Chrome's 41 px helper above
    the screen, a second helper, the 132 px strip, then the page; the first window was taken, so every look read 0
    controls. Only when every window behind is a helper is the first one used, as before."""
    cands = [w for w in stack if isinstance(w, dict) and w.get("hwnd") and w.get("pid") and not skip(w)]
    for w in cands:
        if w.get("rect") and not is_helper(w):
            return main_window(w, cands)
    return cands[0] if cands else None


def _same_rect(a, b, slack: int = 4) -> bool:
    return bool(a and b) and all(abs(int(p) - int(q)) <= slack for p, q in zip(a, b))


def front_window(wins: list[dict], fallback: tuple[int, str] = (0, ""), focused: tuple | None = None) -> dict:
    """The user's active window: the frontmost normal window in z-order
    (F10), never Oculiz's own (already left out, F21). `fallback` (pid, name)
    is used only when no app window is on screen at all.

    PR F: `focused` (pid, rect) is the front app's AXFocusedWindow when it could be read; the CG window with that pid
    and those bounds wins. Otherwise the frontmost window that isn't a helper (is_helper); only then any layer-0
    window, as before. Either way, a strip across the top of the app's bigger window stands for that window
    (main_window)."""
    if focused and focused[0] and focused[1]:
        for w in wins:
            if w["layer"] == 0 and w["pid"] == focused[0] and _same_rect(w["rect"], focused[1]):
                return _public(main_window(w, wins))
    for w in wins:
        if not is_helper(w):
            return _public(main_window(w, wins))
    for w in wins:
        if w["layer"] == 0:
            return _public(w)
    pid, name = fallback
    if pid and apps.for_mac(name) not in apps.OWN:
        return {"title": name, "process": process_key(name, bundle_id(pid)), "app": name, "bundle_id": bundle_id(pid),
                "rect": None, "hwnd": 0, "pid": pid}
    return {"title": "", "process": "", "app": "", "rect": None, "hwnd": 0}


def _workspace_front() -> tuple[int, str]:
    try:
        from AppKit import NSWorkspace

        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        return (int(app.processIdentifier()), str(app.localizedName() or "")) if app else (0, "")
    except Exception:
        return (0, "")


def foreground_window() -> dict:
    wins = _list_windows()
    return front_window(wins, _workspace_front() if not any(w["layer"] == 0 for w in wins) else (0, ""))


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


_PLAIN = "public.utf8-plain-text"  # NSPasteboardTypeString
CLIPBOARD_TRIES, CLIPBOARD_WAIT_S = 6, 0.05  # another app may be writing to the pasteboard at that moment


def _pasteboard():
    """The user's clipboard, or None. Never under pytest: a test puts its own here."""
    import sys

    if "pytest" in sys.modules:
        return None
    from AppKit import NSPasteboard

    return NSPasteboard.generalPasteboard()


def get_clipboard() -> str | None:
    """The clipboard's text (for undo; "" when it holds none), or None when it can't be read."""
    try:
        pb = _pasteboard()
        if pb is None:
            return None
        text = pb.stringForType_(_PLAIN)
        return "" if text is None else str(text)
    except Exception:
        return None


def set_clipboard(text: str) -> bool:
    """`text` as the clipboard's only content. Cleared first, so nothing another app put there stays beside it (a
    browser's copy of its address bar adds a rich "title + link", which a chat then pastes instead). True only once it
    reads back the same; a pasteboard another app is using is tried again for a moment."""
    import time

    for n in range(CLIPBOARD_TRIES):
        if n:
            time.sleep(CLIPBOARD_WAIT_S)
        try:
            pb = _pasteboard()
            if pb is None:
                return False
            pb.clearContents()
            if pb.setString_forType_(text, _PLAIN) and str(pb.stringForType_(_PLAIN) or "") == text:
                return True
        except Exception:
            continue
    return False


def set_clipboard_image(png_path: str) -> bool:
    """A PNG onto the clipboard as a picture (the pasteboard's PNG type), so Cmd+V pastes it into a chat or a message."""
    try:
        from .platform import proc

        path = str(png_path).replace("\\", "\\\\").replace('"', '\\"')
        script = f'set the clipboard to (read (POSIX file "{path}") as \u00abclass PNGf\u00bb)'
        return proc.call(["/usr/bin/osascript", "-e", script], timeout=5).returncode == 0
    except Exception:
        return False


def permissions() -> dict:
    """What the companion needs on a Mac, and whether it has it. A permission that can't be read is None (the
    microphone: "unknown"), never False: "off" would send the user to turn on what may already be on. The reads are
    here and nowhere else in the backend (tests/permission_guard.py)."""
    return {"accessibility": accessibility_allowed(), "screen_recording": screen_recording_allowed(),
            "microphone": microphone_status()}


def accessibility_allowed() -> bool | None:
    """None: it couldn't be read. Never asks."""
    try:
        from ApplicationServices import AXIsProcessTrusted

        return bool(AXIsProcessTrusted())
    except Exception:
        return None


def screen_recording_allowed() -> bool | None:
    """None: it couldn't be read. Never asks."""
    try:
        from Quartz import CGPreflightScreenCaptureAccess

        return bool(CGPreflightScreenCaptureAccess())
    except Exception:
        return None


def microphone_status() -> str:
    """allowed, denied, undecided (never asked) or unknown (this Python can't tell)."""
    try:
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

        return {3: "allowed", 2: "denied", 1: "denied", 0: "undecided"}.get(
            int(AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)), "unknown")
    except Exception:
        return "unknown"


def request_microphone() -> bool:
    """Ask macOS for the microphone now, so its dialog shows at set-up and not at the first talk key (which needs
    Accessibility to be heard at all). Returns whether the request was made."""
    try:
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

        AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio, lambda granted: None)
        return True
    except Exception:
        return False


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
        from .platform import proc

        proc.spawn(["/usr/bin/open", url])
        return True
    except Exception:
        return False
