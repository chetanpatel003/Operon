"""Phase 7.2 (f): settings recipes. The Files model writes
`oculiz setting NAME VALUE`; Oculiz runs one of these fixed recipes, never
the model's text. Each recipe reads the current value first (kept for
"undo that") and then writes the new one.

    recipe       macOS                                     Windows
    dark_mode    osascript: System Events' appearance      registry Themes\\Personalize (apps and system)
                 preferences                               + a settings broadcast
    volume       osascript: set volume output volume       Core Audio (IAudioEndpointVolume, comtypes)
    wallpaper    osascript: System Events, the current     SystemParametersInfo(SPI_SETDESKWALLPAPER)
                 Space only (said when there are others)

Dropped: do_not_disturb (no public API on either system).

Only this module (the platform layer) touches the system. Tests, the fake
brain and the smoke check never do: they get FakeRunner (`install`, and
`default_runner` picks it whenever OCULIZ_FAKE_BRAIN=1).
"""

from __future__ import annotations

import ctypes
import os
import plistlib
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path


class RecipeError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Recipe:
    name: str
    label: str       # in words: "dark mode"
    values: str      # what it takes, for the model and refusals


RECIPES = {
    "dark_mode": Recipe("dark_mode", "dark mode", "on or off"),
    "volume": Recipe("volume", "the volume", "0 to 100"),
    "mute": Recipe("mute", "the sound's mute", "on or off"),
    "wallpaper": Recipe("wallpaper", "the wallpaper", "a picture's path"),
    # Phase 9, P6
    "brightness": Recipe("brightness", "the screen brightness", "0 to 100, up or down"),
    "bluetooth": Recipe("bluetooth", "Bluetooth", "on or off"),
    "wifi": Recipe("wifi", "Wi-Fi", "on or off"),
    "night_shift": Recipe("night_shift", "Night Shift", "on or off"),
    "keep_awake": Recipe("keep_awake", "keeping the computer awake", "minutes, 0 to stop"),
    "lock_screen": Recipe("lock_screen", "the screen lock", "now"),
    # Jarvis: which screens show the desktop (Windows' Win+P choices), through SetDisplayConfig
    "display": Recipe("display", "which screens are used",
                      "pc_only (this screen only), duplicate, extend, or second_only (the other monitor only)"),
}
DEVICE = ("brightness", "bluetooth", "wifi", "night_shift", "display")
DISPLAY_MODES = {"pc_only": 0x1, "duplicate": 0x2, "extend": 0x4, "second_only": 0x8}  # SDC_TOPOLOGY_*
_DISPLAY_WORDS = {
    "pc_only": ("pc_only", "pc", "internal", "laptop", "laptop_only", "this_screen", "main_only", "built_in",
                "pc_screen_only", "only_laptop"),
    "duplicate": ("duplicate", "clone", "mirror", "same"),
    "extend": ("extend", "extended", "both", "two", "dual"),
    "second_only": ("second_only", "second", "external", "monitor", "monitor_only", "external_only",
                    "second_screen_only", "projector", "projector_only", "tv", "only_monitor", "other"),
}
STEP_PERCENT = 15  # "brighter", "dimmer"
KEEP_AWAKE_MAX = 24 * 60
DROPPED = {
    "do_not_disturb": "I can't change Do Not Disturb: the system doesn't let apps do that. "
                      "You can switch it in Control Center.",
    "firewall": "Changing the firewall needs an administrator, so I can't. You can do it in your security settings.",
    "users": "Changing user accounts needs an administrator, so I can't.",
}
_ALIASES = {"dark": "dark_mode", "darkmode": "dark_mode", "appearance": "dark_mode", "theme": "dark_mode",
            "sound": "volume", "output_volume": "volume", "background": "wallpaper",
            "desktop_background": "wallpaper", "desktop_picture": "wallpaper", "dnd": "do_not_disturb",
            "focus": "do_not_disturb", "wi_fi": "wifi", "wireless": "wifi", "bt": "bluetooth",
            "night_light": "night_shift", "nightshift": "night_shift", "nightlight": "night_shift",
            "screen_brightness": "brightness", "user": "users", "accounts": "users",
            "displays": "display", "screens": "display", "monitors": "display", "projection": "display",
            "project": "display", "display_mode": "display"}
