"""Phase 8: the pipe stages after a read (sort, head, tail, grep, wc, uniq;
Sort-Object, Select-Object -First/-Last, Where-Object), applied by code to
the read's rows: the model sees the result, and find-then-open opens from it.
No shell: each stage is a Python operation on the rows."""

from __future__ import annotations

import copy
import re

_KEY = {"time": "mtime", "modified": "mtime", "accessed": "mtime", "size": "size", "name": "name",
        "memory": "memory", "cpu": "cpu", "free": "free", "used": "used"}


def _rows_key(out: dict) -> str | None:
    for k in ("entries", "rows", "items", "apps"):
        if isinstance(out.get(k), list):
            return k
    return None


def _val(r, key: str):
    if isinstance(r, str):
        return r.lower()
    v = r.get(_KEY.get(key, key))
    if v is None and key in ("time", "modified"):
        v = r.get("modified")
    return (v.lower() if isinstance(v, str) else v) if v is not None else 0


def _sort(rows: list, key: str, reverse: bool) -> list:
    try:
        return sorted(rows, key=lambda r: _val(r, key), reverse=reverse)
    except TypeError:
        return rows


def total_blocks(rows: list) -> int:
    """ls -l's "total": the 512-byte blocks the listed files use (each file rounded up to 4 KB, as on APFS/NTFS)."""
    n = 0
    for r in rows:
        size = int((r.get("size") or 0) if isinstance(r, dict) else 0)
        n += -(-size // 4096) * 8
    return n


def apply(out, cmd) -> dict:
    """The read's output after the command's own ordering (ls -t, -S, -r) and its pipe stages."""
    if not isinstance(out, dict):
        return out
    rk = _rows_key(out)
    if rk is None:
        return out
    out = copy.copy(out)
    rows = list(out[rk])
    a = getattr(cmd, "args", {}) or {}
    # Step 12: `ls -l FOLDER` prints a "total N" line before the entries, as the real command does; head -n counts it.
    total_line = cmd.verb == "list" and bool(a.get("long")) and rk == "entries"
    if total_line:
        out["total_line"] = f"total {total_blocks(rows)}"
    if cmd.verb == "list" and a.get("sort") and rk == "entries" and not out.get("sorted"):
        key = str(a["sort"])
        desc = key in ("time", "modified", "size")
        rows = _sort(rows, key, desc != bool(a.get("reverse")))
    for f in getattr(cmd, "filters", None) or []:
        k, fa = f.kind, f.args
        if k == "sort":
            by = fa.get("by") or ("size" if fa.get("numeric") else "name")
            rows = _sort(rows, by, bool(fa.get("reverse")))
        elif k == "head":
            n = int(fa.get("n") or 10)
            rows = rows[: max(0, n - 1) if total_line else n]  # the total line is the first of the n
            total_line = False
        elif k == "tail":
            rows = rows[-int(fa.get("n") or 10):]
        elif k == "grep":
            needle = str(fa.get("needle") or "")
            rx = re.compile(re.escape(needle), re.I if fa.get("ignore_case", True) else 0)
            hit = lambda r: bool(rx.search(r if isinstance(r, str) else str(r.get("name") or "")))  # noqa: E731
            rows = [r for r in rows if hit(r) != bool(fa.get("invert"))]
        elif k == "uniq":
            seen, keep = set(), []
            for r in rows:
                n = r if isinstance(r, str) else r.get("name")
                if n not in seen:
                    seen.add(n)
                    keep.append(r)
            rows = keep
        elif k == "where":
            rows = [r for r in rows if _where(r, fa)]
        elif k == "count":
            out[rk] = rows
            out["total"] = len(rows)
            out["counted"] = len(rows)
            return out
    out[rk] = rows
    if "total" in out:
        out["total"] = len(rows)
    out["sorted"] = True
    return out


def _where(r, fa: dict) -> bool:
    v = _val(r, str(fa.get("prop") or "name"))
    want = fa.get("value")
    op = str(fa.get("op") or "eq").lower()
    try:
        if op in ("gt", "ge", "lt", "le"):
            w = float(want)
            v = float(v)
            return {"gt": v > w, "ge": v >= w, "lt": v < w, "le": v <= w}[op]
    except (TypeError, ValueError):
        return False
    s, w = str(v).lower(), str(want or "").lower()
    if op in ("eq", "ieq"):
        return s == w
    if op in ("ne",):
        return s != w
    if op in ("like", "ilike"):
        import fnmatch

        return fnmatch.fnmatch(s, w)
    if op in ("match", "imatch"):
        return bool(re.search(w, s))
    return True
