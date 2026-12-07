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

import os
import plistlib
import subprocess
import sys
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
    "wallpaper": Recipe("wallpaper", "the wallpaper", "a picture's path"),
}
DROPPED = {
    "do_not_disturb": "I can't change Do Not Disturb: the system doesn't let apps do that. "
                      "You can switch it in Control Center.",
}
_ALIASES = {"dark": "dark_mode", "darkmode": "dark_mode", "appearance": "dark_mode", "theme": "dark_mode",
            "sound": "volume", "output_volume": "volume", "background": "wallpaper",
            "desktop_background": "wallpaper", "desktop_picture": "wallpaper", "dnd": "do_not_disturb",
            "focus": "do_not_disturb"}
_ON = {"on", "true", "yes", "1", "dark", "enable", "enabled"}
_OFF = {"off", "false", "no", "0", "light", "disable", "disabled"}


def recipe_name(name: str) -> str:
    n = (name or "").strip().lower().replace("-", "_").replace(" ", "_")
    return _ALIASES.get(n, n)


def normalise(name: str, value: str) -> str:
    """The recipe's value in its one spelling ("on", "30", an absolute path), or RecipeError."""
    v = (value or "").strip().strip("\"'")
    if name == "dark_mode":
        if v.lower() in _ON:
            return "on"
        if v.lower() in _OFF:
            return "off"
        raise RecipeError("invalid", "Dark mode is on or off.")
    if name == "volume":
        try:
            n = round(float(v.rstrip("%")))
        except ValueError:
            raise RecipeError("invalid", "The volume is a number from 0 to 100.") from None
        if not 0 <= n <= 100:
            raise RecipeError("invalid", "The volume is a number from 0 to 100.")
        return str(n)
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
        self.values = {"dark_mode": "off", "volume": "50", "wallpaper": "/System/Library/Desktop Pictures/Default.heic",
                       **(values or {})}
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


# -- macOS ---------------------------------------------------------------------------------------------
def _osa(script: str, timeout: float = 10.0) -> str:
    try:
        out = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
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
        if name == "dark_mode":
            r = _osa('tell application "System Events" to tell appearance preferences to get dark mode')
            return "on" if r == "true" else "off"
        if name == "volume":
            return _osa("output volume of (get volume settings)")
        if name == "wallpaper":
            return _osa('tell application "System Events" to get picture of current desktop')
        raise RecipeError("unknown", name)

    def write(self, name: str, value: str) -> None:
        if name == "dark_mode":
            _osa('tell application "System Events" to tell appearance preferences to set dark mode to '
                 + ("true" if value == "on" else "false"))
        elif name == "volume":
            _osa(f"set volume output volume {int(value)}")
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


class WinRunner(Runner):
    def read(self, name: str) -> str:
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
        if name == "dark_mode":
            import ctypes
            import winreg

            light = 0 if value == "on" else 1
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, light)
                winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, light)
            result = ctypes.c_ulong()
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 2000,
                                                     ctypes.byref(result))  # WM_SETTINGCHANGE to every window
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
    from ctypes import POINTER, HRESULT, c_float, c_uint, c_void_p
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
    enum = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator,
                                     CLSCTX_ALL)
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
    r = runner()
    try:
        old = r.read(name)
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
