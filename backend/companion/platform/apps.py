"""Phase 8, P3: apps and processes, the only module that does them for
Files' terminal. Programs start only from terminal/programs.py, each with an
argument list built here (never a shell): /usr/bin/open, brew and winget.
Quitting uses NSRunningApplication on macOS and psutil on Windows (no
AppleScript, no keystrokes). Startup items: on macOS the user's own
~/Library/LaunchAgents only (never /Library/LaunchAgents or LaunchDaemons);
on Windows the HKCU Run key (winreg, never reg.exe, never HKLM) and the
user's Startup folder. Each change returns a journal record for undo where
one is possible. Tier 3 (asks first) is the gate's job, not this module's.
"""

from __future__ import annotations

import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from ...same_name import fold, program, words as name_words
from . import files as F
from . import links
from . import proc
from .appfind import _NAMES, _SHELL_RETRY_S, _app_path, _norm, _shell_apps, _shell_cache
from .files import FilesError

TIMEOUT_S = 10
INSTALL_TIMEOUT_S = 900
DOWNLOAD_MAX = 2_000_000_000
MAC_APP_DIRS = ("/Applications", "/System/Applications", "/System/Applications/Utilities", "~/Applications")


def _home() -> str:
    """Files' home (terminal.home(): tests point it at a temp folder)."""
    from ..terminal import home

    return home()


def _user(p: str) -> str:
    return os.path.join(_home(), p[2:]) if p.startswith("~/") else p
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
LAUNCH_AGENTS = "~/Library/LaunchAgents"
MAC_BLOCKED = "macOS blocks this; empty it from the Trash in your Dock."


def _win(os_name: str | None) -> bool:
    return (os_name or sys.platform).lower().startswith("win")


def _run(argv: list[str], timeout: float = TIMEOUT_S) -> subprocess.CompletedProcess:
    """Every program this module starts goes through here (tests replace it)."""
    return proc.call(argv, capture_output=True, timeout=timeout, check=False, text=True)


# -- what's installed ------------------------------------------------------------------------------------------------
def _mac_apps() -> dict[str, str]:
    out: dict[str, str] = {}
    for d in MAC_APP_DIRS:
        d = _user(d)
        try:
            for e in os.scandir(d):
                if e.name.endswith(".app"):
                    out.setdefault(_norm(e.name), e.path)
        except OSError:
            continue
    return out


@lru_cache(maxsize=1024)
def _info(path: str, _changed: float) -> dict:
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            got = plistlib.load(f)
        return got if isinstance(got, dict) else {}
    except Exception:  # none, or not one: nothing is known about it
        return {}


def about(path: str) -> dict:
    """What an app on a Mac says about itself (its Info.plist); {} when it can't be read."""
    try:
        return _info(path, os.path.getmtime(os.path.join(path, "Contents", "Info.plist")))
    except OSError:
        return {}


def _says(path: str, key: str) -> bool:
    return str(about(path).get(key, "")).strip().lower() in ("1", "true", "yes")


def never_shows(path: str) -> bool:
    """A helper that runs in the background only and can't show a window (bug 155: "open Claude Code" started "Claude
    Code URL Handler", and nothing came up). A menu-bar app (LSUIElement) is a real app and may show one."""
    return _says(path, "LSBackgroundOnly")


def in_menu_bar(name: str, os_name: str | None = None) -> bool:
    path = None if _win(os_name) else find_app(name, os_name)
    return bool(path) and _says(path, "LSUIElement")


def bundle_id(name: str, os_name: str | None = None) -> str:
    path = None if _win(os_name) else find_app(name, os_name)
    return str(about(path).get("CFBundleIdentifier") or "") if path else ""


