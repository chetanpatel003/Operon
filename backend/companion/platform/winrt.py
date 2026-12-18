"""Calling Windows' WinRT APIs directly, through ctypes: the media controls (win_media.py) and the Wi-Fi and Bluetooth
switches (win_radio.py).

Each interface is called by its published layout (the method order in C:\\Windows\\System32\\WinMetadata), so there is no
package to add and no program to start. A call takes milliseconds; the PowerShell bridge this replaces took about two
seconds a command."""

from __future__ import annotations

import ctypes
import time
from ctypes import POINTER, byref, c_int32, c_uint32, c_void_p

IID_ASYNC_INFO = "{00000036-0000-0000-C000-000000000046}"
CALL_S = 4.0  # one call


class WinRTError(Exception):
    pass


class _GUID(ctypes.Structure):
    _fields_ = [("a", c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


def _guid(text: str) -> _GUID:
    g = _GUID()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), byref(g))
    return g


def _call(obj: c_void_p, index: int, types: tuple, *args) -> None:
    """One method of a WinRT object. Raises WinRTError when it answers with a failure."""
    table = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    hr = ctypes.WINFUNCTYPE(c_int32, c_void_p, *types)(table[index])(obj, *args)
    if hr < 0:
        raise WinRTError(f"0x{hr & 0xFFFFFFFF:08X}")


class Obj:
    """A WinRT object that is released when Python lets go of it."""

    def __init__(self, ptr: c_void_p) -> None:
        self.p = ptr

    def __del__(self) -> None:
        if self.p:
            table = ctypes.cast(self.p, POINTER(POINTER(c_void_p))).contents
            ctypes.WINFUNCTYPE(c_uint32, c_void_p)(table[2])(self.p)
            self.p = None

    def obj(self, index: int, *given) -> "Obj | None":
        """A method whose result is another object. given: (type, value) pairs."""
        out = c_void_p()
        _call(self.p, index, (*[t for t, _ in given], POINTER(c_void_p)), *[v for _, v in given], byref(out))
        return Obj(out) if out else None

    def num(self, index: int, kind):
        out = kind()
        _call(self.p, index, (POINTER(kind),), byref(out))
        return out.value

    def text(self, index: int) -> str:
        out = c_void_p()
        _call(self.p, index, (POINTER(c_void_p),), byref(out))
        rt = ctypes.windll.combase
        rt.WindowsGetStringRawBuffer.restype = ctypes.c_wchar_p
        rt.WindowsGetStringRawBuffer.argtypes = [c_void_p, c_void_p]
        rt.WindowsDeleteString.argtypes = [c_void_p]
        try:
            return rt.WindowsGetStringRawBuffer(out, None) or ""
        finally:
            rt.WindowsDeleteString(out)

    def wait(self) -> "Obj":
        """Wait for an async operation to finish; the operation itself (its result is method 8)."""
        info = c_void_p()
        _call(self.p, 0, (c_void_p, POINTER(c_void_p)), byref(_guid(IID_ASYNC_INFO)), byref(info))
        status, end = Obj(info), time.monotonic() + CALL_S
        while True:
            s = status.num(7, c_int32)
            if s == 1:
                return self
            if s != 0 or time.monotonic() > end:
                raise WinRTError("no answer")
            time.sleep(0.004)


def statics(cls: str, iid: str) -> Obj:
    """The static methods of a WinRT class (its interface `iid`). The thread joins WinRT first."""
    rt = ctypes.windll.combase
    rt.RoInitialize(1)  # this thread only; already done is fine
    name = c_void_p()
    rt.WindowsCreateString(ctypes.c_wchar_p(cls), len(cls), byref(name))
    factory = c_void_p()
    try:
        hr = rt.RoGetActivationFactory(name, byref(_guid(iid)), byref(factory))
    finally:
        rt.WindowsDeleteString(name)
    if ctypes.c_int32(hr).value < 0 or not factory:
        raise WinRTError(f"no {cls}")
    return Obj(factory)
