"""On-demand screen capture — never continuous, never background. A
screenshot is only ever taken at the moment a query is actually being
made (voice session start, or a user-checked "include screen" box on a
typed query), and only ever sent to a model if the request's own wording
indicates it's needed (see router.NEEDS_SCREEN). Nothing is captured
silently in between. Matches PRD 8.2 / 9.6 / Engineering Spec 3.3-3.4.
"""

from __future__ import annotations

import base64
import io
import sys

from PIL import ImageGrab

MAX_LONG_EDGE = 1568  # matches Claude's documented ideal max image dimension

PERMISSION_HELP = (
    "Screen Recording permission is off for Oculiz. Turn it on in System Settings → "
    "Privacy & Security → Screen & System Audio Recording, then quit and reopen Oculiz."
)


def capture_permitted() -> bool:
    """Whether this process may capture the screen. macOS only: asks
    CoreGraphics (CGPreflightScreenCaptureAccess) rather than trying a grab
    and inspecting the result — without the grant, `screencapture` (what
    PIL.ImageGrab shells out to) doesn't fail, it silently returns a
    wallpaper-only image, and the OS shows its "would like to record this
    computer's screen" alert on every launch. Other platforms: always True."""
    if sys.platform != "darwin":
        return True
    try:
        import ctypes
        import ctypes.util

        cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        return bool(cg.CGPreflightScreenCaptureAccess())
    except Exception:
        return True  # can't tell — don't block capture on a preflight failure


def request_permission() -> bool:
    """Ask macOS for Screen Recording access (CGRequestScreenCaptureAccess).

    Preflight only *checks*; it never adds the app to System Settings'
    Screen Recording list. The request does: the first time, macOS shows its
    own prompt and lists the app so the user has a switch to turn on. Later
    calls just return the current state. The grant only takes effect after
    the app is restarted. Other platforms: always True."""
    if sys.platform != "darwin":
        return True
    try:
        import ctypes
        import ctypes.util

        cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
        cg.CGRequestScreenCaptureAccess.restype = ctypes.c_bool
        return bool(cg.CGRequestScreenCaptureAccess())
    except Exception:
        return False


def _mac_cursor_display_bbox() -> tuple[int, int, int, int] | None:
    import ctypes
    import ctypes.util

    class CGPoint(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    class CGSize(ctypes.Structure):
        _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

    class CGRect(ctypes.Structure):
        _fields_ = [("origin", CGPoint), ("size", CGSize)]

    cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
    cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
    cg.CGEventCreate.restype = ctypes.c_void_p
    cg.CGEventCreate.argtypes = [ctypes.c_void_p]
    cg.CGEventGetLocation.restype = CGPoint
    cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
    cg.CGGetDisplaysWithPoint.restype = ctypes.c_int32
    cg.CGGetDisplaysWithPoint.argtypes = [
        CGPoint, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)
    ]
    cg.CGDisplayBounds.restype = CGRect
    cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
    cf.CFRelease.argtypes = [ctypes.c_void_p]

    event = cg.CGEventCreate(None)
    if not event:
        return None
    try:
        point = cg.CGEventGetLocation(event)  # global display coords, points, origin top-left
    finally:
        cf.CFRelease(event)
    display = ctypes.c_uint32(0)
    count = ctypes.c_uint32(0)
    if cg.CGGetDisplaysWithPoint(point, 1, ctypes.byref(display), ctypes.byref(count)) != 0 or count.value == 0:
        return None
    r = cg.CGDisplayBounds(display.value)
    left, top = int(r.origin.x), int(r.origin.y)
    return (left, top, left + int(r.size.width), top + int(r.size.height))


def _win_cursor_display_bbox() -> tuple[int, int, int, int] | None:
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32 = ctypes.windll.user32
    user32.MonitorFromPoint.restype = ctypes.c_void_p
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
    # Physical pixels, matching what Pillow's all-screens grab uses — without
    # this, a scaled (e.g. 150%) display reports virtualized coordinates.
    set_ctx = getattr(user32, "SetThreadDpiAwarenessContext", None)
    previous = set_ctx(ctypes.c_void_p(-4)) if set_ctx else None  # PER_MONITOR_AWARE_V2
    try:
        pt = wintypes.POINT()
        if not user32.GetCursorPos(ctypes.byref(pt)):
            return None
        monitor = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        rc = info.rcMonitor
        return (rc.left, rc.top, rc.right, rc.bottom)
    finally:
        if set_ctx and previous:
            set_ctx(previous)


def cursor_display_bbox() -> tuple[int, int, int, int] | None:
    """(left, top, right, bottom) of the display the mouse cursor is on, in
    the coordinate space ImageGrab.grab(bbox=...) expects on this OS — or
    None if it can't be determined (callers then grab the primary screen).
    Guide mode captures this display because a user asking for guidance is
    pointing at their work, which isn't always on the primary monitor."""
    try:
        if sys.platform == "darwin":
            return _mac_cursor_display_bbox()
        if sys.platform == "win32":
            return _win_cursor_display_bbox()
    except Exception:
        return None
    return None


def _frontmost_label() -> str:
    from .live import _active_window_title

    return _active_window_title()


def _encode(img) -> str:
    w, h = img.size
    scale = min(1.0, MAX_LONG_EDGE / max(w, h))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=82)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def capture_for_guide() -> tuple[str | None, str]:
    """Guide mode's one screenshot per sent message: the display under the
    cursor, as base64 JPEG, plus the frontmost app's name as a label.
    Returns (None, "") when capture isn't permitted or fails — never raises,
    so the message still goes through (with a notice) instead of erroring."""
    if not capture_permitted():
        return None, ""
    bbox = cursor_display_bbox()
    try:
        if bbox and sys.platform == "win32":
            img = ImageGrab.grab(bbox=bbox, all_screens=True)
        else:
            img = ImageGrab.grab(bbox=bbox)
    except Exception:
        return None, ""
    try:
        label = _frontmost_label()
    except Exception:
        label = ""
    return _encode(img), label


def capture_screenshot_b64() -> str | None:
    """Returns a base64-encoded JPEG of the primary screen, or None if
    capture fails (e.g. no display available) or isn't permitted."""
    if not capture_permitted():
        return None
    try:
        img = ImageGrab.grab()
    except Exception:
        return None

    w, h = img.size
    scale = min(1.0, MAX_LONG_EDGE / max(w, h))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)))

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=82)
    return base64.b64encode(buf.getvalue()).decode("ascii")
