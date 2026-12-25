"""Recipes learned from runs that worked (architecture item 5, 18 Dec 2026).

When a task ends with done and nothing the engine checked failed (engine/verify.py), the steps it took are kept for
that app or site: which control it clicked, which field it typed into, which key it pressed, by name. The next task
of the same kind in the same place starts with that way in front of the planner ("A WAY THAT WORKED HERE BEFORE"),
as a guide it checks against the screen it sees: nothing is replayed, and every step still passes every check.

What is kept (local only, <data dir>/engine-learned/<place>.json, user-only, at most MAX_PER_PLACE per place): the
task's words (scrubbed as routines scrub them), the place (an app's name or a site's host), and the steps by control
name. Never a typed value (a type step keeps only the field's name), a screenshot or a position. A recipe that later
fails is marked down and, after two failures with no success, dropped.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from ... import paths
from ...same_name import file_name, words as name_words
from ..autopilot.types import CommandKind

MAX_PER_PLACE = 20
MAX_STEPS = 25
MIN_SCORE = 0.34
_STOP = frozenset("a an the to in on of for and or my me please can you it this that with from at by up oculiz".split())


def _dir() -> Path:
    d = paths.data_dir() / "engine-learned"
    d.mkdir(parents=True, exist_ok=True)
    return d


def place_of(where: str) -> str:
    """The app's name or the site's host: where a recipe applies."""
    w = (where or "").strip()
    if w.lower().startswith(("http://", "https://")):
        return (urlsplit(w).hostname or "").lower().removeprefix("www.")
    return " ".join(w.lower().split())


def _file(place: str) -> Path:
    s = re.sub(r"[^a-z0-9._-]+", "-", place)[:80]
    if not all(w.isascii() for w in name_words(place)):  # bug 94: "Почта" and "Музыка" were both "-"
        s = file_name(place, 80)
    return _dir() / ((s or "unknown") + ".json")


def words(goal: str) -> set[str]:
    return {w for w in name_words(goal) if w not in _STOP and len(w) > 1}


def step_of(cmd, ctl) -> str:
    """One step in words, with no typed value."""
    name = (getattr(ctl, "name", "") or "").strip()[:60]
    k = cmd.kind
    if k == CommandKind.CLICK and name:
        return f'click "{name}"'
    if k == CommandKind.TYPE:
        # where the cursor is, when no box was named: a way without it went from the chat straight to Enter
        return f'type into "{name}"' if name else "type where the cursor is"
    if k == CommandKind.SELECT and name:
        return f'choose in "{name}"'
    if k == CommandKind.KEY and cmd.key:
        return f'key "{cmd.key}"'
    if k == CommandKind.OPEN_URL and cmd.url:
        return f'open url "{cmd.url[:120]}"'
    if k == CommandKind.OPEN_APP and cmd.app:
        return f'open app "{cmd.app[:60]}"'
    if k == CommandKind.CLICK_AT and cmd.text:
        return f'click "{cmd.text[:60]}" (by its place on the picture)'
    return ""


def _load(place: str) -> list[dict]:
    try:
        data = json.loads(_file(place).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(place: str, items: list[dict]) -> None:
    p = _file(place)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[:MAX_PER_PLACE], ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def _score(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def find(where: str, goal: str) -> Optional[dict]:
    """The best recipe for this task here, or None."""
    place = place_of(where)
    if not place:
        return None
    want = words(goal)
    best, top = None, 0.0
    for r in _load(place):
        s = _score(want, set(r.get("words") or []))
        if s > top:
            best, top = r, s
    return best if top >= MIN_SCORE else None


def hint(recipe: Optional[dict]) -> str:
    if not recipe:
        return ""
    steps = "; ".join(f"{i}. {s}" for i, s in enumerate(recipe.get("steps") or [], 1))
    return (f'A WAY THAT WORKED HERE BEFORE (for "{recipe.get("goal", "")[:120]}"): {steps}. Use it as a guide: check '
            "each step against this screen (it may have changed) and use what the user asked for this time.")


_REDO_BOX = re.compile(r"\b(?:search|address|find|look\s+up|url)\b", re.I)


def wasteful(steps: list[str]) -> bool:
    """A run that redid something: the same step twice in a row (the chat clicked twice), the same app or page opened
    twice, or a search typed again. It got there, but it is not a way to follow. Live, 23 Dec: such a run was kept,
    shown as "A WAY THAT WORKED HERE BEFORE", and the next run repeated every wasted click and kept a longer one.
    Writing line after line in one editor (type, Enter, type) is not a redo."""
    prev, opened, searched = None, set(), set()
    for s in steps:
        if not s:
            continue
        if s == prev and not s.startswith(("key ", "wait ", "scroll")):
            return True
        if s.startswith(("open app ", "open url ")):
            if s in opened:
                return True
            opened.add(s)
        if s.startswith("type into ") and _REDO_BOX.search(s):
            if s in searched:
                return True
            searched.add(s)
        prev = s
    return False


def learn(where: str, goal: str, steps: list[str]) -> Optional[dict]:
    """Keep the steps of a run that worked. A recipe for the same words here is replaced (the newest way wins)."""
    from .routines import scrub

    place = place_of(where)
    steps = [s for s in steps if s][:MAX_STEPS]
    if not place or len(steps) < 2:
        return None
    goal = scrub(goal)[:300]
    want = words(goal)
    items = [r for r in _load(place) if _score(want, set(r.get("words") or [])) < 0.8]
    rec = {"goal": goal, "words": sorted(want), "steps": steps, "place": place, "at": time.time(), "ok": 1, "bad": 0}
    _save(place, [rec] + items)
    return rec


def outcome(where: str, recipe: Optional[dict], worked: bool) -> None:
    """A recipe that was shown: its score. Two failures and no success drop it."""
    if not recipe:
        return
    place = place_of(where)
    items = _load(place)
    for r in items:
        if r.get("goal") == recipe.get("goal") and r.get("steps") == recipe.get("steps"):
            r["ok" if worked else "bad"] = int(r.get("ok" if worked else "bad", 0)) + 1
    _save(place, [r for r in items if not (int(r.get("bad", 0)) >= 2 and int(r.get("ok", 0)) <= 1)])
