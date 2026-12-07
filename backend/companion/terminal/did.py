"""Phase 8 (step i): "What Oculiz did", the local log in Settings. One line per
change Files made, in plain English (the fact line code wrote after it
worked), newest first, grouped by day and task, with Undo on each line that
can still be undone (its own undo records, F80) and the turn's trace id
behind Show details. Kept 30 days, user-only, written atomically. Local
only: never uploaded, never sent to a model, and not in any prompt
(tests/test_terminal_safety.py)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid

from ... import testclock

KEEP_DAYS = 30
MAX_LINES = 5000
_LOCK = threading.Lock()


def _file():
    from ...paths import data_dir

    return data_dir() / "files-did.json"


def _load() -> list[dict]:
    try:
        rows = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return rows if isinstance(rows, list) else []


def _save(rows: list[dict]) -> None:
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".did-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rows, fh)
        os.chmod(tmp, 0o600)
        os.replace(tmp, f)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _fresh(rows: list[dict], now: float) -> list[dict]:
    return [r for r in rows if now - float(r.get("at", 0)) <= KEEP_DAYS * 86400][-MAX_LINES:]


def add(line: str, *, task_id: str, trace_id: str, verb: str, undo: list[dict] | None) -> str:
    """One change that happened. `undo`: its own journal records ([] or None: nothing to undo)."""
    if not line:
        return ""
    now = testclock.now()
    rid = uuid.uuid4().hex[:12]
    with _LOCK:
        rows = _fresh(_load(), now)
        rows.append({"id": rid, "at": now, "task_id": task_id, "trace_id": trace_id, "verb": verb, "line": line,
                     "undo": list(undo or []), "undone": False})
        _save(rows)
    return rid


def listing() -> dict:
    """Newest first, grouped by day, then task: {"days": [{"day", "tasks": [{"task_id", "lines": [...]}]}]}."""
    import datetime

    now = testclock.now()
    with _LOCK:
        rows = _fresh(_load(), now)
    days: dict[str, dict[str, list]] = {}
    for r in reversed(rows):
        day = datetime.datetime.fromtimestamp(r["at"]).strftime("%A %-d %B") if os.name != "nt" else \
            datetime.datetime.fromtimestamp(r["at"]).strftime("%A %#d %B")
        days.setdefault(day, {}).setdefault(r.get("task_id") or "", []).append(
            {"id": r["id"], "line": r["line"], "time": datetime.datetime.fromtimestamp(r["at"]).strftime("%H:%M"),
             "can_undo": bool(r.get("undo")) and not r.get("undone"), "undone": bool(r.get("undone")),
             "trace_id": r.get("trace_id", "")})
    return {"days": [{"day": d, "tasks": [{"task_id": t, "lines": ls} for t, ls in ts.items()]}
                     for d, ts in days.items()]}


def undo(rid: str) -> dict:
    """Undo one line: its own records, newest first, each checked against what's on disk now."""
    from ..platform import files as F

    with _LOCK:
        rows = _load()
        row = next((r for r in rows if r.get("id") == rid), None)
        if row is None or row.get("undone") or not row.get("undo"):
            return {"ok": False, "restored": 0, "skipped": 0}
        out = F.undo(row["undo"], row.get("task_id", ""))
        if out["restored"]:
            row["undone"] = True
            _save(rows)
    return {"ok": bool(out["restored"]), **out}