def _start_menu_dirs() -> list[str]:
    roots = [os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs")]
    return [r for r in roots if r and os.path.isdir(r)]


def warm() -> None:
    """Read Windows' app list ahead of the first request (about a second and a half, once)."""
    _shell_apps()


def _win_apps() -> dict[str, str]:
    out: dict[str, str] = {}
    for root in _start_menu_dirs():
        for d, _ds, ns in os.walk(root):
            for n in ns:
                if n.lower().endswith(".lnk") and "uninstall" not in n.lower():
                    out.setdefault(_norm(n), os.path.join(d, n))
    for key, target in _shell_apps().items():
        out.setdefault(key, target)
    return out


def app_name(target: str) -> str:
    """The name to show for what find_app found, on either system."""
    if target in _NAMES:
        return _NAMES[target]
    return re.split(r"[\\/]", target)[-1].rsplit(".", 1)[0]


def installed(os_name: str | None = None) -> dict:
    apps = _win_apps() if _win(os_name) else _mac_apps()
    names = sorted({app_name(p) for p in apps.values()}, key=str.lower)
    return {"apps": names, "total": len(names)}


# The same app under other names: what people say, what the program is called, what the menu shows.
SAME_APP = (
    ("word", "microsoftword", "winword", "msword"), ("excel", "microsoftexcel", "msexcel"),
    ("powerpoint", "microsoftpowerpoint", "powerpnt"), ("outlook", "microsoftoutlook", "outlookclassic"),
    ("onenote", "microsoftonenote"), ("teams", "microsoftteams", "msteams"), ("edge", "microsoftedge", "msedge"),
    ("chrome", "googlechrome"), ("firefox", "mozillafirefox"), ("vscode", "visualstudiocode", "code"),
    ("settings", "systemsettings"), ("zoom", "zoomus", "zoomworkplace"), ("calculator", "calc"),
    ("paint", "mspaint"), ("fileexplorer", "explorer"), ("snippingtool", "snip", "screensketch"),
    ("terminal", "windowsterminal", "wt"), ("photos", "microsoftphotos"), ("textedit",), ("notepad",),
)


def also(name: str) -> list[str]:
    """The normalised names `name` may be listed under, its own first: "the Word app", "winword", "WINWORD.EXE"."""
    words = fold(name)
    short = re.sub(r"^(?:the|my)\s+|\s+(?:app|application|program)$", "", words)
    out = []
    for n in (_norm(words), _norm(short)):
        if not n:
            continue
        out.append(n)
        for group in SAME_APP:
            if n in group:
                out += list(group)
    return list(dict.fromkeys(out))


def find_app(name: str, os_name: str | None = None, exact: bool = False) -> str | None:
    """The installed app a name means ("Spotify", "winword", "calc", "zoom.us"), or None. exact: only its own name or
    another it goes by (SAME_APP), never the start of one ("page" isn't Pages)."""
    apps, win = _win_apps() if _win(os_name) else _mac_apps(), _win(os_name)
    keys = also(name)
    for key in keys:
        if key in apps and (win or not never_shows(apps[key])):
            return apps[key]
    n = keys[0] if keys else ""
    starts = [] if exact else [k for k in apps if k.startswith(n) and len(n) >= 3 and (win or not never_shows(apps[k]))]
    if len(starts) == 1:
        return apps[starts[0]]
    if _win(os_name):
        for key in keys:
            p = _app_path(key)
            if p:
                return p
        old = _shell_cache["apps"] and time.monotonic() - _shell_cache["at"] > _SHELL_RETRY_S
        fresh = _shell_apps(fresh=True) if old else {}  # just installed?
        return next((fresh[k] for k in keys if k in fresh), None)
    return None


def near(name: str, os_name: str | None = None, most: int = 3) -> list[str]:
    """The installed apps whose name is nearly this one, the nearest first: every word of one is in the other ("Claude"
    for "Claude Code"), or a letter or two apart."""
    said = name_words(name)
    out = []
    for path in dict.fromkeys((_win_apps() if _win(os_name) else _mac_apps()).values()):
        if not _win(os_name) and never_shows(path):
            continue
        shown = app_name(path)
        has = name_words(shown)
        alike = SequenceMatcher(None, " ".join(said), " ".join(has)).ratio()
        if said and has and (set(has) <= set(said) or set(said) <= set(has) or alike >= 0.8):
            out.append((alike, shown))
    return [n for _a, n in sorted(out, key=lambda x: (-x[0], x[1].lower()))][:most]


def display_name(name: str, os_name: str | None = None) -> str:
    """The app's own name on this computer ("chrome" -> "Google Chrome"), or the word given when there's none."""
    path = find_app(name, os_name)
    return app_name(path) if path else name


# -- open, quit -------------------------------------------------------------------------------------------------------
def launch(app: str, os_name: str | None = None) -> dict:
    path = find_app(app, os_name)
    if path is None:
        raise FilesError("missing", f"{app} isn't installed, as far as I can see.")
    if _win(os_name):
        proc.startfile(path)  # a Start menu shortcut, opened as a double-click would
    else:
        r = _run(["/usr/bin/open", "-a", path])
        if r.returncode != 0:
            raise FilesError("failed", f"{app} didn't open.")
    return {"app": app_name(path), "path": path}


def open_with(path: str, app: str, task_id: str, os_name: str | None = None) -> dict:
    p = F._guard(path, task_id, anywhere=True)
    if _win(os_name):
        return win_open_with(str(p), app)
    where = find_app(app, os_name)
    if where is None:
        raise FilesError("missing", f"{app} isn't installed, as far as I can see.")
    r = _run(["/usr/bin/open", "-a", where, "--", str(p)])
    if r.returncode != 0:
        raise FilesError("failed", "That didn't open.")
    return {"path": str(p), "app": os.path.basename(where).rsplit(".", 1)[0]}


def _lnk_target(lnk: str) -> str:
    """The program a Start menu shortcut starts ("" for a store app's entry, which has none)."""
    if not lnk.lower().endswith(".lnk"):
        return lnk if lnk.lower().endswith(".exe") and os.path.isfile(lnk) else ""
    try:
        sh = proc.com_object("Shell.Application")
        item = sh.NameSpace(os.path.dirname(lnk)).ParseName(os.path.basename(lnk))
        target = str(item.GetLink.Path or "")
    except Exception:
        return ""
    return target if target.lower().endswith(".exe") and os.path.isfile(target) else ""


def win_open_with(path: str, app: str) -> dict:
    """Windows' "open this file in that app" (live, 19 Dec: "open cafe budget in excel" found the file and then said
    Windows couldn't). An Office file asked for in its own Office app opens there as Oculiz opens every Office file (and
    comes to the front); any other app is started with the file given to it, the way "Open with" does."""
    from . import office

    kind = office.kind_of(path)
    if kind and _norm(app) in {_norm(x) for x in also(office.APP_NAMES[kind])} | {kind} and office.installed(path):
        return {"path": path, "app": office.APP_NAMES[kind], "front": office.show(path)}
    named = open_with_app(path, app)
    if named:
        return {"path": path, "app": named}
    where = find_app(app, "windows")
    if where is None:
        raise FilesError("missing", f"{app} isn't installed, as far as I can see.")
    exe = _lnk_target(where)
    if not exe:
        raise FilesError("not_yet", f"{app_name(where)} doesn't take a file from me. Open it there with File, Open.")
    proc.start([exe, path])  # the user's own file, in the app they named
    return {"path": path, "app": app_name(where)}



def open_with_app(path: str, app: str) -> str:
    """The file opened in `app` through Windows' own "Open with" list for its kind of file: every app this computer has
    registered for it, Store apps (Notepad, Paint, Photos, Media Player) and desktop apps alike. Live, 19 Dec: "open
    meeting notes in notepad" was refused, since Windows 11's Notepad has no program file to start. Returns the app's
    own name, or "" when the app isn't in that list (or Windows refused): the caller tries the next way."""
    ext = os.path.splitext(path)[1]
    want = _handler_keys(app)
    if not ext or not want:
        return ""
    try:
        return _shell_open_with(os.path.abspath(path), ext, want)
    except Exception:
        return ""


def _key(name: str) -> str:
    """A name as Open with's entries are matched: case, spaces, dots and dashes don't count; "+" and "#" do, so
    Notepad++ is never Notepad."""
    n = program(name)
    return re.sub(r"[\s._-]+", "", n)


def _handler_keys(app: str) -> set:
    """The keys `app` may be listed under: its own, and its known other names (also) when nothing in it is a symbol
    that also() would drop."""
    words = fold(app)
    short = re.sub(r"^(?:the|my)\s+|\s+(?:app|application|program)$", "", words)
    keys = {_key(words), _key(short)} - {""}
    if all(k == _norm(k) for k in keys):
        keys |= {_key(x) for x in also(app)}
    return keys - {""}


def _shell_open_with(path: str, ext: str, want: set) -> str:
    import ctypes
    from ctypes import POINTER, byref, c_int, c_ulong, c_void_p, c_wchar_p

    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IAssocHandler(IUnknown):
        _iid_ = GUID("{F04061AC-1659-4a3f-A954-775AA57FC083}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetName", (["out"], POINTER(c_wchar_p), "name")),
            COMMETHOD([], HRESULT, "GetUIName", (["out"], POINTER(c_wchar_p), "name")),
            COMMETHOD([], HRESULT, "GetIconLocation", (["out"], POINTER(c_wchar_p), "path"), (["out"], POINTER(c_int), "i")),
            COMMETHOD([], HRESULT, "IsRecommended"),
            COMMETHOD([], HRESULT, "MakeDefault", (["in"], c_wchar_p, "description")),
            COMMETHOD([], HRESULT, "Invoke", (["in"], c_void_p, "data")),
        ]

    class IEnumAssocHandlers(IUnknown):
        _iid_ = GUID("{973810ae-9599-4b88-9e4d-6ee98c9552da}")
        _methods_ = [COMMETHOD([], HRESULT, "Next", (["in"], c_ulong, "n"),
                               (["out"], POINTER(POINTER(IAssocHandler)), "handler"), (["out"], POINTER(c_ulong), "got"))]

    class IShellItemArray(IUnknown):
        _iid_ = GUID("{b63ea76d-1f85-456f-a19c-48159efa858b}")
        _methods_ = [COMMETHOD([], HRESULT, "BindToHandler", (["in"], c_void_p, "bc"), (["in"], POINTER(GUID), "bhid"),
                               (["in"], POINTER(GUID), "riid"), (["out"], POINTER(c_void_p), "out"))]

    ctypes.windll.ole32.CoInitializeEx(None, 2)  # this thread may not have COM yet (S_FALSE when it has)
    shell32 = ctypes.windll.shell32
    handlers = POINTER(IEnumAssocHandlers)()
    if shell32.SHAssocEnumHandlers(c_wchar_p(ext), 0, byref(handlers)) or not handlers:
        return ""
    hit, name = None, ""
    while hit is None:
        h, got = handlers.Next(1)
        if not got:
            return ""
        try:  # some entries can't say their name: skipped
            ui = str(h.GetUIName() or "")
            exe = str(h.GetName() or "")
        except Exception:
            continue
        names = {_key(ui), _key(os.path.splitext(os.path.basename(exe))[0])} - {""}
        if names & want:
            hit, name = h, ui
    # Every COM pointer is held by a comtypes pointer, which releases it once when it goes (never by hand as well)
    item, items = POINTER(IUnknown)(), POINTER(IShellItemArray)()
    if shell32.SHCreateItemFromParsingName(c_wchar_p(path), None, byref(GUID("{43826d1e-e718-42ee-bc55-a1e261c37bfe}")),
                                           byref(item)):
        return ""
    if shell32.SHCreateShellItemArrayFromShellItem(item, byref(IShellItemArray._iid_), byref(items)):
        return ""
    data = POINTER(IUnknown)()
    ctypes.cast(byref(data), POINTER(c_void_p))[0] = items.BindToHandler(  # IDataObject, held the same way
        None, GUID("{B8C0BD9F-ED24-455c-83E6-D5390C4FE8C4}"), GUID("{0000010e-0000-0000-C000-000000000046}"))
    hit.Invoke(ctypes.cast(data, c_void_p))
    return name


