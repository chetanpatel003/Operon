"""The unsupported-commands log: <data dir>/logs/unsupported-commands.jsonl.
One line per refused command: when, the dialect, the kind of refusal
(never, unknown, office, dev) and the command's shape (its command words and
flags, never its arguments: no paths, names, URLs or text). Local only."""

from __future__ import annotations

import json
import os
import threading
import time

from .command import Round

_lock = threading.Lock()
MAX_BYTES = 1_000_000


def path():
    from ...paths import data_dir

    return data_dir() / "logs" / "unsupported-commands.jsonl"


def record(rnd: Round) -> None:
    rows = [{"ts": round(time.time()), "dialect": c.dialect, "kind": c.kind or c.status, "shape": c.shape}
            for c in rnd.refused if c.shape or c.kind]
    if not rows:
        return
    try:
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            if p.exists() and p.stat().st_size > MAX_BYTES:
                os.replace(p, p.with_suffix(".jsonl.1"))
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
    except OSError:
        pass


def read() -> list[dict]:
    try:
        return [json.loads(x) for x in path().read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []
