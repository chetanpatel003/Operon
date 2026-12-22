"""Phase 7 (a): the folders Files may work in.

Nothing is approved by default. The first time a task needs a folder, a
card asks "Let Oculiz work in Downloads?" (Allow once / Always / Don't
allow). Always is kept in settings (`files_approved_folders`); Allow once
lasts for that task only, in memory.

Every check normalises the path first (~, .., symlinks) and is made again
right before each operation (platform/files.py), so a symlink swapped in
after planning is caught when it matters. Refused whatever was approved:
- a path whose real location leaves its approved folder (a symlink out);
- the never-touch list: SSH and GPG keys, keychains, .env files, *.pem,
  *.key, password-manager files, browser profiles, Windows credential
  folders, and Oculiz's own data folder.
Some folders can't be approved at all (the disk root, the whole home
folder, ~/Library, /System, /Applications, /usr...; on Windows a drive
root, the whole user profile, AppData, Windows, Program Files): the user
is offered a folder inside instead.

Pure path logic plus settings; it never lists or changes a folder.
"""

from __future__ import annotations

import fnmatch
import functools
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

SETTING = "files_approved_folders"
ANSWERS = ("allow_once", "always", "deny")
def _ask_folder() -> bool:
    from . import commits

    return not commits.ONLY  # 23 Dec: the folder card is off under the user's rule
CHOICES = [{"answer": "allow_once", "label": "Allow once"}, {"answer": "always", "label": "Always"},
           {"answer": "deny", "label": "Don't allow"}]

# Any path component with one of these names (case-insensitive) is never touched.
NEVER_NAMES = frozenset({
    ".ssh", ".gnupg", ".password-store", "keychains", "1password", "bitwarden", "keepass", "keepassxc",
    "lastpass", "dashlane", "enpass", "proton pass", "nordpass", ".aws", ".kube", ".docker", ".netrc",
})
# File names (globs, case-insensitive) never touched.
NEVER_FILES = ("*.pem", "*.key", ".env", ".env.*", "*.env", "*.kdbx", "*.kdb", "*.keychain", "*.keychain-db",
               "*.1pif", "*.opvault", "*.agilekeychain", "*.p12", "*.pfx", "id_rsa*", "id_ecdsa*", "id_ed25519*",
               "*.gpg", "login.keychain*")
# Browser profiles and credential stores, as runs of components (relative to anywhere in the path).
NEVER_RUNS = (
    # macOS
    ("library", "application support", "google", "chrome"), ("library", "application support", "chromium"),
    ("library", "application support", "firefox"), ("library", "application support", "microsoft edge"),
    ("library", "application support", "bravesoftware"), ("library", "application support", "arc"),
    ("library", "application support", "vivaldi"), ("library", "application support", "com.operasoftware.opera"),
    ("library", "safari"), ("library", "containers", "com.apple.safari"), ("library", "cookies"),
    # Windows (AppData)
    ("appdata", "local", "google", "chrome", "user data"), ("appdata", "local", "chromium", "user data"),
    ("appdata", "local", "microsoft", "edge", "user data"), ("appdata", "roaming", "mozilla", "firefox"),
    ("appdata", "local", "bravesoftware"), ("appdata", "local", "vivaldi"), ("appdata", "roaming", "opera software"),
    ("appdata", "roaming", "microsoft", "credentials"), ("appdata", "local", "microsoft", "credentials"),
    ("appdata", "roaming", "microsoft", "protect"), ("appdata", "local", "microsoft", "vault"),
    ("appdata", "roaming", "microsoft", "vault"), ("appdata", "roaming", "microsoft", "crypto"),
    ("appdata", "roaming", "microsoft", "systemcertificates"),
)
# Folders that can't be approved whole, and trees that can't be approved at all.
_MAC_TREES = ("/System", "/Applications", "/usr", "/bin", "/sbin", "/etc", "/dev", "/cores", "/Library",
              "/private/etc", "/opt")
_MAC_EXACT = ("/", "/Users", "/Volumes", "/private", "/private/var", "/var", "/tmp", "/private/tmp")
_WIN_TREES = ("windows", "program files", "program files (x86)", "programdata")


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""      # not_approved, outside, never, unapprovable, missing_folder
    folder: str = ""      # the approved folder it's in (ok), or the folder to ask for (not_approved)
    path: str = ""        # the normalised path


