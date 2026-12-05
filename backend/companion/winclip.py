"""The Windows clipboard, through ctypes (moved from session.py in phase 2;
reached only through the platform layer's input("clipboard"))."""

from __future__ import annotations

import time


def set_clipboard(text: str) -> bool:
    import ctypes
    from ctypes import wintypes

    user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    data = (text + "\0").encode("utf-16-le")
    for _ in range(10):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.03)
    else:
        return False
    try:
        user32.EmptyClipboard()
        h = k32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        p = k32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k32.GlobalUnlock(h)
        user32.SetClipboardData(13, h)  # CF_UNICODETEXT
        return True
    finally:
        user32.CloseClipboard()