_ON = {"on", "true", "yes", "1", "dark", "enable", "enabled"}
_OFF = {"off", "false", "no", "0", "light", "disable", "disabled"}


def recipe_name(name: str) -> str:
    n = (name or "").strip().lower().replace("-", "_").replace(" ", "_")
    return _ALIASES.get(n, n)


_UP_WORDS = ("up", "brighter", "louder", "increase", "raise", "+")
_DOWN_WORDS = ("down", "dimmer", "darker", "quieter", "softer", "decrease", "lower", "dim", "-")


def _step(v: str) -> str:
    """"up", "down", "+20" or "-10" for a change from where it is now; "" for a plain number."""
    low = v.lower().replace(" ", "").rstrip("%")
    if low in _UP_WORDS:
        return "up"
    if low in _DOWN_WORDS:
        return "down"
    m = re.fullmatch(r"([+-]|up|down)(?:by)?(\d{1,3})", low)
    return ("-" if m.group(1) in ("-", "down") else "+") + str(min(100, int(m.group(2)))) if m else ""


def stepped(old: str, value: str) -> str:
    """Where `value` (maybe a step) lands from `old`, 0 to 100."""
    if value in ("up", "down"):
        value = f"{'+' if value == 'up' else '-'}{STEP_PERCENT}"
    return str(max(0, min(100, int(old) + int(value)))) if value[:1] in "+-" else value


def normalise(name: str, value: str) -> str:
    """The recipe's value in its one spelling ("on", "30", an absolute path), or RecipeError."""
    v = (value or "").strip().strip("\"'")
    if name == "dark_mode":
        if v.lower() in _ON:
            return "on"
        if v.lower() in _OFF:
            return "off"
        raise RecipeError("invalid", "Dark mode is on or off.")
    if name == "volume" and _step(v):
        return _step(v)
    if name == "volume":
        try:
            n = round(float(v.rstrip("%")))
        except ValueError:
            raise RecipeError("invalid", "The volume is a number from 0 to 100, or up or down.") from None
        if not 0 <= n <= 100:
            raise RecipeError("invalid", "The volume is a number from 0 to 100.")
        return str(n)
    if name == "brightness":
        if _step(v):
            return _step(v)
        try:
            n = round(float(v.rstrip("%")))
        except ValueError:
            raise RecipeError("invalid", "Brightness is a number from 0 to 100, or up or down.") from None
        if not 0 <= n <= 100:
            raise RecipeError("invalid", "Brightness is a number from 0 to 100, or up or down.")
        return str(n)
    if name in ("bluetooth", "wifi", "night_shift", "mute"):
        if v.lower() in _ON - {"dark"}:
            return "on"
        if v.lower() in _OFF - {"light"}:
            return "off"
        raise RecipeError("invalid", f"{RECIPES[name].label} is on or off.")
    if name == "keep_awake":
        if v.lower() in ("off", "stop", "0"):
            return "0"
        if not v.isdigit() or not 1 <= int(v) <= KEEP_AWAKE_MAX:
            raise RecipeError("invalid", "Tell me how many minutes, up to a day.")
        return str(int(v))
    if name == "lock_screen":
        return "locked"
    if name == "display":
        w = v.lower().replace("-", "_").replace(" ", "_")
        for mode, words in _DISPLAY_WORDS.items():
            if w in words:
                return mode
        raise RecipeError("invalid", "Displays: this screen only, duplicate, extend, or the other monitor only.")
    if name == "wallpaper":
        if not v:
            raise RecipeError("invalid", "Which picture?")
        return os.path.normpath(os.path.expanduser(v))
    raise RecipeError("unknown", f"I can't change {name}.")


class Runner:
    """Reads and writes one setting. `other_spaces`: the Mac has more than one Space."""

    def read(self, name: str) -> str:
        raise NotImplementedError

    def write(self, name: str, value: str) -> None:
        raise NotImplementedError

    def other_spaces(self) -> bool:
        return False


