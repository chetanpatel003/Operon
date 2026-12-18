"""Windows' own Wi-Fi and Bluetooth switches (Windows.Devices.Radios), called directly: the same as the buttons in Quick
Settings. Before this, Oculiz could only open the settings page and leave the switch to the user."""

from __future__ import annotations

import time
from ctypes import c_int32, c_uint32

from .winrt import Obj, WinRTError, statics

CLASS = "Windows.Devices.Radios.Radio"
IID_STATICS = "{5FB6A12E-67CB-46AE-AAE9-65919F86EFF4}"
KINDS = {"wifi": 1, "bluetooth": 3}
ON, OFF, ALLOWED = 1, 2, 1
SETTLE_S = 4.0


def _radio(name: str) -> tuple[Obj, Obj]:
    s = statics(CLASS, IID_STATICS)
    view = s.obj(6).wait().obj(8)
    for i in range(view.num(7, c_uint32) if view else 0):
        r = view.obj(6, (c_uint32, i))
        if r.num(11, c_int32) == KINDS[name]:
            return s, r
    raise WinRTError("missing")


def read(name: str) -> str:
    """on | off. WinRTError("missing"): this PC has no such radio."""
    return "on" if _radio(name)[1].num(9, c_int32) == ON else "off"


def write(name: str, value: str) -> None:
    s, r = _radio(name)
    if s.obj(9).wait().num(8, c_int32) != ALLOWED:
        raise WinRTError("not allowed")
    want = ON if value == "on" else OFF
    if r.obj(6, (c_int32, want)).wait().num(8, c_int32) != ALLOWED:
        raise WinRTError("not allowed")
    end = time.monotonic() + SETTLE_S
    while r.num(9, c_int32) != want:
        if time.monotonic() > end:
            raise WinRTError("no change")
        time.sleep(0.1)
