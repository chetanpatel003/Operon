"""Where an app is: Windows' own lists, read only (the Start menu's app list and the App Paths registry key,
in the user's hive and the machine's). Kept apart from apps.py, which changes things and never touches the
machine's hive (tests/test_terminal_p3p4.py). Nothing here writes."""

from __future__ import annotations

import os
import re
import sys
import time

from ...same_name import letters, visible
from . import proc


def _norm(name: str) -> str:
    return letters(visible(name).lower().removesuffix(".app").removesuffix(".exe").removesuffix(".lnk"))


_SHELL_TTL_S = 300.0
_SHELL_RETRY_S = 30.0  # a name not found looks again, but not more often than this
_shell_cache: dict = {"at": 0.0, "apps": {}}
_NAMES: dict[str, str] = {}  # a Windows app id -> the name the Start menu shows


def _shell_apps(fresh: bool = False) -> dict[str, str]:
    """Windows' own list of apps (what the Start menu shows). Store apps have no shortcut file at all: Notepad,
    Paint, Calculator, Camera, Snipping Tool, WhatsApp. {normalised name: "shell:AppsFolder\\<id>"}."""
    if sys.platform != "win32":
        return {}
    if not fresh and _shell_cache["apps"] and time.monotonic() - _shell_cache["at"] < _SHELL_TTL_S:
        return _shell_cache["apps"]
    out: dict[str, str] = {}
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            items = proc.com_object("Shell.Application", dynamic=True).NameSpace("shell:AppsFolder").Items()
            for i in range(items.Count):
                it = items.Item(i)
                name, aid = str(it.Name or ""), str(it.Path or "")
                if name and aid and "uninstall" not in name.lower() and "://" not in aid:
                    target = "shell:AppsFolder\\" + aid
                    _NAMES[target] = name
                    out.setdefault(_norm(name), target)
        finally:
            comtypes.CoUninitialize()
    except Exception:  # noqa: BLE001 - no list: the shortcut files and App Paths still work
        return _shell_cache["apps"]
    _shell_cache.update(at=time.monotonic(), apps=out)
    return out


def _app_path(exe: str) -> str | None:
    """The program Windows registered under this name (App Paths): "winword", "msedge"."""
    if sys.platform != "win32" or not re.fullmatch(r"[a-z0-9]{2,40}", exe):
        return None
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}.exe") as k:
                p = os.path.expandvars(str(winreg.QueryValue(k, None) or "")).strip('"')
        except OSError:
            continue
        if p.lower().endswith(".exe") and os.path.isfile(p):
            return p
    return None
