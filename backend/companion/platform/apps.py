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
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import files as F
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
    return subprocess.run(argv, capture_output=True, timeout=timeout, check=False, text=True)


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().removesuffix(".app").removesuffix(".exe").removesuffix(".lnk"))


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


def _start_menu_dirs() -> list[str]:
    roots = [os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs")]
    return [r for r in roots if r and os.path.isdir(r)]


def _win_apps() -> dict[str, str]:
    out: dict[str, str] = {}
    for root in _start_menu_dirs():
        for d, _ds, ns in os.walk(root):
            for n in ns:
                if n.lower().endswith(".lnk") and "uninstall" not in n.lower():
                    out.setdefault(_norm(n), os.path.join(d, n))
    return out


def installed(os_name: str | None = None) -> dict:
    apps = _win_apps() if _win(os_name) else _mac_apps()
    names = sorted({os.path.basename(p).rsplit(".", 1)[0] for p in apps.values()}, key=str.lower)
    return {"apps": names, "total": len(names)}


ALIASES = {"chrome": "googlechrome", "vscode": "visualstudiocode", "code": "visualstudiocode", "word": "microsoftword",
           "excel": "microsoftexcel", "powerpoint": "microsoftpowerpoint", "outlook": "microsoftoutlook",
           "teams": "microsoftteams", "zoom": "zoomus", "settings": "systemsettings", "edge": "microsoftedge"}


def find_app(name: str, os_name: str | None = None) -> str | None:
    """The installed app a name means ("Spotify", "chrome", "zoom.us"), or None."""
    apps = _win_apps() if _win(os_name) else _mac_apps()
    n = _norm(name)
    for key in (n, ALIASES.get(n, "")):
        if key and key in apps:
            return apps[key]
    starts = [k for k in apps if k.startswith(n) and len(n) >= 3]
    return apps[starts[0]] if len(starts) == 1 else None


# -- open, quit -------------------------------------------------------------------------------------------------------
def launch(app: str, os_name: str | None = None) -> dict:
    path = find_app(app, os_name)
    if path is None:
        raise FilesError("missing", f"{app} isn't installed, as far as I can see.")
    if _win(os_name):
        os.startfile(path)  # noqa: S606 - a Start menu shortcut, opened as a double-click would
    else:
        r = _run(["/usr/bin/open", "-a", path])
        if r.returncode != 0:
            raise FilesError("failed", f"{app} didn't open.")
    return {"app": os.path.basename(path).rsplit(".", 1)[0], "path": path}


def open_with(path: str, app: str, task_id: str, os_name: str | None = None) -> dict:
    p = F._guard(path, task_id, anywhere=True)
    if _win(os_name):
        raise FilesError("not_yet", "Opening in a named app isn't something I do on Windows yet.")
    where = find_app(app, os_name)
    if where is None:
        raise FilesError("missing", f"{app} isn't installed, as far as I can see.")
    r = _run(["/usr/bin/open", "-a", where, "--", str(p)])
    if r.returncode != 0:
        raise FilesError("failed", "That didn't open.")
    return {"path": str(p), "app": os.path.basename(where).rsplit(".", 1)[0]}


def _mac_running(app: str):
    from AppKit import NSWorkspace

    n = _norm(app)
    hits = []
    for a in NSWorkspace.sharedWorkspace().runningApplications():
        names = {_norm(str(a.localizedName() or "")), _norm(os.path.basename(str(a.bundleURL().path() if a.bundleURL()
                                                                                else "")))}
        if n in names or ALIASES.get(n, "") in names:
            hits.append(a)
    return hits


def is_running(app: str, os_name: str | None = None) -> bool:
    """Is an app with this name running now? (F92: checked before Oculiz asks to quit it.) Read only."""
    if _win(os_name):
        import psutil

        want = (_norm(app), ALIASES.get(_norm(app), ""))
        return any(_norm(p.info.get("name") or "") in want for p in psutil.process_iter(["name"]))
    try:
        return bool(_mac_running(app))
    except Exception:  # noqa: BLE001 - no AppKit: don't guess; the quit step says so if it isn't
        return True


def quit(app: str, force: bool = False, os_name: str | None = None) -> dict:
    """Quit an app the user named: politely (it may ask to save), or forced. Never Oculiz itself."""
    if _norm(app) in ("oculiz", "finder", "explorer", "loginwindow", "windowserver", "dock", "systemuiserver"):
        raise FilesError("refused", f"I don't quit {app}.")
    if _win(os_name):
        import psutil

        procs = [p for p in psutil.process_iter(["name"]) if _norm(p.info.get("name") or "") in
                 (_norm(app), ALIASES.get(_norm(app), ""))]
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


def install(pkg: str, cask: bool = False, os_name: str | None = None) -> dict:
    pkg = _pkg_ok(pkg)
    if _win(os_name):
        argv = [_winget(), "install", "--exact", "--id", pkg, "--scope", "user", "--silent",
                "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]
        tool = "winget"
    else:
        argv = [_brew(), "install", *(["--cask"] if cask else []), pkg]
        tool = "Homebrew"
    r = _run(argv, INSTALL_TIMEOUT_S)
    if r.returncode != 0:
        raise FilesError("failed", f"{tool} couldn't install {pkg}.")
    return {"pkg": pkg, "tool": tool}


def uninstall_pkg(pkg: str, cask: bool = False, os_name: str | None = None) -> dict:
    pkg = _pkg_ok(pkg)
    if _win(os_name):
        argv, tool = [_winget(), "uninstall", "--exact", "--id", pkg, "--silent", "--disable-interactivity"], "winget"
    else:
        argv, tool = [_brew(), "uninstall", *(["--cask"] if cask else []), pkg], "Homebrew"
    r = _run(argv, INSTALL_TIMEOUT_S)
    if r.returncode != 0:
        raise FilesError("failed", f"{tool} couldn't uninstall {pkg}.")
    return {"pkg": pkg, "tool": tool}


def upgrade(pkgs: list[str] | None = None, os_name: str | None = None) -> dict:
    pkgs = [_pkg_ok(p) for p in (pkgs or [])]
    if _win(os_name):
        argv = [_winget(), "upgrade", *(["--exact", "--id", *pkgs] if pkgs else ["--all"]), "--scope", "user",
                "--silent", "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]
        tool = "winget"
    else:
        argv, tool = [_brew(), "upgrade", *pkgs], "Homebrew"
    r = _run(argv, INSTALL_TIMEOUT_S)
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
        shutil.move(str(p), str(d))
    except OSError as e:
        raise FilesError("denied", f"macOS didn't let me move {p.stem}.") from e
    return {"op": "app_trash", "from": str(p), "to": str(d), "app": p.stem}


def restore_app(j: dict) -> bool:
    src, dst = Path(j["to"]), Path(j["from"])
    if dst.suffix != ".app" or dst.parent not in (Path("/Applications"), Path(_user("~/Applications")).resolve()):
        return False
    if dst.exists() or not src.exists():
        return False
    shutil.move(str(src), str(dst))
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
    shutil.move(str(src), str(d))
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
    shutil.move(str(src), str(dst))
    return True


# -- default apps ------------------------------------------------------------------------------------------------
def default_app(ext: str, app: str, os_name: str | None = None) -> dict:
    """macOS: Launch Services' handler for the extension's type, the old one kept for undo. Windows doesn't let
    apps set this: Settings opens at Default apps, and the user chooses there."""
    ext = ext.lower().lstrip(".")
    if _win(os_name):
        os.startfile("ms-settings:defaultapps")  # noqa: S606 - Windows' own Settings page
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
def download(url: str, dest: str, name: str, task_id: str) -> dict:
    """One file over https into Downloads (an approved-folder check like any change). Nothing is opened or run."""
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or not u.hostname:
        raise FilesError("refused", "I download over https only.")
    safe = re.sub(r"[^\w .()-]", "_", name or os.path.basename(u.path) or "download")[:120] or "download"
    out = F.free_name(Path(F._guard(dest, task_id)) / safe)
    F._guard(out, task_id)
    req = urllib.request.Request(url, headers={"User-Agent": "Oculiz"})
    total = 0
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(out, "xb") as fh:  # noqa: S310 - https checked
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                total += len(chunk)
                if total > DOWNLOAD_MAX or time.monotonic() - t0 > 1800:
                    raise FilesError("refused", "That download is too big or too slow, so I stopped it.")
                fh.write(chunk)
    except FilesError:
        out.unlink(missing_ok=True)
        raise
    except OSError as e:
        out.unlink(missing_ok=True)
        raise FilesError("failed", "The download didn't work.") from e
    return {"op": "create", "to": str(out), "after": F.sig(out), "made": [], "bytes": total, "name": out.name}
