"""Routing decision log — every routed query is recorded locally as JSONL.

Mirrors PRD Section 13.3 (routing decision record). Stored only on the user's
machine, in data/routing_log.jsonl.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .models import RoutingLogEntry
from .paths import data_dir

def log_path() -> Path:
    """Resolved when called (F6), so a data dir set after import is honoured."""
    return data_dir() / "routing_log.jsonl"


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def append(entry: RoutingLogEntry) -> None:
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(entry.model_dump_json() + "\n")


def read_recent(limit: int = 50) -> list[dict]:
    path = log_path()
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    out = [json.loads(line) for line in lines[-limit:]]
    out.reverse()
    return out
