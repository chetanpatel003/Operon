"""The engine's local trace: one JSON-lines file per task, so a failed first run can be read afterwards.

<data dir>/logs/engine/<task id>.jsonl, user-only (0600), never uploaded or synced, kept KEEP_DAYS days (older files
are removed when a new task starts). Each line: ts, ms since the task began, event, and its fields.

What it holds: the mode, each look (controls count, whether a frame was sent and its pixel size), each command line's
kind, its target's role and name (screen text, cut to 60 characters), the safety rule that fired and its verdict,
what happened, and timings. What it never holds: a typed or selected value (only its length), a frame's contents,
the user's words (only their length), the model's say/ask/done words (only their length).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Optional

from ... import paths

KEEP_DAYS = 7
DIR_NAME = "engine"
_VALUE_KINDS = {"type", "select"}


def trace_dir() -> Path:
    return paths.data_dir() / "logs" / DIR_NAME


def prune(now: Optional[float] = None) -> int:
    d = trace_dir()
    if not d.is_dir():
        return 0
    cutoff = (now or time.time()) - KEEP_DAYS * 86400
    n = 0
    for p in d.glob("*.jsonl"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
                n += 1
        except OSError:
            pass
    return n


def command_fields(cmd: Any) -> dict:
    """A command, as the trace keeps it: never its value or words."""
    kind = getattr(getattr(cmd, "kind", None), "value", str(getattr(cmd, "kind", "")))
    out: dict = {"kind": kind}
    if getattr(cmd, "ref", None) is not None:
        out["ref"] = cmd.ref
    if kind in _VALUE_KINDS:
        out["value_len"] = len(getattr(cmd, "text", "") or "")
    elif kind in ("say", "ask", "done", "wait_for"):
        out["words_len"] = len(getattr(cmd, "text", "") or "")
    elif kind in ("click_at", "drag", "hover", "point"):
        out["label_len"] = len(getattr(cmd, "text", "") or "")
    elif kind == "key":
        out["key"] = cmd.key
    elif kind == "scroll":
        out["direction"] = cmd.direction
        if getattr(cmd, "amount", 0):
            out["amount"] = cmd.amount
        if getattr(cmd, "x", None) is not None:
            out["at_point"] = True
    elif kind == "open_url":
        from urllib.parse import urlsplit

        out["host"] = urlsplit(cmd.url).hostname or ""
    # Freefall parity: how a click was made (never where: points aren't kept)
    if kind in ("click", "click_at", "drag"):
        if getattr(cmd, "button", "left") != "left":
            out["button"] = cmd.button
        if getattr(cmd, "count", 1) != 1:
            out["count"] = cmd.count
        if getattr(cmd, "mods", ()):
            out["mods"] = list(cmd.mods)
    return out


def target_fields(ctl: Any) -> dict:
    if ctl is None:
        return {}
    out = {"role": getattr(ctl, "role", ""), "name": (getattr(ctl, "name", "") or "")[:60]}
    if getattr(ctl, "secure", False):
        out["secure"] = True
    return out


class EngineTrace:
    def __init__(self, task_id: str, *, enabled: bool = True, clock=time.monotonic) -> None:
        self.task_id = task_id
        self.enabled = enabled
        self._clock = clock
        self._t0 = clock()
        self.records: list[dict] = []  # also kept in memory (tests, the doctor's last-run line)
        self._path: Optional[Path] = None
        if enabled:
            try:
                prune()
                d = trace_dir()
                d.mkdir(parents=True, exist_ok=True)
                os.chmod(d, 0o700)
                safe = "".join(ch for ch in task_id if ch.isalnum() or ch in "-_")[:64] or "task"
                self._path = d / f"{safe}.jsonl"
            except OSError:
                self._path = None

    @property
    def path(self) -> Optional[Path]:
        return self._path

    def event(self, event: str, **fields: Any) -> dict:
        rec = {"ts": round(time.time(), 3), "ms": int((self._clock() - self._t0) * 1000), "task_id": self.task_id,
               "event": event, **fields}
        self.records.append(rec)
        if self._path is not None:
            try:
                fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                try:
                    os.write(fd, (json.dumps(rec, default=str) + "\n").encode("utf-8"))
                finally:
                    os.close(fd)
            except OSError:
                pass
        return rec
