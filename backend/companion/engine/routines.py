"""E3, run it again: a finished task saved as a routine, rerun by name ("do my morning tabs again").

The model decides, never a word table. The planner sees the saved routines' names and the last finished task, and may
write
    routine save "morning tabs"   save the last finished task under that name
    routine run "morning tabs"    do that routine now
A rerun plans again on the fresh screen from the routine's own words: every step goes through safety, act() and the
trust gate as on the first run. Nothing is replayed blindly.

What is kept (local only, <data dir>/engine-routines/<id>.json, user-only): the name, the user's own words for the task
with secret-shaped values scrubbed (debug_trace's scrub: keys, tokens; plus anything after "password", "PIN" or
"code"), and the plan's step lines (the planner's step texts and code-written command lines, which never hold a typed
value). Never a typed value, a screenshot or a position.

The skills store (backend/skills.py) holds Guide recordings with control fingerprints, which the old companion
replays; an engine routine is a different thing, so it has its own folder (same atomic writes).
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Optional

from ... import paths, skills

MAX_ROUTINES = 50
MAX_NAME = 60
DIR_NAME = "engine-routines"

_SECRET_AFTER = re.compile(r"\b(password|passcode|pin|otp|one[- ]time code|code|cvv|card number)\b(\s*(?:is|:|=)?\s*)"
                           r"(\S+)", re.IGNORECASE)


def _dir() -> Path:
    d = paths.data_dir() / DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40]


def clean_name(name: str) -> str:
    return " ".join(str(name or "").split())[:MAX_NAME]


def scrub(words: str) -> str:
    """The user's words as they're saved: secret-shaped values gone."""
    from ..debug_trace import scrub as scrub_known

    s = str(scrub_known(str(words or "")))
    return _SECRET_AFTER.sub(lambda m: m.group(1) + m.group(2) + "[removed]", s)[:600]


def all_routines() -> list[dict]:
    out = []
    for p in _dir().glob("*.json"):
        d = skills._read(p, None)
        if isinstance(d, dict) and d.get("name") and d.get("goal"):
            out.append(d)
    out.sort(key=lambda r: r.get("updated", 0), reverse=True)
    return out


def names() -> list[str]:
    return [r["name"] for r in all_routines()]


def get(name: str) -> Optional[dict]:
    s = slug(name)
    if not s:
        return None
    d = skills._read(_dir() / f"{s}.json", None)
    if isinstance(d, dict) and d.get("goal"):
        return d
    # the model may say it a little differently ("morning tabs" vs "my morning tabs"): the closest saved name
    want = set(s.split("-")) - {"my", "the", "a"}
    best, score = None, 0.0
    for r in all_routines():
        have = set(slug(r["name"]).split("-")) - {"my", "the", "a"}
        if have and want:
            sc = len(have & want) / len(have | want)
            if sc > score:
                best, score = r, sc
    return best if score >= 0.6 else None


def save(name: str, goal: str, steps: list[str]) -> Optional[dict]:
    """Save (or replace) a routine. None when the name or the goal is empty, or the store is full."""
    n, s = clean_name(name), slug(name)
    if not n or not s or not str(goal or "").strip():
        return None
    path = _dir() / f"{s}.json"
    if not path.exists() and len(all_routines()) >= MAX_ROUTINES:
        return None
    old = skills._read(path, None) if path.exists() else None
    rec = {"id": s, "name": n, "goal": scrub(goal), "steps": [str(x)[:120] for x in steps][:20],
           "created": (old or {}).get("created") or time.time(), "updated": time.time(),
           "runs": (old or {}).get("runs", 0)}
    skills._write(path, rec)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return rec


def ran(name: str) -> None:
    r = get(name)
    if r is None:
        return
    r["runs"] = int(r.get("runs", 0)) + 1
    r["last_run"] = time.time()
    skills._write(_dir() / f"{r['id']}.json", r)


def delete(name: str) -> bool:
    try:
        (_dir() / f"{slug(name)}.json").unlink()
        return True
    except OSError:
        return False