class FakeRunner(Runner):
    """Tests, the fake brain and the smoke check: values in memory, every call logged."""

    def __init__(self, values: dict | None = None, spaces: int = 1, fail: str = "") -> None:
        self.values = {"dark_mode": "off", "volume": "50", "mute": "off", "wallpaper": "/System/Library/Desktop Pictures/Default.heic",
                       "brightness": "50", "bluetooth": "on", "wifi": "on", "night_shift": "off", "keep_awake": "0",
                       "lock_screen": "unlocked", "display": "extend", **(values or {})}
        self.log: list[tuple[str, str, str]] = []
        self.spaces, self.fail = spaces, fail

    def read(self, name: str) -> str:
        self.log.append(("read", name, ""))
        return self.values[name]

    def write(self, name: str, value: str) -> None:
        if self.fail == name:
            raise RecipeError("failed", "That didn't work.")
        self.log.append(("write", name, value))
        self.values[name] = value

    def other_spaces(self) -> bool:
        return self.spaces > 1


# -- P6: keep awake and lock ---------------------------------------------------------------------------
_awake: tuple | None = None  # (what holds the computer awake, the minutes asked, when it ends)


def _awake_read() -> str:
    if _awake is None or _awake[0].poll() is not None or time.time() >= _awake[2]:
        return "0"
    return str(_awake[1])


def _awake_write(minutes: str, begin) -> None:
    """Release what holds it now, then hold it for `minutes` (begin(seconds) -> a handle)."""
    global _awake
    if _awake is not None:
        _awake[0].terminate()
        _awake = None
    n = int(minutes)
    if n:
        _awake = (begin(n * 60), n, time.time() + n * 60)


def _read_common(name: str, os_name: str) -> str | None:
    if name == "keep_awake":
        return _awake_read()
    if name == "lock_screen":
        return "unlocked"
    return None


class _WinAwake:
    """Windows' own "stay awake" request, held by one thread until it ends or is released."""

    def __init__(self, seconds: int) -> None:
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._hold, args=(seconds,), daemon=True)
        self._t.start()

    def _hold(self, seconds: int) -> None:
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000002)
        self._stop.wait(seconds)
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)

    def poll(self):
        return None if self._t.is_alive() else 0

    def terminate(self):
        self._stop.set()


# -- macOS: the screen and Bluetooth (private frameworks: no public command exists) ----------------------
def _mac_lib(path: str):
    try:
        return ctypes.CDLL(path)
    except OSError as e:
        raise RecipeError("unsupported", "I can't change that on this Mac.") from e


def _main_display() -> int:
    return _mac_lib("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics").CGMainDisplayID()


