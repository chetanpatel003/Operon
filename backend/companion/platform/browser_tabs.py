"""PR G (Chetan, 15 Dec 2026): the front browser's tabs and windows, by the browser's own AppleScript (macOS), through
proc.py only (osascript with an argument list; never a shell). Arc and Windows use the key combinations instead
(autopilot/types.KEY_COMBOS, sent by the Rust shell to the browser in front).

The front app is read at the moment of acting (platform.windows().front, PR F's helper-window fix); no supported
browser in front: FilesError("missing"). A closed tab or window keeps an undo in the journal ({"op": "reopen_tab"}):
cmd+shift+t (ctrl+shift+t on Windows) reopens it. Results carry the verb, the browser's bundle id and, for goto by host,
the host only: never a tab's title or URL."""

from __future__ import annotations

import re

from . import proc
from .files import FilesError

# bundle id (macOS) or process (Windows) -> (name for AppleScript, family)
BROWSERS = {
    "com.google.Chrome": ("Google Chrome", "chromium"), "com.microsoft.edgemac": ("Microsoft Edge", "chromium"),
    "com.brave.Browser": ("Brave Browser", "chromium"), "company.thebrowser.Browser": ("Arc", "keys"),
    "com.apple.Safari": ("Safari", "safari"), "chrome": ("Chrome", "keys"), "msedge": ("Edge", "keys"),
    "brave": ("Brave", "keys"),
}
VERBS = ("close", "new", "reload", "back", "forward", "next", "prev", "goto", "window_close")
_HOST = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")

# the key fallback (Arc, Windows), by verb: types.KEY_COMBOS names (cmd is ctrl on Windows, mapped in the shell)
KEYS = {"close": "cmd+w", "new": "cmd+t", "reload": "cmd+r", "back": "cmd+[", "forward": "cmd+]", "next": "ctrl+tab",
        "prev": "ctrl+shift+tab", "window_close": None}
REOPEN = "cmd+shift+t"


def front_browser() -> tuple[str, str, str, int]:
    """(bundle, name, family, pid) of the browser in front, or FilesError("missing")."""
    from . import get

    try:
        front = get().windows().front or {}
    except Exception:
        front = {}
    bundle = str(front.get("bundle_id") or front.get("process") or "")
    if bundle not in BROWSERS:
        raise FilesError("missing", "No browser is in front. Click the browser window first.")
    name, family = BROWSERS[bundle]
    return bundle, name, family, int(front.get("pid") or 0)


def _q(s: str) -> str:
    return '"' + s.replace("\\", "").replace('"', "") + '"'


def script(name: str, family: str, verb: str, arg: str = "") -> str | None:
    """The AppleScript for one verb, or None (the key fallback). `arg`: a tab number or a checked host."""
    app = f"tell application {_q(name)}"
    if family == "chromium":
        w = f"{app} to tell front window to"
        return {
            "close": f"{app} to close active tab of front window",
            "new": f"{app} to make new tab at end of tabs of front window",
            "reload": f"{app} to reload active tab of front window",
            "back": f"{app} to go back active tab of front window",
            "forward": f"{app} to go forward active tab of front window",
            "next": f"{w} set active tab index to ((active tab index mod (count tabs)) + 1)",
            "prev": f"{w} set active tab index to (((active tab index + (count tabs) - 2) mod (count tabs)) + 1)",
            "window_close": f"{app} to close front window",
            "goto": (f"{app}\ntell front window\nif {arg} > (count tabs) then return \"none\"\n"
                     f"set active tab index to {arg}\nreturn \"ok\"\nend tell\nend tell") if arg.isdigit() else
                    (f"{app}\ntell front window\nrepeat with i from 1 to (count tabs)\n"
                     f"if (URL of tab i) contains {_q(arg)} then\nset active tab index to i\nreturn \"ok\"\nend if\n"
                     "end repeat\nreturn \"none\"\nend tell\nend tell"),
        }.get(verb)
    if family == "safari":
        cur = "(index of current tab of front window)"
        return {
            "close": f"{app} to close current tab of front window",
            "new": f"{app} to tell front window to set current tab to (make new tab)",
            "reload": f"{app} to set URL of current tab of front window to (URL of current tab of front window)",
            "next": f"{app} to tell front window to set current tab to tab ((({cur}) mod (count tabs)) + 1)",
            "prev": f"{app} to tell front window to set current tab to tab ((({cur}) + (count tabs) - 2) mod "
                    "(count tabs) + 1)",
            "window_close": f"{app} to close front window",
            "goto": (f"{app}\ntell front window\nif {arg} > (count tabs) then return \"none\"\n"
                     f"set current tab to tab {arg}\nreturn \"ok\"\nend tell\nend tell") if arg.isdigit() else
                    (f"{app}\ntell front window\nrepeat with t in tabs\nif (URL of t) contains {_q(arg)} then\n"
                     "set current tab to t\nreturn \"ok\"\nend if\nend repeat\nreturn \"none\"\nend tell\nend tell"),
        }.get(verb)  # back and forward: Safari's AppleScript has none without JavaScript; the keys
    return None


def _osa(text: str) -> str:
    out = proc.call(["/usr/bin/osascript", "-e", text], capture_output=True, text=True, timeout=10)
    if out.returncode != 0:
        err = (out.stderr or "").lower()
        if "-1743" in err or "not allowed" in err:
            raise FilesError("permission", "Oculiz needs permission to control your browser: allow it in System "
                                           "Settings → Privacy & Security → Automation.")
        raise FilesError("failed", "The browser didn't do it.")
    return (out.stdout or "").strip()


def _keys(combo: str | None, pid: int) -> None:
    from . import get

    if not combo:
        raise FilesError("unsupported", "This browser can't do that from Oculiz yet.")
    if not get().input("browser", what="key", key=combo, pid=pid):
        raise FilesError("failed", "The browser didn't do it.")


def tab(verb: str, arg: str = "", os_name: str = "mac") -> dict:
    """One tab or window command on the browser in front. {"op", "verb", "bundle", "host"?, "undo"?}."""
    if verb not in VERBS:
        raise FilesError("unsupported", "That isn't a tab command.")
    if verb == "goto":
        arg = arg.strip().lower()
        if not (arg.isdigit() and 1 <= int(arg) <= 99) and not _HOST.match(arg):
            raise FilesError("unsupported", "Go to a tab by its number or its site.")
    bundle, name, family, pid = front_browser()
    text = script(name, family, verb, arg) if os_name != "win" else None
    if text is not None:
        got = _osa(text)
        if verb == "goto" and got == "none":
            raise FilesError("missing", "There's no such tab in the front window.")
    else:
        _keys(KEYS.get(verb) if verb != "goto" or not arg.isdigit() else
              (f"cmd+{arg}" if arg.isdigit() and int(arg) <= 9 else None), pid)
    # a closed tab or window is a change with an undo: its record goes in the journal ("undo that": cmd+shift+t)
    out = {"op": "reopen_tab" if verb in ("close", "window_close") else "none", "verb": verb, "bundle": bundle,
           "pid": pid}
    if verb == "goto" and not arg.isdigit():
        out["host"] = arg
    return out


def reopen(bundle: str, pid: int) -> bool:
    """The undo of a closed tab or window: the browser's own reopen-closed-tab key, to that browser if it's in front."""
    try:
        front_bundle, _n, _f, front_pid = front_browser()
    except FilesError:
        return False
    if front_bundle != bundle:
        return False
    try:
        _keys(REOPEN, front_pid or pid)
        return True
    except FilesError:
        return False
