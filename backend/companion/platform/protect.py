"""P9: start a backup, run Defender's quick scan, and list what in Downloads
deserves a second look. The list reads names, kinds and where each file came
from; it never opens or runs one."""

from __future__ import annotations

import ntpath
import os
import plistlib
import sys
from urllib.parse import urlsplit

from . import files as F
from . import proc
from .files import FilesError

RISKY = {"installer": ("pkg", "mpkg", "exe", "msi", "msix", "appx", "deb"),
         "disk image": ("dmg", "iso", "img"),
         "script": ("sh", "command", "tool", "ps1", "bat", "cmd", "vbs", "js", "jse", "wsf", "py", "scpt", "jar",
                    "reg", "scr", "hta", "lnk", "app")}
ROWS = 8


# -- backup ------------------------------------------------------------------------------------------------------------
def backup_now(os_name: str = "mac") -> dict:
    from ..terminal import programs

    if os_name == "win":
        r = proc.run([programs.path("fhmanagew", win=True), "-backupnow"], timeout=60)
    else:
        r = proc.run([programs.path("tmutil"), "startbackup"], timeout=60)
    if r.returncode != 0:
        raise FilesError("failed", "The backup didn't start.")
    return {"op": "none"}


# -- the virus scan (Windows) ------------------------------------------------------------------------------------------
def _defender() -> str:
    from ..terminal import programs

    return ntpath.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender",
                       programs.path("mpcmdrun", win=True))


def virus_scan(os_name: str = "win", cancel=None, progress=None) -> dict:
    if progress:
        progress("Quick scan running")
    try:
        r = proc.stream([_defender(), "-Scan", "-ScanType", "1"], timeout=1800, cancel=cancel)
    except proc.Stopped:
        raise FilesError("stopped", "Stopped the scan. It hadn't finished checking.") from None
    if r.returncode not in (0, 2):
        raise FilesError("failed", "Windows wouldn't let me run the scan. You can start it in Windows Security.")
    return {"op": "none", "found": r.returncode == 2}


# -- what in Downloads deserves a second look --------------------------------------------------------------------------
def _host(url: str) -> str:
    return (urlsplit(str(url)).hostname or "")[:60]


def _where_from(path: str, os_name: str) -> str:
    """The web site a download came from, by the system's own note on the file; "" when there is none."""
    if os_name == "win":
        try:
            with open(path + ":Zone.Identifier", encoding="utf-8", errors="ignore") as f:
                lines = f.read(4000).splitlines()
        except OSError:
            return ""
        for key in ("HostUrl=", "ReferrerUrl="):
            for line in lines:
                if line.startswith(key) and _host(line[len(key):]):
                    return _host(line[len(key):])
        return ""
    if sys.platform != "darwin":
        return ""
    import ctypes

    libc = ctypes.CDLL(None)
    name = b"com.apple.metadata:kMDItemWhereFroms"
    libc.getxattr.restype = ctypes.c_ssize_t
    libc.getxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32,
                              ctypes.c_int]
    raw = os.fsencode(path)
    size = libc.getxattr(raw, name, None, 0, 0, 1)  # 1: the file itself, never what a link points at
    if not 0 < size < 100_000:
        return ""
    buf = ctypes.create_string_buffer(size)
    if libc.getxattr(raw, name, buf, size, 0, 1) != size:
        return ""
    try:
        urls = plistlib.loads(buf.raw)
    except (ValueError, plistlib.InvalidFileException):
        return ""
    return next((_host(u) for u in urls if _host(u)), "") if isinstance(urls, list) else ""


def suspicious(folder: str, task_id: str, os_name: str = "mac") -> dict:
    root = F._guard(folder, task_id, anywhere=True)
    hits = []
    try:
        entries = list(os.scandir(root))
    except OSError as e:
        raise FilesError("failed", "I couldn't look in that folder.") from e
    for entry in entries:
        ext = entry.name.rsplit(".", 1)[-1].lower() if "." in entry.name else ""
        kind = next((k for k, exts in RISKY.items() if ext in exts), "")
        if not kind:
            continue
        try:
            changed = entry.stat(follow_symlinks=False).st_mtime
        except OSError:
            continue
        hits.append((changed, entry.name, kind, _where_from(entry.path, os_name)))
    hits.sort(reverse=True)
    return {"total": len(hits), "items": [{"name": n, "kind": k, "from": w} for _, n, k, w in hits[:ROWS]]}