def _mac_brightness(value: str | None = None) -> str:
    lib = _mac_lib("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
    if value is None:
        out = ctypes.c_float()
        if lib.DisplayServicesGetBrightness(_main_display(), ctypes.byref(out)) != 0:
            raise RecipeError("failed", "I couldn't read the screen brightness.")
        return str(round(out.value * 100))
    lib.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
    if lib.DisplayServicesSetBrightness(_main_display(), int(value) / 100.0) != 0:
        raise RecipeError("failed", "I couldn't change this screen's brightness.")
    return value


def _mac_bluetooth(value: str | None = None) -> str:
    lib = _mac_lib("/System/Library/Frameworks/IOBluetooth.framework/IOBluetooth")
    if value is None:
        return "on" if lib.IOBluetoothPreferenceGetControllerPowerState() else "off"
    want = 1 if value == "on" else 0
    lib.IOBluetoothPreferenceSetControllerPowerState(want)
    for _ in range(30):
        if lib.IOBluetoothPreferenceGetControllerPowerState() == want:
            return value
        time.sleep(0.1)
    raise RecipeError("failed", "Bluetooth didn't change: you can switch it in Control Center.")


def _mac_night_shift(value: str | None = None) -> str:
    _mac_lib("/System/Library/PrivateFrameworks/CoreBrightness.framework/CoreBrightness")
    objc = _mac_lib("/usr/lib/libobjc.A.dylib")
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    cls = objc.objc_getClass(b"CBBlueLightClient")
    if not cls:
        raise RecipeError("unsupported", "This Mac doesn't have Night Shift.")
    send = objc.objc_msgSend

    def msg(obj, sel, *args, restype=ctypes.c_void_p, argtypes=()):
        fn = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(
            ctypes.cast(send, ctypes.c_void_p).value)
        return fn(obj, objc.sel_registerName(sel), *args)

    client = msg(msg(cls, b"alloc"), b"init")

    def enabled() -> str:
        status = ctypes.create_string_buffer(64)  # CBBlueLightClient's Status: active, enabled, ...
        if not msg(client, b"getBlueLightStatus:", status, restype=ctypes.c_bool, argtypes=(ctypes.c_void_p,)):
            raise RecipeError("failed", "I couldn't read Night Shift.")
        return "on" if status.raw[1] else "off"

    if value is None:
        return enabled()
    msg(client, b"setEnabled:", value == "on", restype=ctypes.c_bool, argtypes=(ctypes.c_bool,))
    if enabled() != value:
        raise RecipeError("failed", "Night Shift didn't change.")
    return value


def _wifi_device() -> str:
    from . import proc
    from ..terminal import programs

    out = proc.run([programs.path("networksetup"), "-listallhardwareports"]).stdout
    m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s*\nDevice: (\w+)", out)
    if not m:
        raise RecipeError("unsupported", "This Mac has no Wi-Fi.")
    return m.group(1)


# -- macOS ---------------------------------------------------------------------------------------------
def _osa(script: str, timeout: float = 10.0) -> str:
    try:
        from . import proc

        out = proc.call(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RecipeError("failed", "macOS didn't answer.") from e
    if out.returncode != 0:
        err = out.stderr or ""
        if "-1743" in err or "not allowed" in err.lower():
            raise RecipeError("permission", "Oculiz needs permission to control System Events: allow it in "
                                            "System Settings → Privacy & Security → Automation.")
        raise RecipeError("failed", "macOS didn't make the change.")
    return out.stdout.strip()


def _as_text(s: str) -> str:
    """A string inside AppleScript quotes."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class MacRunner(Runner):
    def read(self, name: str) -> str:
        common = _read_common(name, "mac")
        if common is not None:
            return common
        if name == "display":
            raise RecipeError("unsupported", "On a Mac I can't switch screens this way yet: use System Settings, "
                                             "Displays.")
        if name == "brightness":
            return _mac_brightness()
        if name == "bluetooth":
            return _mac_bluetooth()
        if name == "night_shift":
            return _mac_night_shift()
        if name == "wifi":
            from . import proc
            from ..terminal import programs

            out = proc.run([programs.path("networksetup"), "-getairportpower", _wifi_device()]).stdout
            return "on" if out.strip().lower().endswith("on") else "off"
        if name == "dark_mode":
            r = _osa('tell application "System Events" to tell appearance preferences to get dark mode')
            return "on" if r == "true" else "off"
        if name == "volume":
            return _osa("output volume of (get volume settings)")
        if name == "mute":
            return "on" if _osa("output muted of (get volume settings)") == "true" else "off"
        if name == "wallpaper":
            return _osa('tell application "System Events" to get picture of current desktop')
        raise RecipeError("unknown", name)

    def write(self, name: str, value: str) -> None:
        if name == "brightness":
            _mac_brightness(value)
        elif name == "bluetooth":
            _mac_bluetooth(value)
        elif name == "night_shift":
            _mac_night_shift(value)
        elif name == "wifi":
            from . import proc
            from ..terminal import programs

            r = proc.run([programs.path("networksetup"), "-setairportpower", _wifi_device(), value])
            if r.returncode != 0:
                raise RecipeError("failed", "macOS didn't change Wi-Fi.")
        elif name == "keep_awake":
            from . import proc
            from ..terminal import programs

            _awake_write(value, lambda s: proc.start([programs.path("caffeinate"), "-d", "-t", str(s)]))
        elif name == "lock_screen":
            _lock("mac")
        elif name == "dark_mode":
            _osa('tell application "System Events" to tell appearance preferences to set dark mode to '
                 + ("true" if value == "on" else "false"))
        elif name == "volume":
            _osa(f"set volume output volume {int(value)}")
        elif name == "mute":
            _osa(f"set volume output muted {'true' if value == 'on' else 'false'}")
        elif name == "wallpaper":
            _osa(f'tell application "System Events" to set picture of current desktop to {_as_text(value)}')
        else:
            raise RecipeError("unknown", name)

    def other_spaces(self) -> bool:
        """More than one Space on any display (read only: the Spaces preferences)."""
        p = Path.home() / "Library" / "Preferences" / "com.apple.spaces.plist"
        try:
            with open(p, "rb") as f:
                d = plistlib.load(f)
            monitors = d["SpacesDisplayConfiguration"]["Management Data"]["Monitors"]
            return any(len(m.get("Spaces") or []) > 1 for m in monitors)
        except Exception:
            return False


# -- Windows -------------------------------------------------------------------------------------------
_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
_WALLPAPERS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Wallpapers"


def real_wallpaper(current: str, history0: str = "") -> str:
    """The picture the wallpaper really is. When the current wallpaper is Windows' own
    TranscodedWallpaper (a copy it rewrites whenever the picture changes, and every
    slideshow tick), that path can't be put back: undo would restore whatever the file
    holds by then. The real source is the newest entry of Windows' wallpaper history."""
    import ntpath  # a Windows path on every OS (os.path on a Mac doesn't split at "\\")

    base = ntpath.basename(current or "").lower()
    if base.startswith("transcodedwallpaper") and history0 and os.path.exists(history0):
        return history0
    return current


def _wallpaper_history_0() -> str:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WALLPAPERS) as k:
            return str(winreg.QueryValueEx(k, "BackgroundHistoryPath0")[0])
    except OSError:
        return ""


def _lock(os_name: str) -> None:
    from . import power
    from .files import FilesError

    try:
        power._lock(os_name)
    except FilesError as e:
        raise RecipeError("failed", e.message) from e


_NIGHT = (r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\DefaultAccount\Current"
          r"\default$windows.data.bluelightreduction.bluelightreductionstate"
          r"\windows.data.bluelightreduction.bluelightreductionstate")


def night_light_data(data: bytes, value: str | None = None):
    """Windows has no call for Night light; its own switch keeps this record (0x15 and two extra bytes: on; 0x13: off),
    and Windows follows the record. None value: "on"/"off". Else the record with the switch moved and its time stamp
    stepped, as Windows writes it. A record of any other shape is refused, never guessed at."""
    if len(data) < 24 or data[:4] != b"CB\x01\x00" or data[18] not in (0x13, 0x15):
        raise RecipeError("unsupported", "I can't switch Night light on this version of Windows.")
    now = "on" if data[18] == 0x15 else "off"
    if value is None:
        return now
    if value == now:
        return data
    d = bytearray(data)
    if value == "on":
        d[18] = 0x15
        d[23:23] = b"\x10\x00"
    else:
        if bytes(d[23:25]) != b"\x10\x00":
            raise RecipeError("unsupported", "I can't switch Night light on this version of Windows.")
        d[18] = 0x13
        del d[23:25]
    for i in range(10, 15):
        if d[i] != 0xFF:
            d[i] += 1
            break
    return bytes(d)


def _win_night_light(value: str | None = None) -> str:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _NIGHT, 0,
                            winreg.KEY_READ | (winreg.KEY_SET_VALUE if value else 0)) as k:
            data, kind = winreg.QueryValueEx(k, "Data")
            if value is None:
                return night_light_data(bytes(data))
            winreg.SetValueEx(k, "Data", 0, kind, night_light_data(bytes(data), value))
            return value
    except OSError as e:
        raise RecipeError("unsupported", "I can't switch Night light here: it has never been set up on this computer.") from e