def _mac_running(app: str):
    from AppKit import NSWorkspace

    want = set(also(app))
    hits = []
    for a in NSWorkspace.sharedWorkspace().runningApplications():
        names = {_norm(str(a.localizedName() or "")), _norm(os.path.basename(str(a.bundleURL().path() if a.bundleURL()
                                                                                else "")))}
        if names & want:
            hits.append(a)
    return hits


def is_running(app: str, os_name: str | None = None) -> bool:
    """Is an app with this name running now? (F92: checked before Oculiz asks to quit it.) Read only."""
    if _win(os_name):
        import psutil

        want = set(also(app))
        return any(_norm(p.info.get("name") or "") in want for p in psutil.process_iter(["name"]))
    try:
        return bool(_mac_running(app))
    except Exception:  # noqa: BLE001 - no AppKit: don't guess; the quit step says so if it isn't
        return True


def quit(app: str, force: bool = False, os_name: str | None = None) -> dict:
    """Quit an app the user named: politely (it may ask to save), or forced. Never Oculiz itself."""
    if set(also(app)) & {"oculiz", "fileexplorer"} or _norm(app) in ("oculiz", "finder", "explorer", "loginwindow", "windowserver", "dock", "systemuiserver"):
        raise FilesError("refused", f"I don't quit {app}.")
    if _win(os_name):
        import psutil

        want = set(also(app))
        procs = [p for p in psutil.process_iter(["name"]) if _norm(p.info.get("name") or "") in want]
        if not procs:
            raise FilesError("missing", f"{app} isn't running.")
        for p in procs:
            try:
                _terminate(p, force)
            except psutil.Error:
                continue
        return {"app": app, "count": len(procs)}
    hits = _mac_running(app)
    if not hits:
        raise FilesError("missing", f"{app} isn't running.")
    for a in hits:
        _terminate(a, force)
    return {"app": str(hits[0].localizedName() or app), "count": len(hits)}


