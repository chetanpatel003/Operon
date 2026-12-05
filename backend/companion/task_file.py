"""The task context on disk (phase 3, step e): `<data dir>/companion-task.json`.

It holds the active task and the last 3 summaries, so a crash or restart
within 15 minutes resumes the task, and an older one becomes a summary.

- Saved after each change, debounced (DEBOUNCE_S), and at shutdown (flush).
- User-only (0600), written atomically (a temp file in the same folder, then
  os.replace).
- Cleaned first: snapshot.scrub (field values dropped, the home folder and
  user name replaced), then secrets (the launch token, API keys, bearer
  tokens) and anything image-sized. Typed values never get this far: step
  entries keep no value (tasks.step_entry).

File format (v 1):

    {"v": 1, "saved_at": <unix time>,
     "active": <TaskRecord.to_dict()> | null,
     "recent": ["Guide: \"...\" in System Settings, 2/2 steps (done: guide done)", ...]}

Pending questions aren't saved: they last one turn.
"""

from __future__ import annotations

import atexit
import json
import os
import re
import threading
import time
from pathlib import Path

from .. import paths
from . import tasks

NAME = "companion-task.json"
DEBOUNCE_S = 0.5
VERSION = 1

_SECRETS = [
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),                 # OpenAI / Anthropic / OpenRouter style keys
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),                # Google API keys
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"(?i)\b(?:token|api[_-]?key|secret|password)\s*[=:]\s*\S{8,}"),
    re.compile(r"[A-Za-z0-9+/=]{400,}"),                  # anything image-sized (base64)
]
REDACTED = "[redacted]"


def path() -> Path:
    return paths.data_dir() / NAME


def clean(obj):
    """What may be written: scrubbed, with secrets and screenshots removed."""
    from . import snapshot

    out = snapshot.scrub(obj)
    launch = os.environ.get("OCULIZ_API_TOKEN") or ""

    def text(s: str) -> str:
        if launch and len(launch) >= 8:
            s = s.replace(launch, REDACTED)
        for rx in _SECRETS:
            s = rx.sub(REDACTED, s)
        return s

    def walk(o):
        if isinstance(o, str):
            return text(o)
        if isinstance(o, list):
            return [walk(x) for x in o]
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items() if k not in ("value", "password", "b64", "image")}
        return o

    return walk(out)


def write_atomic(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Saver:
    """Writes a Store's state after each change (debounced) and on flush()."""

    def __init__(self, store: tasks.Store) -> None:
        self.store = store
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._path: Path | None = None  # where the pending write goes (the data folder when it changed)
        store.on_change = self.schedule
        store._saver = self

    def snapshot(self) -> dict:
        a = self.store.active
        return {"v": VERSION, "saved_at": time.time(), "active": a.to_dict() if a is not None else None,
                "recent": list(self.store.recent)}

    def schedule(self) -> None:
        with self._lock:
            self._path = path()
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(DEBOUNCE_S, self.flush)
            self._timer.daemon = True
            self._timer.start()

    def flush(self) -> None:
        """Write now (the timer's end, and shutdown)."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            target, self._path = self._path or path(), None
            try:
                write_atomic(target, clean(self.snapshot()))
            except Exception:
                pass  # never break a turn over the task file


def load() -> dict | None:
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("v") == VERSION else None
    except Exception:
        return None


def restore(store: tasks.Store) -> tasks.TaskRecord | None:
    """Put the saved state back: a task active within the last 15 minutes
    is active again; an older one becomes a summary. The active task it
    restored, or None."""
    d = load()
    if not d:
        return None
    store.recent = [str(x) for x in (d.get("recent") or [])][-tasks.RECENT_MAX:]
    a = d.get("active")
    if not a:
        return None
    try:
        rec = tasks.TaskRecord.from_dict(a)
    except Exception:
        return None
    if rec.state != "active":
        return None
    if store.clock() - rec.active_at > tasks.IDLE_EXPIRE_S:
        store.end(rec, "expired", "idle")  # its summary joins the recent ones
        return None
    store.active = rec
    store._event("restored", rec)
    return rec


_restored = False
_saver: Saver | None = None


def start(state) -> None:
    """At each turn (cheap after the first): once per process, restore the
    saved task into `state` (session.STATE); then make sure its store is
    saved after every change. Flushed at exit."""
    global _restored, _saver
    if not _restored:
        _restored = True
        atexit.register(flush)
        rec = restore(state.tasks)
        if rec is not None and rec.lead == "guide":
            state.resume_guide(rec)  # back without a target: the next turn looks again
    store = state.tasks
    if not isinstance(getattr(store, "_saver", None), Saver):
        _saver = Saver(store)


def flush() -> None:
    """Write the pending save now (the backend's shutdown path and atexit)."""
    if _saver is not None:
        _saver.flush()


def _reset_for_tests() -> None:
    global _restored, _saver
    _restored, _saver = False, None