# Windows' own answer to "where is the Desktop": OneDrive often moves Desktop, Documents and
# Pictures out of the profile (C:\Users\me\OneDrive\Desktop), so ~/Desktop may not exist.
_WIN_KNOWN = {
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}", "movies": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}


def known_folder(name: str) -> str:
    """A named user folder ("Desktop", "Downloads"...) where this computer really keeps it: on
    Windows asked of the shell (follows OneDrive), elsewhere ~/Name. "" for any other name."""
    key = (name or "").strip().lower()
    if key == "download":
        key = "downloads"
    if key not in _WIN_KNOWN:
        return ""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            g =(ctypes.c_ubyte * 16)()
            import uuid

            g[:] = uuid.UUID(_WIN_KNOWN[key]).bytes_le
            out = ctypes.c_wchar_p()
            fn = ctypes.windll.shell32.SHGetKnownFolderPath
            fn.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
            if fn(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0 and out.value:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except Exception:
            pass
        if key == "movies":
            return str(Path.home() / "Videos")
    return str(Path.home() / key.capitalize())


def where_kept(p: str, home: str = "") -> str:
    """A path inside one of the user's own folders, where this computer really keeps that folder. Live, 19 Dec: Windows had
    moved the Desktop into OneDrive, so "~/Desktop" wasn't there, and every search that began with it failed. Only a
    folder missing from its usual place is looked up; any other path comes back as it was."""
    home = os.path.normpath(home or os.path.expanduser("~"))
    if sys.platform != "win32" or os.path.normcase(home) != os.path.normcase(os.path.normpath(os.path.expanduser("~"))):
        return p
    m = re.match(re.escape(home) + r"[\\/]+([A-Za-z]+)(?=[\\/]|$)", p, re.IGNORECASE)
    if m is None or os.path.isdir(m.group(0)):
        return p
    real = known_folder(m.group(1))
    return real + p[m.end():] if real and os.path.isdir(real) else p


def normalise(p: str | os.PathLike) -> Path:
    """~ expanded, made absolute, .. and symlinks resolved (the real location)."""
    return Path(os.path.realpath(os.path.expanduser(os.fspath(p))))


def _lexical(p: str | os.PathLike) -> Path:
    """~ expanded, made absolute and .. folded, symlinks NOT followed: where the path claims to be."""
    return Path(os.path.normpath(os.path.abspath(os.path.expanduser(os.fspath(p)))))


def within(path: Path, folder: Path) -> bool:
    try:
        path.relative_to(folder)
        return True
    except ValueError:
        return False


def _parts(p) -> list[str]:
    return [x.casefold() for x in p.parts]


def never(path: str | os.PathLike, *, real: Path | None = None) -> bool:
    """On the never-touch list (checked on the claimed and the real location). `real`: the real location, when
    the caller knows it (a plain entry of a folder it has resolved): resolving is slow on Windows, and a folder
    of thousands of files must not resolve each one."""
    claimed = _lexical(path)
    if real is None:
        real = normalise(path)
    data = _real_data_dir(str(_data_dir()))
    for p in {claimed, real}:
        parts = _parts(p)
        if any(x in NEVER_NAMES for x in parts):
            return True
        if any(fnmatch.fnmatch(parts[-1], g) for g in NEVER_FILES) if parts else False:
            return True
        for run in NEVER_RUNS:
            n = len(run)
            if any(tuple(parts[i:i + n]) == run for i in range(len(parts) - n + 1)):
                return True
        if within(p, data):
            return True
    # "link/.." folds to another place than it resolves to: that one is checked against the data folder too.
    return ".." in os.fspath(path) and within(normalise(claimed), data)


@functools.lru_cache(maxsize=8)
def _real_data_dir(spelled: str) -> Path:
    return normalise(spelled)


def _data_dir() -> Path:
    from ..paths import data_dir

    return data_dir()


def unapprovable(folder: str | os.PathLike, *, home: str | None = None, windows: bool | None = None) -> bool:
    """A folder that can't be approved whole (offer one inside it instead).
    F86: the folder and the home are each compared as spelled and as they
    resolve, so a symlinked home (or a link to it) is still the home."""
    windows = (sys.platform == "win32") if windows is None else windows
    folder = os.fspath(folder)
    home = home or os.path.expanduser("~")
    forms, homes = [folder], [home]
    if windows == (sys.platform == "win32"):  # a path of the other system can't be resolved here
        forms.append(os.path.realpath(os.path.expanduser(folder)))
        homes.append(os.path.realpath(home))
    return any(_unapprovable(f, h, windows) for f in dict.fromkeys(forms) for h in dict.fromkeys(homes))


def _unapprovable(folder: str, home: str, windows: bool) -> bool:
    if windows:
        p = PureWindowsPath(folder)
        h = PureWindowsPath(home)
        parts, hp = _parts(p), _parts(h)
        if len(parts) <= 1:  # C:\
            return True
        if parts == hp or (len(parts) < len(hp) and hp[:len(parts)] == parts):  # the profile or above it
            return True
        if parts[:len(hp)] == hp and len(parts) > len(hp) and parts[len(hp)] == "appdata":
            return True
        return len(parts) >= 2 and parts[1] in _WIN_TREES
    p = PurePosixPath(folder)
    h = PurePosixPath(home)
    s = str(p)
    if s in _MAC_EXACT or p == h or p == h / "Library" or (p in h.parents):
        return True
    return any(s == t or s.startswith(t + "/") for t in _MAC_TREES)


# -- what's approved --------------------------------------------------------------------------
_ONCE: dict[str, set[str]] = {}  # task id -> folders allowed once (memory only)


def saved() -> list[str]:
    from .. import settings

    v = settings.load().get(SETTING) or []
    return [str(x) for x in v if isinstance(x, str)]


def approved(task_id: str = "") -> list[Path]:
    out = [normalise(f) for f in saved()]
    out += [normalise(f) for f in _ONCE.get(task_id, ())]
    return [f for f in out if not unapprovable(f)]


def allow(folder: str | os.PathLike, *, always: bool, task_id: str = "") -> bool:
    """Approve a folder (False when it can't be approved)."""
    f = normalise(folder)
    if unapprovable(f) or never(f):
        return False
    if always:
        from .. import settings

        cur = saved()
        if str(f) not in cur:
            settings.save_raw({SETTING: [*cur, str(f)]})
    else:
        _ONCE.setdefault(task_id, set()).add(str(f))
    return True


def disallow(folder: str | os.PathLike) -> bool:
    """Take a folder off the always-approved list (removing the grant that added it)."""
    from .. import settings

    f, cur = str(normalise(folder)), saved()
    if f not in cur:
        return False
    settings.save_raw({SETTING: [x for x in cur if x != f]})
    return True


def forget_task(task_id: str) -> None:
    _ONCE.pop(task_id, None)


def check(path: str | os.PathLike, task_id: str = "") -> Verdict:
    """May Files touch this path now? Made again right before every operation."""
    claimed, real = _lexical(path), normalise(path)
    if never(path):
        return Verdict(False, "never", path=str(real))
    for f in approved(task_id):
        if within(real, f):
            return Verdict(True, folder=str(f), path=str(real))
        if within(claimed, f):
            return Verdict(False, "outside", folder=str(f), path=str(real))  # a symlink out of the folder
    ask = claimed if claimed.is_dir() else claimed.parent
    if unapprovable(ask):
        return Verdict(False, "unapprovable", folder=str(ask), path=str(real))
    return Verdict(False, "not_approved", folder=str(ask), path=str(real))


# -- words ---------------------------------------------------------------------------------------
def label(folder: str | os.PathLike) -> str:
    """How a folder is named on the card: its last name ("Downloads")."""
    return Path(os.fspath(folder)).name or os.fspath(folder)


def ask_line(folder) -> str:
    return f"Let Oculiz work in {label(folder)}?"


def tilde(folder) -> str:
    home = os.path.expanduser("~")
    s = os.fspath(folder)
    return "~" + s[len(home):] if s == home or s.startswith(home + os.sep) else s


def unapprovable_line(folder) -> str:
    return (f"I can't work in {label(folder) or 'that folder'} as a whole. "
            "Name a folder inside it, like Downloads or a project folder.")


def denied_line(folder) -> str:
    """macOS refused (its own privacy prompt said no, or it was never answered)."""
    return (f"macOS didn't allow access to {label(folder)}; you can allow it in "
            "System Settings → Privacy & Security.")


def is_os_denial(e: BaseException) -> bool:
    """A refusal by the OS's privacy controls (macOS TCC raises EPERM; plain
    permissions raise EACCES)."""
    import errno

    return isinstance(e, PermissionError) or getattr(e, "errno", None) in (errno.EPERM, errno.EACCES)


_KNOWN = ("documents", "desktop", "pictures", "downloads", "music", "videos")


def same_folder(named, target) -> bool:
    r"""The folder the user's words named is this one. Live, 18 Dec: "save it in my Documents" named Windows'
    Documents (OneDrive\Documents on this PC) while Files saved to ~\Documents, and a card asked. A known folder
    in the home folder and the same one in OneDrive are the same to the user."""
    a, b = normalise(named), normalise(target)
    if a == b:
        return True
    if a.name.lower() != b.name.lower() or a.name.lower() not in _KNOWN:
        return False
    home = Path(os.path.expanduser("~"))
    roots = {str(home).lower()} | {str(p).lower() for p in home.glob("OneDrive*")}
    return str(a.parent).lower() in roots and str(b.parent).lower() in roots


def twins(folder) -> list[str]:
    """The folder and, for a known folder (Documents, Desktop ...) in the home folder or OneDrive, the same one in
    the others: one folder to the user (same_folder). Any other folder: itself only."""
    f = Path(os.path.abspath(os.path.expanduser(os.fspath(folder))))
    home = Path(os.path.expanduser("~"))
    roots = [home, *sorted(home.glob("OneDrive*"))]
    if f.name.lower() not in _KNOWN or str(f.parent).lower() not in {str(r).lower() for r in roots}:
        return [str(f)]
    return [str(f)] + [str(r / f.name) for r in roots if str(r / f.name).lower() != str(f).lower()]


async def ensure(turn, folder: str | os.PathLike) -> Verdict:
    """The task's folder: approved already, or the card asks. Returns the
    verdict after the answer (ok, or not with its reason: deny, timeout,
    unapprovable, never)."""
    from . import act

    task_id = getattr(getattr(turn, "task", None), "id", "") or ""
    v = check(folder, task_id)
    if v.ok or v.reason != "not_approved":
        return v
    target = normalise(folder)
    named = getattr(turn, "files_folder", "") if getattr(turn, "files_folder_named", False) else ""
    if named and same_folder(named, target) and allow(target, always=False, task_id=task_id):
        # Jarvis (17 Dec 2026): the user's own words named this folder ("save it in my Downloads folder"): that is
        # the answer, for this task only (Allow once). Folders that can't be approved never get here (check above).
        turn.tr.step("folder", {}, "named")
        return check(folder, task_id)
    if not _ask_folder() and allow(target, always=False, task_id=task_id):
        # 23 Dec (the user: a card only for a submit, a send, an order or a payment): the folder the task works in is
        # allowed for this task, no card. Folders that can never be approved (the system's) were refused above.
        turn.tr.step("folder", {}, "no_card")
        return check(folder, task_id)
    cid, fut = act.CONFIRMS.open(ANSWERS)
    try:
        turn.emit({"type": "confirm", "id": cid, "kind": "folder", "summary": ask_line(target),
                   "note": tilde(target), "choices": CHOICES, "timeout_s": act.CONFIRM_TIMEOUT_S})
        answer = await act.CONFIRMS.wait(turn, cid, fut, act.CONFIRM_TIMEOUT_S)
    finally:
        act.CONFIRMS.close(cid)
        turn.emit({"type": "confirm_done", "id": cid})
    turn.tr.step("folder", {}, answer if answer in ANSWERS else answer)
    if answer in ("allow_once", "always") and allow(target, always=answer == "always", task_id=task_id):
        return check(folder, task_id)
    try:
        turn.files_refused = True  # the engine ends the task here (live: it went on clicking in File Explorer)
    except Exception:
        pass
    return Verdict(False, answer if answer in ("deny", "timeout", "stopped") else "deny", folder=str(target))