def _terminate(proc, force: bool) -> None:
    """One running app (NSRunningApplication or psutil.Process), asked to quit or forced (tests replace this)."""
    if hasattr(proc, "forceTerminate"):
        proc.forceTerminate() if force else proc.terminate()
    else:
        proc.kill() if force else proc.terminate()


# -- install, update, uninstall (brew / winget; never sudo, never UAC) ---------------------------------------------
def _brew() -> str:
    for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"):
        if os.path.exists(p):
            return p
    raise FilesError("missing", "Homebrew isn't installed, so I can't install apps that way yet.")


def _winget() -> str:
    p = shutil.which("winget.exe") or shutil.which("winget")
    if not p:
        raise FilesError("missing", "winget isn't on this PC, so I can't install apps that way.")
    return p


def _pkg_ok(pkg: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+@/-]{0,99}", pkg or ""):
        raise FilesError("invalid", "That isn't a package name I'd pass on.")
    return pkg


def _stage(line: str, tool: str, found: list[str]) -> tuple[str, str]:
    """(the step to show, the name that just finished installing or "") from one line brew or winget printed."""
    x = line.strip()
    if tool == "winget":
        m = re.match(r"^Found (.+?) \[", x)
        if m:
            found.append(m.group(1))
            return f"Found {m.group(1)}", ""
        if x.startswith("Downloading"):
            return "Downloading", ""
        if x.startswith("Starting package"):
            return "Running the installer", ""
        if x.startswith("Successfully installed"):
            name = found[-1] if found else "it"
            return f"Installed {name}", name
        return "", ""
    m = re.match(r"^\U0001F37A\s+(?:\S*/Cellar/([^/]+)/|(\S+) was successfully)", x)
    if m:
        name = m.group(1) or m.group(2)
        return f"Installed {name}", name
    m = re.match(r"^==>\s+(?:Installing \S+ dependency: |Pouring )([A-Za-z0-9@._+-]+?)(?:--.*)?$", x)
    if m:
        return f"Installing {m.group(1)}", ""
    if x.startswith("==> Downloading"):
        return "Downloading", ""
    return (x[4:][:80], "") if x.startswith("==> ") else ("", "")