_QDC_DATABASE_CURRENT = 0x4
_SDC_APPLY = 0x80
_PATH_INFO_SIZE, _MODE_INFO_SIZE = 72, 64  # sizeof(DISPLAYCONFIG_PATH_INFO), sizeof(DISPLAYCONFIG_MODE_INFO)


def _win_display_read() -> str:
    """Which of Win+P's four choices is in use (QueryDisplayConfig's current topology)."""
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    n_path, n_mode = wintypes.UINT(0), wintypes.UINT(0)
    if u.GetDisplayConfigBufferSizes(_QDC_DATABASE_CURRENT, ctypes.byref(n_path), ctypes.byref(n_mode)):
        raise RecipeError("failed", "I couldn't read how your screens are set up.")
    paths = ctypes.create_string_buffer(max(1, n_path.value) * _PATH_INFO_SIZE)
    modes_ = ctypes.create_string_buffer(max(1, n_mode.value) * _MODE_INFO_SIZE)
    topology = wintypes.UINT(0)
    if u.QueryDisplayConfig(_QDC_DATABASE_CURRENT, ctypes.byref(n_path), paths, ctypes.byref(n_mode), modes_,
                            ctypes.byref(topology)):
        raise RecipeError("failed", "I couldn't read how your screens are set up.")
    for mode, flag in DISPLAY_MODES.items():
        if topology.value == flag:
            return mode
    return "extend"


