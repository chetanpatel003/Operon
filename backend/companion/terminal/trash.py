"""F81: Oculiz's trash (<data dir>/Trash/<task id>/…, where Files puts what it
deletes so Undo can put it back). Settings shows its size and an Empty button
(which asks first: it can't be undone). Once a part is more than 30 days old,
a card asks "Oculiz's trash has X from more than 30 days ago. Empty it?"
with Empty / Not now; Not now waits 7 days before asking again. Oculiz never
empties it by itself."""

from __future__ import annotations

import os
import shutil

from ... import testclock
from ..platform import links

OLD_DAYS = 30
SNOOZE_DAYS = 7
STAMP = ".oculiz-trashed"          # in each task's folder: when its first file arrived
SNOOZE_SETTING = "files_trash_card_after"


def root():
    from ..platform.files import trash_root

    return trash_root("")


def stamp(task_folder) -> None:
    """Called when a task's trash folder is first made."""
    p = os.path.join(task_folder, STAMP)
    if not os.path.exists(p):
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(str(testclock.now()))
        except OSError:
            pass


def _when(task_folder: str) -> float:
    try:
        with open(os.path.join(task_folder, STAMP), encoding="utf-8") as f:
            return float(f.read().strip() or 0)
    except (OSError, ValueError):
        try:
            return os.lstat(task_folder).st_mtime
        except OSError:
            return testclock.now()


def _size(path: str) -> tuple[int, int]:
    total = count = 0
    for dirpath, _dirs, files in links.walk(path):
        for n in files:
            if n == STAMP:
                continue
            try:
                total += os.lstat(os.path.join(dirpath, n)).st_size
                count += 1
            except OSError:
                pass
    return total, count


def summary(now: float | None = None) -> dict:
    """{bytes, files, old_bytes, old_files}: all of it, and the part more than OLD_DAYS old."""
    now = testclock.now() if now is None else now
    out = {"bytes": 0, "files": 0, "old_bytes": 0, "old_files": 0}
    r = root()
    if not r.exists():
        return out
    for e in os.scandir(r):
        if not e.is_dir(follow_symlinks=False):
            continue
        b, n = _size(e.path)
        out["bytes"] += b
        out["files"] += n
        if now - _when(e.path) > OLD_DAYS * 86400:
            out["old_bytes"] += b
            out["old_files"] += n
    return out


def empty(old_only: bool = False, now: float | None = None) -> dict:
    """Delete for good: everything, or only the part more than OLD_DAYS old. Irreversible: callers ask first."""
    now = testclock.now() if now is None else now
    freed = files = 0
    r = root()
    if not r.exists():
        return {"bytes": 0, "files": 0}
    for e in list(os.scandir(r)):
        if not e.is_dir(follow_symlinks=False):
            continue
        if old_only and now - _when(e.path) <= OLD_DAYS * 86400:
            continue
        b, n = _size(e.path)
        shutil.rmtree(e.path, ignore_errors=True)
        freed += b
        files += n
    return {"bytes": freed, "files": files}


def card_due(now: float | None = None) -> dict | None:
    """The 30-day card's numbers when it's due (old part, not snoozed); else None."""
    from ... import settings

    now = testclock.now() if now is None else now
    after = settings.load().get(SNOOZE_SETTING) or 0
    try:
        if now < float(after):
            return None
    except (TypeError, ValueError):
        pass
    s = summary(now)
    return s if s["old_files"] else None


def snooze(now: float | None = None) -> None:
    from ... import settings

    now = testclock.now() if now is None else now
    settings.save_raw({SNOOZE_SETTING: now + SNOOZE_DAYS * 86400})