def _long(argv: list[str], tool: str, doing: str, what: str, cancel, progress) -> subprocess.CompletedProcess:
    """An install, uninstall or update: each stage goes to the progress card, and Stop interrupts the tool."""
    done: list[str] = []
    found: list[str] = []
    stages: list[str] = []

    def line(x: str) -> None:
        stage, finished = _stage(x, "winget" if tool == "winget" else "brew", found)
        if finished:
            done.append(finished)
        if stage:
            stages.append(stage)
            if progress:
                progress(stage)

    try:
        return proc.stream(argv, timeout=INSTALL_TIMEOUT_S, cancel=cancel, on_line=line)
    except proc.Stopped:
        msg = f"Stopped {doing} {what}."
        if doing == "uninstalling":
            msg += " It may be partly removed: check before you rely on it."
        else:
            msg += (f" Already installed: {', '.join(dict.fromkeys(done))}." if done
                    else " Nothing had finished installing.")
        if tool == "winget" and "Running the installer" in stages:
            msg += " Windows' installer had already started and may finish on its own."
        raise FilesError("stopped", msg) from None


def install(pkg: str, cask: bool = False, os_name: str | None = None, cancel=None, progress=None) -> dict:
    pkg = _pkg_ok(pkg)
    if _win(os_name):
        argv = [_winget(), "install", "--exact", "--id", pkg, "--scope", "user", "--silent",
                "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]
        tool = "winget"
    else:
        argv = [_brew(), "install", *(["--cask"] if cask else []), pkg]
        tool = "Homebrew"
    r = _long(argv, tool, "installing", pkg, cancel, progress)
    if r.returncode != 0:
        raise FilesError("failed", f"{tool} couldn't install {pkg}.")
    return {"pkg": pkg, "tool": tool}


def uninstall_pkg(pkg: str, cask: bool = False, os_name: str | None = None, cancel=None, progress=None) -> dict:
    pkg = _pkg_ok(pkg)
    if _win(os_name):
        argv, tool = [_winget(), "uninstall", "--exact", "--id", pkg, "--silent", "--disable-interactivity"], "winget"
    else:
        argv, tool = [_brew(), "uninstall", *(["--cask"] if cask else []), pkg], "Homebrew"
    r = _long(argv, tool, "uninstalling", pkg, cancel, progress)
    if r.returncode != 0:
        raise FilesError("failed", f"{tool} couldn't uninstall {pkg}.")
    return {"pkg": pkg, "tool": tool}


def upgrade(pkgs: list[str] | None = None, os_name: str | None = None, cancel=None, progress=None) -> dict:
    pkgs = [_pkg_ok(p) for p in (pkgs or [])]
    if _win(os_name):
        argv = [_winget(), "upgrade", *(["--exact", "--id", *pkgs] if pkgs else ["--all"]), "--scope", "user",
                "--silent", "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]
        tool = "winget"
    else:
        argv, tool = [_brew(), "upgrade", *pkgs], "Homebrew"
    r = _long(argv, tool, "updating", ", ".join(pkgs) or "your apps", cancel, progress)
    if r.returncode != 0:
        raise FilesError("failed", f"{tool} couldn't finish the updates.")
    return {"tool": tool, "what": ", ".join(pkgs) or "your apps"}


def uninstall_app(path: str, task_id: str, os_name: str | None = None) -> dict:
    """macOS: move an app from /Applications or ~/Applications into Oculiz's trash (Undo puts it back).
    Apple's own apps (/System) and apps that are running are left."""
    if _win(os_name):
        raise FilesError("not_yet", "On Windows I uninstall with winget; say which app.")
    p = Path(_user(path)).resolve()
    allowed = [Path("/Applications"), Path(_user("~/Applications")).resolve()]
    if p.suffix != ".app" or not any(p.parent == a for a in allowed) or p.is_symlink():
        raise FilesError("refused", "I only uninstall apps in your Applications folder.")
    if not p.exists():
        raise FilesError("missing", f"{p.stem} isn't installed.")
    try:
        if _mac_running(p.stem):
            raise FilesError("refused", f"{p.stem} is running: quit it first.")
    except ImportError:
        pass
    d = F.free_name(F.trash_root(task_id or "no-task") / "Applications" / p.name)
    d.parent.mkdir(parents=True, exist_ok=True)
    from ..terminal import trash as trash_mod

    trash_mod.stamp(F.trash_root(task_id or "no-task"))
    try:
        links.move(p, d)
    except OSError as e:
        raise FilesError("denied", f"macOS didn't let me move {p.stem}.") from e
    return {"op": "app_trash", "from": str(p), "to": str(d), "app": p.stem}


def restore_app(j: dict) -> bool:
    src, dst = Path(j["to"]), Path(j["from"])
    if dst.suffix != ".app" or dst.parent not in (Path("/Applications"), Path(_user("~/Applications")).resolve()):
        return False
    if dst.exists() or not src.exists():
        return False
    links.move(src, dst)
    return True


# -- startup items ------------------------------------------------------------------------------------------------
def _startup_folder() -> str:
    return os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")


def startup_list(os_name: str | None = None) -> dict:
    items = []
    if _win(os_name):
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                i = 0
                while True:
                    try:
                        name, _v, _t = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    items.append({"name": name, "where": "run_key"})
                    i += 1
        except (ImportError, OSError):
            pass
        f = _startup_folder()
        if os.path.isdir(f):
            items += [{"name": n.rsplit(".", 1)[0], "where": "startup_folder", "file": n} for n in os.listdir(f)
                      if not n.lower().startswith("desktop.ini")]
    else:
        d = _user(LAUNCH_AGENTS)
        if os.path.isdir(d):
            items += [{"name": n.removesuffix(".plist"), "where": "launch_agent", "file": n}
                      for n in sorted(os.listdir(d)) if n.endswith(".plist")]
    return {"items": items, "total": len(items)}


def _match_item(items: list[dict], name: str) -> dict:
    n = _norm(name)
    hits = [i for i in items if n and (n == _norm(i["name"]) or n in _norm(i["name"]))]
    if not hits:
        raise FilesError("missing", f"Nothing called {name} starts when you log in.")
    if len(hits) > 1:
        raise FilesError("invalid", f"More than one startup item matches {name}: " +
                         ", ".join(i["name"] for i in hits[:4]) + ".")
    return hits[0]


def startup_remove(name: str, task_id: str, os_name: str | None = None) -> dict:
    item = _match_item(startup_list(os_name)["items"], name)
    if item["where"] == "run_key":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            value, kind = winreg.QueryValueEx(k, item["name"])
            winreg.DeleteValue(k, item["name"])
        return {"op": "run_key", "name": item["name"], "value": value, "kind": kind}
    folder = _startup_folder() if item["where"] == "startup_folder" else _user(LAUNCH_AGENTS)
    src = Path(folder) / item["file"]
    d = F.free_name(F.trash_root(task_id or "no-task") / "Startup" / src.name)
    d.parent.mkdir(parents=True, exist_ok=True)
    links.move(src, d)
    return {"op": "startup_file", "from": str(src), "to": str(d), "name": item["name"]}


def restore_startup(j: dict) -> bool:
    if j.get("op") == "run_key":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, j["name"], 0, j.get("kind", winreg.REG_SZ), j["value"])
        return True
    src, dst = Path(j["to"]), Path(j["from"])
    allowed = {Path(_user(LAUNCH_AGENTS)), Path(_startup_folder())}
    if dst.parent not in allowed or dst.exists() or not src.exists():
        return False
    links.move(src, dst)
    return True


# -- default apps ------------------------------------------------------------------------------------------------
def default_app(ext: str, app: str, os_name: str | None = None) -> dict:
    """macOS: Launch Services' handler for the extension's type, the old one kept for undo. Windows doesn't let
    apps set this: Settings opens at Default apps, and the user chooses there."""
    ext = ext.lower().lstrip(".")
    if _win(os_name):
        proc.startfile("ms-settings:defaultapps")  # Windows' own Settings page
        return {"op": "none", "form": "settings", "ext": ext, "app": app}
    where = find_app(app, os_name)
    if where is None:
        raise FilesError("missing", f"{app} isn't installed, as far as I can see.")
    uti, bid = _ls_ids(ext, where)
    if not uti or not bid:
        raise FilesError("failed", f"I couldn't set {app} for .{ext} files.")
    old = _ls_get(uti)
    if not _ls_set(uti, bid):
        raise FilesError("failed", f"macOS didn't let me set {app} for .{ext} files.")
    return {"op": "default_app", "uti": str(uti), "old": str(old) if old else "", "ext": ext,
            "app": os.path.basename(where).removesuffix(".app")}


def restore_default(j: dict) -> bool:
    return bool(j.get("old")) and _ls_set(j["uti"], j["old"])


# Launch Services, one call each (tests replace these three: tests/conftest.py).
def default_browser(app: str, os_name: str | None = None) -> dict:
    """P6. macOS: ask Launch Services (it shows its own confirmation, which only the user answers). Windows
    doesn't let apps set this: Default apps opens."""
    if _win(os_name):
        proc.startfile("ms-settings:defaultapps")  # Windows' own Settings page
        return {"op": "none", "form": "settings", "app": app}
    found = _mac_apps()
    path = next((found[k] for k in also(app) if k in found), None)
    if not path:
        raise FilesError("missing", f"I can't find an app called {app}.")
    bundle = _ls_ids("html", path)[1]
    if not bundle or not all(_ls_set_scheme(s, bundle) for s in ("http", "https")):
        raise FilesError("failed", f"macOS wouldn't make {app} the default browser.")
    return {"op": "none", "form": "asked", "app": app}


def _ls_set_scheme(scheme: str, bundle_id: str) -> bool:
    from CoreServices import LSSetDefaultHandlerForURLScheme

    return LSSetDefaultHandlerForURLScheme(scheme, bundle_id) == 0


def _ls_ids(ext: str, app_path: str) -> tuple[str, str]:
    from CoreServices import UTTypeCreatePreferredIdentifierForTag, kUTTagClassFilenameExtension
    from Foundation import NSBundle

    uti = UTTypeCreatePreferredIdentifierForTag(kUTTagClassFilenameExtension, ext, None)
    bundle = NSBundle.bundleWithPath_(app_path)
    return (str(uti) if uti else ""), (str(bundle.bundleIdentifier() or "") if bundle is not None else "")


def _ls_get(uti: str) -> str:
    from CoreServices import LSCopyDefaultRoleHandlerForContentType, kLSRolesAll

    return str(LSCopyDefaultRoleHandlerForContentType(uti, kLSRolesAll) or "")


def _ls_set(uti: str, bundle_id: str) -> bool:
    from CoreServices import LSSetDefaultRoleHandlerForContentType, kLSRolesAll

    return LSSetDefaultRoleHandlerForContentType(uti, kLSRolesAll, bundle_id) == 0


# -- download ---------------------------------------------------------------------------------------------------------
def head_size(url: str) -> int:
    """The size the server says a download is, or 0. Asked only for an address the user typed themselves."""
    if urllib.parse.urlparse(url).scheme != "https":
        return 0
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Oculiz"})
        with urllib.request.urlopen(req, timeout=3) as r:  # noqa: S310 - https checked
            return max(0, int(r.headers.get("Content-Length") or 0))
    except (OSError, ValueError, AttributeError):
        return 0


def download(url: str, dest: str, name: str, task_id: str, cancel=None, progress=None) -> dict:
    """One file over https into Downloads (an approved-folder check like any change). Nothing is opened or run.
    It is written beside its name as *.oculizpart and renamed when whole, so Stop or a failure leaves nothing."""
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or not u.hostname:
        raise FilesError("refused", "I download over https only.")
    safe = re.sub(r"[^\w .()-]", "_", name or os.path.basename(u.path) or "download")[:120] or "download"
    out = F.free_name(Path(F._guard(dest, task_id)) / safe)
    F._guard(out, task_id)
    part = F.free_name(out.with_name(out.name + ".oculizpart"))
    req = urllib.request.Request(url, headers={"User-Agent": "Oculiz"})
    total = 0
    t0 = told = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - https checked
            final = getattr(r, "geturl", lambda: url)()
            if urllib.parse.urlparse(final).scheme != "https":
                raise FilesError("refused", "That address sends the file without https, so I left it.")
            try:
                want = int((getattr(r, "headers", None) or {}).get("Content-Length") or 0)
            except ValueError:
                want = 0
            read = getattr(r, "read1", None) or r.read
            with open(part, "xb") as fh:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise FilesError("stopped", "Stopped the download; nothing was saved.")
                    chunk = read(1 << 16)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > DOWNLOAD_MAX or time.monotonic() - t0 > 1800:
                        raise FilesError("refused", "That download is too big or too slow, so I stopped it.")
                    fh.write(chunk)
                    if progress and (total == len(chunk) or time.monotonic() - told > 0.5):
                        told = time.monotonic()
                        progress(_so_far(total, want))
        if want and total < want:
            raise FilesError("failed", "The download stopped part way, so I removed it.")
        out = F.free_name(out)
        os.replace(part, out)
    except FilesError:
        part.unlink(missing_ok=True)
        raise
    except OSError as e:
        part.unlink(missing_ok=True)
        raise FilesError("failed", "The download didn't work.") from e
    return {"op": "create", "to": str(out), "after": F.sig(out), "made": [], "bytes": total, "name": out.name}


def _so_far(done: int, want: int) -> str:
    from ..terminal import fmt

    return f"{fmt.size(done)} of {fmt.size(want)}" if want else f"{fmt.size(done)} so far"
