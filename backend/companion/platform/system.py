"""Phase 8: system reads for Files (P3, P4): memory, what's running, the
system version, battery, disk space. psutil and the standard library only:
no command is run. Rows carry names and numbers, never user names, command
lines or serial numbers."""

from __future__ import annotations

import os
import platform as _platform
import shutil
import sys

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
