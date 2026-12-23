"""The Windows clipboard, through ctypes (moved from session.py in phase 2;
reached only through the platform layer's input("clipboard"))."""

from __future__ import annotations

import time


_API: dict = {}
OPEN_TRIES, OPEN_WAIT_S = 30, 0.03  # up to ~1 s: an app that just copied (Edge, after Ctrl+C) may hold it a moment


def _api():
    """user32/kernel32 with every prototype declared once. Live, 23 Dec: a handle above 2**31 overflowed GlobalUnlock
    (no argtypes), so reading the clipboard raised and writing it returned True with nothing set: Oculiz could never
    make sure a copied link was on the clipboard (it pasted nothing into WhatsApp)."""
    if not _API:
        import ctypes
        from ctypes import wintypes

        u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
        k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
        k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
        k.GlobalUnlock.argtypes, k.GlobalUnlock.restype = [wintypes.HGLOBAL], wintypes.BOOL
        k.GlobalFree.argtypes, k.GlobalFree.restype = [wintypes.HGLOBAL], wintypes.HGLOBAL
        u.OpenClipboard.argtypes, u.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
        u.CloseClipboard.argtypes, u.CloseClipboard.restype = [], wintypes.BOOL
        u.EmptyClipboard.argtypes, u.EmptyClipboard.restype = [], wintypes.BOOL
        u.GetClipboardData.argtypes, u.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
        u.SetClipboardData.argtypes, u.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
        _API.update(u=u, k=k, ctypes=ctypes)
    return _API["u"], _API["k"], _API["ctypes"]


def _open(u) -> bool:
    for _ in range(OPEN_TRIES):
        if u.OpenClipboard(None):
            return True
        time.sleep(OPEN_WAIT_S)
    return False


def _put(fmt: int, data: bytes) -> bool:
    """`data` onto the clipboard as `fmt`, replacing what's there; True only when Windows took it."""
    u, k, ctypes = _api()
    if not _open(u):
        return False
    try:
        h = k.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not h:
            return False
        p = k.GlobalLock(h)
        if not p:
            k.GlobalFree(h)
            return False
        ctypes.memmove(p, data, len(data))
        k.GlobalUnlock(h)
        u.EmptyClipboard()
        if not u.SetClipboardData(fmt, h):
            k.GlobalFree(h)  # still ours: Windows didn't take it
            return False
        return True
    finally:
        u.CloseClipboard()


def set_clipboard(text: str) -> bool:
    return _put(13, (text + "\0").encode("utf-16-le"))  # CF_UNICODETEXT


def get_clipboard() -> str | None:
    """The clipboard's text ("" when it holds no text), or None when it can't be read."""
    u, k, ctypes = _api()
    if not _open(u):
        return None
    try:
        h = u.GetClipboardData(13)  # CF_UNICODETEXT
        if not h:
            return ""
        p = k.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def set_clipboard_image(png_path: str) -> bool:
    """A picture onto the clipboard as a bitmap (CF_DIB), so Ctrl+V pastes it into a chat, an email or a document.
    The user, 20 Dec: "take a screenshot and send it to Chetan on WhatsApp" went through WhatsApp's file picker and
    got lost; pasting the picture into the chat is the way people do it."""
    import io

    try:
        from PIL import Image

        with Image.open(png_path) as im:
            buf = io.BytesIO()
            im.convert("RGB").save(buf, "BMP")
        data = buf.getvalue()[14:]  # a DIB is a BMP file without its 14-byte file header
    except Exception:
        return False
    return _put(8, data)  # CF_DIB
