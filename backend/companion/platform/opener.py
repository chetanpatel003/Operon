"""Phase 8: opening things for Files (the only module that does). A document,
picture, video or folder opens in its own app; reveal shows it selected in
Finder or File Explorer; a web page opens in the default browser.

Each call starts one fixed program with an argument list built here
(terminal/programs.py), never a shell: /usr/bin/open on macOS; on Windows
os.startfile (the file's own app) and explorer.exe for /select. The path is
checked against the never-touch list right before.
"""

from __future__ import annotations

import os
import sys

from .. import folders
from .files import FilesError

TIMEOUT_S = 10


def os_kind(os_name: str | None = None) -> str:
    n = (os_name or sys.platform).lower()
    return "win" if n.startswith("win") else "mac"


_SYSTEM = ("/etc", "/private/etc", "/System", "/usr", "/bin", "/sbin", "/Library", "/private/var/db", "/var/db",
           "/dev", "/cores", "/private/etc", "c:\\windows", "c:\\program files", "c:\\programdata")


def system_path(path: str) -> bool:
    """A system file or folder (opening it isn't what Files does): /etc, /System, /usr, /Library, C:\\Windows…"""
    real = os.path.realpath(path)
    for p in {path, real}:
        low = p.replace("/", "\\").lower() if (len(p) > 1 and p[1] == ":") else p
        for s in _SYSTEM:
            s2 = s.lower() if s.startswith("c:") else s
            if low == s2 or low.startswith(s2 + ("\\" if s.startswith("c:") else "/")):
                return True
    return False


def _check(path: str) -> str:
    if folders.never(path):
        raise FilesError("refused", "That's somewhere Oculiz never touches.")
    if system_path(path):
        raise FilesError("refused", "That's a system file, so I left it.")
    if not os.path.lexists(path):
        raise FilesError("missing", "That isn't there.")
    return path


def _run(argv: list[str], check: bool = True) -> None:
    """Every program this module starts goes through here (tests replace it: tests/conftest.py)."""
    from . import proc

    r = proc.call(argv, capture_output=True, timeout=TIMEOUT_S, check=False)
    if check and r.returncode != 0:
        raise FilesError("failed", "That didn't open.")


def _chosen_elsewhere(path: str) -> bool:
    """Whether the user set a non-Office app as the default for this kind of file."""
    try:
        import winreg

        key = (r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts" + "\\"
               + os.path.splitext(path)[1].lower() + r"\UserChoice")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            prog = str(winreg.QueryValueEx(k, "ProgId")[0]).lower()
    except (OSError, ImportError):
        return False
    return not any(n in prog for n in ("excel", "word", "powerpoint"))


def open_path(path: str, os_name: str | None = None, app: str | None = None) -> dict:
    p = _check(path)
    if os_kind(os_name) == "mac":
        _run(["/usr/bin/open", *(["-a", app] if app else []), "--", p])
    elif app:
        raise FilesError("failed", "Opening in a named app isn't something I do on Windows yet.")
    else:
        from . import office

        if not os.path.isdir(p) and office.installed(p) and not _chosen_elsewhere(p):
            # Straight to Excel or Word: Windows may otherwise ask which app (behind everything), and say nothing.
            return {"path": p, "folder": False, "front": office.show(p)}
        from . import proc

        proc.startfile(p)  # the user's own file, opened with its app on their request
    return {"path": p, "folder": os.path.isdir(p)}


def reveal(path: str, os_name: str | None = None) -> dict:
    p = _check(path)
    if os_kind(os_name) == "mac":
        _run(["/usr/bin/open", "-R", "--", p])
    else:
        _run(["explorer.exe", "/select," + p], check=False)  # explorer.exe's exit code says nothing useful
    return {"path": p}


def open_url(url: str, os_name: str | None = None, app: str | None = None) -> dict:
    from urllib.parse import urlparse

    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise FilesError("refused", "I open web pages only (http and https).")
    from .. import tab_reuse

    if not app and tab_reuse.reuse(url):  # F2: that page is already open in a tab: show it, don't open another
        return {"url": url, "host": u.hostname, "reused": True}
    if os_kind(os_name) == "mac":
        _run(["/usr/bin/open", *(["-a", app] if app else []), url])
    else:
        from . import proc

        proc.startfile(url)  # opens the default browser
    if not app:
        tab_reuse.note_opened(url)
    return {"url": url, "host": u.hostname}


def file_manager(os_name: str | None = None) -> str:
    return "Finder" if os_kind(os_name) == "mac" else "File Explorer"
