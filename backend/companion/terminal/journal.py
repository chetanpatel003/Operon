"""F80: the undo journal on disk, one file per task:
<data dir>/undo/<task id>.json (user-only, written atomically). It holds
what Files changed (paths, and each file's size and modification time after
the change) so "undo that" works after a restart too; undo checks each file
against that first and skips one changed since. Local only: never uploaded,
traced or sent to a model. Kept 30 days."""

from __future__ import annotations

import json
import os
import re
import tempfile

from ... import testclock

KEEP_DAYS = 30
_SAFE = re.compile(r"[^A-Za-z0-9_-]")


def folder():
    from ...paths import data_dir

    return data_dir() / "undo"


def _file(task_id: str):
    return folder() / (_SAFE.sub("_", task_id or "no-task")[:64] + ".json")


def save(task_id: str, entries: list[dict], what: str) -> None:
    """The task's journal, replaced whole (a task's later turns add to it)."""
    if not entries:
        return
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    rec = {"task_id": task_id, "at": testclock.now(), "what": what, "entries": entries}
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".j-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, _file(task_id))
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def load(task_id: str) -> dict | None:
    try:
        rec = json.loads(_file(task_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and isinstance(rec.get("entries"), list) else None


def latest() -> dict | None:
    """The newest journal still on disk (within KEEP_DAYS), or None."""
    prune()
    best = None
    d = folder()
    if not d.exists():
        return None
    for p in d.glob("*.json"):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("entries") and (best is None or rec.get("at", 0) > best.get("at", 0)):
            best = rec
    return best


def forget(task_id: str) -> None:
    try:
        _file(task_id).unlink()
    except OSError:
        pass


def prune(now: float | None = None) -> int:
    now = testclock.now() if now is None else now
    n = 0
    d = folder()
    if not d.exists():
        return 0
    for p in d.glob("*.json"):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
            if now - float(rec.get("at", 0)) > KEEP_DAYS * 86400:
                p.unlink()
                n += 1
        except (OSError, ValueError, TypeError):
            continue
    return n