def _win_display_write(value: str) -> None:
    """Win+P's choice, applied the way Windows' own projection menu does (SetDisplayConfig with a topology)."""
    import ctypes

    err = ctypes.windll.user32.SetDisplayConfig(0, None, 0, None, _SDC_APPLY | DISPLAY_MODES[value])
    if err:
        if value in ("second_only", "duplicate", "extend"):
            raise RecipeError("failed", "Windows didn't switch: is the other monitor plugged in and on?")
        raise RecipeError("failed", "Windows didn't switch the screens.")


def _win_radio(name: str, value: str | None = None) -> str:
    """Wi-Fi and Bluetooth through Windows' own switches. A settings page never opens for a change."""
    from . import win_radio
    from .winrt import WinRTError

    label = RECIPES[name].label
    try:
        if value is None:
            return win_radio.read(name)
        win_radio.write(name, value)
        return value
    except (WinRTError, OSError) as e:
        if str(e) == "missing":
            raise RecipeError("unsupported", f"I don't see {label} on this computer.") from e
        if value is None:
            raise RecipeError("failed", f"I couldn't read {label}.") from e
        raise RecipeError("unsupported", f"Windows won't let me switch {label}. Say \"open {label} settings\" and I'll "
                                         "take you there.") from e


def _win_monitors(change=None) -> list[int]:
    """Monitors that can be dimmed over their cable (DDC/CI): each one's brightness, 0 to 100, before `change`
    (its place and brightness -> its new one) was made. A laptop's own screen isn't one of these (it answers through
    WMI)."""
    from ctypes import wintypes

    class PHYSICAL(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("handle", wintypes.HANDLE), ("name", wintypes.WCHAR * 128)]

    user, dx, found, out = ctypes.windll.user32, ctypes.windll.dxva2, [], []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def look(mon, *_):
        found.append(mon)
        return True

    user.EnumDisplayMonitors(None, None, look, 0)
    for mon in found:
        n = wintypes.DWORD()
        if not dx.GetNumberOfPhysicalMonitorsFromHMONITOR(wintypes.HANDLE(mon), ctypes.byref(n)) or not n.value:
            continue
        got = (PHYSICAL * n.value)()
        if not dx.GetPhysicalMonitorsFromHMONITOR(wintypes.HANDLE(mon), n, got):
            continue
        for p in got:
            low, now, high = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
            h = wintypes.HANDLE(p.handle)
            if dx.GetMonitorBrightness(h, ctypes.byref(low), ctypes.byref(now), ctypes.byref(high)) \
                    and high.value > low.value:
                span = high.value - low.value
                out.append(round((now.value - low.value) * 100 / span))
                if change is not None:
                    want = max(0, min(100, change(len(out) - 1, out[-1])))
                    dx.SetMonitorBrightness(h, wintypes.DWORD(low.value + round(span * want / 100)))
        dx.DestroyPhysicalMonitors(n, got)
    return out


