"""Phase 8: system reads for Files (P3, P4): memory, what's running, the
system version, battery, disk space. psutil and the standard library only:
no command is run. Rows carry names and numbers, never user names, command
lines or serial numbers."""

from __future__ import annotations

import os
import platform as _platform
import shutil
import sys

from . import links

ROWS_MAX = 50


def _psutil():
    import psutil

    return psutil


def memory() -> dict:
    m = _psutil().virtual_memory()
    return {"total": m.total, "used": m.total - m.available, "available": m.available, "percent": m.percent}


def processes(sort: str = "", name: str = "", limit: int | None = None) -> dict:
    ps = _psutil()
    rows: dict[str, dict] = {}
    for p in ps.process_iter(["name", "memory_info", "cpu_percent"]):
        info = p.info
        n = info.get("name") or ""
        if not n or (name and name.lower() not in n.lower()):
            continue
        mem = getattr(info.get("memory_info"), "rss", 0) or 0
        r = rows.setdefault(n, {"name": n, "memory": 0, "cpu": 0.0, "count": 0})
        r["memory"] += mem
        r["cpu"] += info.get("cpu_percent") or 0.0
        r["count"] += 1
    out = sorted(rows.values(), key=lambda r: r["cpu" if sort == "cpu" else "memory"], reverse=True)
    return {"rows": out[:min(limit or ROWS_MAX, ROWS_MAX)], "total": len(out)}


def system_info(os_name: str | None = None) -> dict:
    if sys.platform == "darwin":
        ver = _platform.mac_ver()[0]
        name = f"macOS {ver}" if ver else "macOS"
    elif sys.platform.startswith("win"):
        name = f"Windows {_platform.release()} ({_platform.version()})"
    else:
        name = f"{_platform.system()} {_platform.release()}"
    return {"os": name, "machine": _platform.machine(), "cpus": os.cpu_count() or 0, "memory": memory()["total"]}


def battery() -> dict | None:
    b = _psutil().sensors_battery()
    if b is None:
        return None
    return {"percent": round(b.percent), "plugged": bool(b.power_plugged)}


def disk(path: str | None = None) -> dict:
    p = path or (os.path.expanduser("~") if not sys.platform.startswith("win") else os.environ.get("SystemDrive", "C:")
                 + "\\")
    u = shutil.disk_usage(p)
    return {"path": p, "total": u.total, "used": u.used, "free": u.free}


# -- P4: caches and the system Trash ----------------------------------------------------------------------------
MAC_TRASH_BLOCKED = "macOS blocks this; empty it from the Trash in your Dock."


def cache_roots() -> list[str]:
    """Where per-user caches live: ~/Library/Caches (macOS), %LOCALAPPDATA%\\Temp (Windows). Nothing else."""
    if sys.platform.startswith("win"):
        t = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Temp")
        return [t] if os.environ.get("LOCALAPPDATA") else []
    from ..terminal import home

    return [os.path.join(home(), "Library", "Caches")]


def _in_cache(path: str) -> str:
    real = os.path.realpath(path)
    for r in cache_roots():
        rr = os.path.realpath(r)
        if os.path.dirname(real) == rr and not os.path.islink(path):
            return rr
    from .files import FilesError

    raise FilesError("refused", "I only clear the caches folder itself.")


def trash_cache(path: str, task_id: str) -> dict:
    """One item directly inside the caches folder, moved into Oculiz's trash (Undo puts it back)."""
    from . import files as F
    from ..terminal import trash as trash_mod

    _in_cache(path)
    if not os.path.lexists(path):
        raise F.FilesError("missing", "That cache is gone already.")
    d = F.free_name(F.trash_root(task_id or "no-task") / "Caches" / os.path.basename(path))
    d.parent.mkdir(parents=True, exist_ok=True)
    trash_mod.stamp(F.trash_root(task_id or "no-task"))
    size = F.size(path, task_id, anywhere=True, on_disk=False).get("bytes", 0)  # as its card counted them
    try:
        links.move(path, d)
    except OSError as e:
        raise F.FilesError("denied", "Something is using that cache, so I left it.") from e
    return {"op": "cache_trash", "from": path, "to": str(d), "bytes": size, "after": [size]}


def restore_cache(j: dict) -> bool:
    src, dst = j["to"], j["from"]
    try:
        _in_cache(dst)
    except Exception:  # noqa: BLE001
        return False
    if os.path.lexists(dst) or not os.path.lexists(src):
        return False
    links.move(src, dst)
    return True


def recycle_bin() -> dict:
    """Windows: the Recycle Bin's size and item count (SHQueryRecycleBinW), read only."""
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]

    info = Info(ctypes.sizeof(Info), 0, 0)
    ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    return {"bytes": int(info.i64Size), "items": int(info.i64NumItems)}


def empty_system_trash(os_name: str | None = None) -> dict:
    """Windows: empty the Recycle Bin (no sound, no progress, no Windows prompt: Oculiz's card asked). macOS
    blocks apps from emptying the Trash: refused, with where to do it."""
    from .files import FilesError

    if not (os_name or sys.platform).lower().startswith("win"):
        raise FilesError("refused", MAC_TRASH_BLOCKED)
    import ctypes

    before = _recycle()
    flags = 0x1 | 0x2 | 0x4  # SHERB_NOCONFIRMATION | NOPROGRESSUI | NOSOUND
    r = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
    if r not in (0, -2147418113):  # S_OK, or E_UNEXPECTED when it was already empty
        raise FilesError("failed", "Windows didn't empty the Recycle Bin.")
    return {"op": "none", "bytes": before["bytes"], "items": before["items"]}


def _recycle() -> dict:
    """recycle_bin(), replaced in tests."""
    return recycle_bin()
