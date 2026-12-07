"""Words for fact lines and cards, written by code: a file's name, a folder's
short name, "3 files", "1.2 GB", "2 days ago"."""

from __future__ import annotations

import ntpath
import posixpath
import time


def _pm(p: str):
    return ntpath if ("\\" in p or (len(p) > 1 and p[1] == ":")) else posixpath


def name(path: str) -> str:
    p = str(path).rstrip("\\/")
    return _pm(p).basename(p) or p


def where(path: str, home: str = "") -> str:
    """A folder as people say it: "Downloads", "your home folder", "Pictures/Trip"."""
    p = str(path).rstrip("\\/")
    pm = _pm(p)
    h = (home or "").rstrip("\\/")
    if h and pm.normcase(p) == pm.normcase(h):
        return "your home folder"
    if h and pm.normcase(p).startswith(pm.normcase(h) + pm.sep):
        rel = p[len(h) + 1:]
        parts = rel.replace("\\", "/").split("/")
        return "/".join(parts[-2:]) if len(parts) > 2 else rel.replace("\\", "/")
    return pm.basename(p) or p


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def things(paths: list[str], *, kind: str = "file") -> str:
    """One name, two names, or "12 files"."""
    names = [name(p) for p in paths]
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return plural(len(names), kind)


def size(n: int | float | None) -> str:
    if n is None:
        return "an unknown amount"
    n = float(n)
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            if unit == "bytes":
                return f"{int(n)} byte{'s' if int(n) != 1 else ''}"
            return f"{n:.1f} {unit}" if n < 10 else f"{n:.0f} {unit}"
        n /= 1000
    return f"{n:.0f} TB"


def when(mtime: float | None, now: float | None = None) -> str:
    if mtime is None:
        return "at an unknown time"
    d = ((now or time.time()) - mtime) / 86400
    if d < 1:
        return "today"
    if d < 2:
        return "yesterday"
    if d < 30:
        return f"{int(d)} days ago"
    return time.strftime("%d %B %Y", time.localtime(mtime)).lstrip("0")


def a_kind(kind: str) -> str:
    return {"image": "a picture", "screenshot": "a screenshot", "pdf": "a PDF", "document": "a document",
            "folder": "a folder", "video": "a video", "audio": "an audio file", "archive": "an archive",
            "installer": "an installer", "app": "an app"}.get(kind, "a file")