_monitors_before: tuple | None = None  # (the brightness "undo that" goes back to, what each monitor was at)


def _win_monitors_safe(change=None) -> list[int]:
    try:
        return _win_monitors(change)
    except Exception:  # noqa: BLE001: no monitor control here: the laptop's screen is enough
        return []


def _win_brightness(value: str | None = None, step: int = 0) -> str:
    """Every screen that can be dimmed: the laptop's own, and monitors that take it over their cable. A step ("a bit
    brighter") moves each from where it is; "undo that" puts each back where it was."""
    global _monitors_before
    own, why, back = "", None, _monitors_before
    try:
        own = _win_panel(value)
    except RecipeError as e:
        why = e
    if value is None:
        others = _win_monitors_safe()
    elif not step and back and back[0] == value:
        others = _win_monitors_safe(lambda i, now: back[1][i] if i < len(back[1]) else now)
        _monitors_before = None
    else:
        others = _win_monitors_safe(lambda i, now: now + step if step else int(value))
    if not own and not others:
        raise why
    return own or (value if value is not None else str(others[0]))


def _win_panel(value: str | None = None) -> str:
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        from . import proc

        wmi = proc.com_moniker(r"winmgmts:root\wmi", dynamic=True)
        if value is None:
            for m in wmi.ExecQuery("SELECT CurrentBrightness FROM WmiMonitorBrightness"):
                return str(int(proc.wmi_value(m, "CurrentBrightness")))
        else:
            for m in wmi.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods"):
                args = m.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
                args.Properties_("Timeout").Value = 1
                args.Properties_("Brightness").Value = int(value)
                m.ExecMethod_("WmiSetBrightness", args)
                return value
    except Exception as e:  # noqa: BLE001
        raise RecipeError("failed", "I can't change this screen's brightness.") from e
    raise RecipeError("unsupported", "I can't change this screen's brightness: use its own buttons.")


class WinRunner(Runner):
    def screens(self, old: str, value: str, asked: str) -> dict:
        """Brightness on every screen: a step moves each from where it is."""
        global _monitors_before
        step = int(stepped("50", asked)) - 50 if asked in ("up", "down") or asked[:1] in ("+", "-") else 0
        before, _monitors_before = _win_monitors_safe(), None
        goal = [max(0, min(100, b + step if step else int(value))) for b in before]
        if old == value and goal == before:
            return {"name": "brightness", "old": old, "new": value, "unchanged": True, "note": ""}
        _win_brightness(value, step)
        _monitors_before = (old, before)
        return {"name": "brightness", "old": old, "new": value, "unchanged": False, "note": ""}

    def read(self, name: str) -> str:
        common = _read_common(name, "win")
        if common is not None:
            return common
        if name == "brightness":
            return _win_brightness()
        if name == "display":
            return _win_display_read()
        if name in ("wifi", "bluetooth"):
            return _win_radio(name)
        if name == "night_shift":
            return _win_night_light()
        if name == "mute":
            return "on" if _endpoint_volume().GetMute() else "off"
        if name == "dark_mode":
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as k:
                light, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            return "off" if light else "on"
        if name == "volume":
            return str(round(_endpoint_volume().GetMasterVolumeLevelScalar() * 100))
        if name == "wallpaper":
            import ctypes

            buf = ctypes.create_unicode_buffer(520)
            ctypes.windll.user32.SystemParametersInfoW(0x0073, len(buf), buf, 0)  # SPI_GETDESKWALLPAPER
            return real_wallpaper(buf.value, _wallpaper_history_0())
        raise RecipeError("unknown", name)

    def write(self, name: str, value: str) -> None:
        if name == "brightness":
            _win_brightness(value)
        elif name == "display":
            _win_display_write(value)
        elif name in ("wifi", "bluetooth"):
            _win_radio(name, value)
        elif name == "night_shift":
            _win_night_light(value)
        elif name == "mute":
            _endpoint_volume().SetMute(value == "on", None)
        elif name == "keep_awake":
            _awake_write(value, _WinAwake)
        elif name == "lock_screen":
            _lock("win")
        elif name == "dark_mode":
            import ctypes
            import winreg

            light = 0 if value == "on" else 1
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, light)
                winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, light)

            def tell() -> None:  # WM_SETTINGCHANGE to every window, one after another
                result = ctypes.c_ulong()
                ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 2000,
                                                         ctypes.byref(result))

            # Live, 18 Dec: 13 s, waiting on the user's slow windows. It is switched already; they repaint as they can.
            import threading

            threading.Thread(target=tell, name="dark-mode", daemon=True).start()
        elif name == "volume":
            _endpoint_volume().SetMasterVolumeLevelScalar(int(value) / 100.0, None)
        elif name == "wallpaper":
            import ctypes

            if not ctypes.windll.user32.SystemParametersInfoW(0x0014, 0, value, 0x01 | 0x02):  # SPI_SETDESKWALLPAPER
                raise RecipeError("failed", "Windows didn't change the wallpaper.")
        else:
            raise RecipeError("unknown", name)


def _endpoint_volume():
    """The default speakers' IAudioEndpointVolume (Core Audio, through comtypes)."""
    from ctypes import POINTER, HRESULT, c_float, c_int, c_uint, c_void_p
    from ctypes.wintypes import DWORD

    import comtypes
    from comtypes import CLSCTX_ALL, COMMETHOD, GUID, IUnknown

    class IAudioEndpointVolume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [
            COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p)),
            COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p)),
            COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint))),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint), (["in"], c_float), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint), (["in"], c_float),
                      (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint), (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint), (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "SetMute", (["in"], c_int), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(c_int))),
        ]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], DWORD), (["in"], c_void_p),
                      (["out"], POINTER(POINTER(IUnknown)))),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], DWORD), (["in"], DWORD),
                      (["out"], POINTER(c_void_p))),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], DWORD), (["in"], DWORD),
                      (["out"], POINTER(POINTER(IMMDevice)))),
        ]

    comtypes.CoInitialize()
    from . import proc

    enum = proc.com_instance("{BCDE0395-E52F-467C-8E3D-C4579291692E}", IMMDeviceEnumerator, CLSCTX_ALL)
    device = enum.GetDefaultAudioEndpoint(0, 1)  # eRender, eMultimedia
    unk = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return unk.QueryInterface(IAudioEndpointVolume)


# -- which runner ----------------------------------------------------------------------------------------
_runner: Runner | None = None


def default_runner() -> Runner:
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return FakeRunner()  # dev testing and the smoke check never change the real settings
    if sys.platform == "darwin":
        return MacRunner()
    if sys.platform == "win32":
        return WinRunner()
    return Runner()


def runner() -> Runner:
    global _runner
    if _runner is None:
        _runner = default_runner()
    return _runner


def install(r: Runner | None) -> Runner | None:
    """Use `r` from now on (tests: a FakeRunner); None resets to the default."""
    global _runner
    prev, _runner = _runner, r
    return prev


def apply(name: str, value: str) -> dict:
    """Read the current value, then write the new one. {name, old, new, note}."""
    r, asked = runner(), value
    try:
        old = r.read(name)
        if name in ("brightness", "volume"):
            value = stepped(old, value)
        if name == "brightness" and hasattr(r, "screens"):
            return r.screens(old, value, asked)
        if old == value:
            return {"name": name, "old": old, "new": value, "unchanged": True, "note": ""}
        r.write(name, value)
        note = "current Space only" if name == "wallpaper" and r.other_spaces() else ""
    except RecipeError:
        raise
    except NotImplementedError:
        raise RecipeError("unsupported", "I can't change that on this computer.") from None
    except Exception as e:  # noqa: BLE001: the system said no; never a crash
        raise RecipeError("failed", "That didn't work.") from e
    return {"name": name, "old": old, "new": value, "unchanged": False, "note": note}


def restore(name: str, value: str) -> None:
    """Undo: put the value read before back."""
    try:
        runner().write(name, value)
    except RecipeError:
        raise
    except Exception as e:  # noqa: BLE001
        raise RecipeError("failed", "That didn't work.") from e
