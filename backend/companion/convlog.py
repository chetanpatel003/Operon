"""The conversation log (follow-ups and task context, PR 1): one entry per turn, across every task, in memory only.

Each entry: the turn's id and time, its task, the user's words and how they came (typed, voice, click), the lane that
ran, what was **done** ({verb, target, result, source} for each action act() really ran, written by act() itself), what
was said, the lists shown, and the front app (its id and the window title's hash). The last 50 turns or 30 minutes.

A task is a view over the log: its turn ids, and a **working state** derived from its own turns (the page open and its
search, the app, the file, the last list, the step) plus Part B's screen note.

One writer: `write(turn, ...)` at the end of every turn, in session.handle's shared path (every lane, Autopilot too).
Nothing here reaches the disk, the task file, the trace (sizes only), the undo journal or did.py: URLs, page text,
window titles and the user's words stay in this process's memory. Every item keeps its source tag; text that came from
a page, a screen or a file is fenced as data wherever it is rendered.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

MAX_TURNS = 50
MAX_AGE_S = 30 * 60
WORDS_MAX, SAID_MAX, TARGET_MAX = 300, 200, 300
DONE_MAX = 12  # actions kept per turn (a big Files turn keeps its first ones and a count)


@dataclass
class Done:
    verb: str
    target: str = ""
    result: str = ""
    source: str = "model"  # who chose the target: user (their words, a card, a click), model, screen, web, file

    def line(self) -> str:
        t = f" {self.target}" if self.target else ""
        return f"{self.verb}{t} ({self.result})" if self.result and self.result != "ok" else f"{self.verb}{t}"


@dataclass
class Entry:
    turn_id: str
    at: float
    task_id: str = ""
    words: str = ""
    source: str = "typed"        # typed, voice, click
    lane: str = ""
    done: list = field(default_factory=list)   # [Done]
    said: str = ""
    lists: list = field(default_factory=list)  # [{"label", "total"}]: the lists shown this turn
    front: dict = field(default_factory=dict)  # {"app_id", "title_hash"}
    more_done: int = 0                         # actions past DONE_MAX


class Log:
    def __init__(self, clock=time.time) -> None:
        self.clock = clock
        self.entries: list[Entry] = []

    def _trim(self) -> None:
        now = self.clock()
        self.entries = [e for e in self.entries if now - e.at <= MAX_AGE_S][-MAX_TURNS:]

    def add(self, e: Entry) -> Entry:
        self.entries.append(e)
        self._trim()
        return e

    def of_task(self, task_id: str) -> list[Entry]:
        self._trim()
        return [e for e in self.entries if task_id and e.task_id == task_id]

    def others(self, task_id: str, n: int = 2) -> list[Entry]:
        """The last n turns of other tasks (newest last)."""
        self._trim()
        return [e for e in self.entries if e.task_id != task_id][-n:]

    def clear(self) -> None:
        self.entries = []


LOG = Log()


# -- done records: written by act() for each action it really ran ----------------------------------------------------
def target_of(kind: str, args: dict, label: str = "") -> str:
    """What an action acted on, in a few words: a URL, a path, an app, a control's name. Never a typed value, a copied
    text or a script."""
    a = args or {}
    if kind in ("set_value", "type"):
        return label or ""  # the field's name only, never the value
    if kind == "copy":
        return "clipboard"
    for k in ("url", "path", "app", "dst", "src", "name", "folder", "target"):
        v = a.get(k)
        if isinstance(v, str) and v:
            return v[:TARGET_MAX]
        if isinstance(v, (list, tuple)) and v and isinstance(v[0], str):
            return (f"{v[0]} (+{len(v) - 1})" if len(v) > 1 else v[0])[:TARGET_MAX]
    return label[:TARGET_MAX] if label else ""


def record(turn, kind: str, args: dict, result: str, *, label: str = "", source: str = "") -> None:
    """One action act() ran (or refused, or the user cancelled): kept on the turn until the turn ends."""
    done = getattr(turn, "done", None)
    if not isinstance(done, list):
        return  # not a companion turn (a test's stand-in, a job): nothing to record
    if kind.startswith("term_") and isinstance((args or {}).get("op"), str):
        # a Files step through act() (term_read / term_ask / term_make): its verb and its own arguments
        step = args.get("_step")
        kind, args = args["op"], dict(getattr(step, "args", None) or {})
    if len(done) >= DONE_MAX:
        turn.done_more = getattr(turn, "done_more", 0) + 1
        return
    done.append(Done(kind, target_of(kind, args, label), result, source or "model"))


# -- the one writer ----------------------------------------------------------------------------------------------------
def write(turn, *, words: str, source: str, lane: str, said: list[str], lists_before: int = 0, log: Log | None = None) -> Entry:
    """At the end of every turn (session.handle's finally): the turn's entry, and its id on its task."""
    from .platform import front as front_mod

    log = log or LOG
    task = getattr(turn, "task", None)
    f = getattr(turn, "front", None) or {}
    lists = list(getattr(task, "lists", []) or [])[lists_before:] if task is not None else []
    e = Entry(turn_id=turn.turn_id, at=log.clock(), task_id=getattr(task, "id", "") or "",
              words=(words or "")[:WORDS_MAX], source=source, lane=lane,
              done=list(getattr(turn, "done", None) or []), said=" ".join(said)[:SAID_MAX * 3],
              lists=[{"label": x.get("label", ""), "total": x.get("total", 0)} for x in lists],
              front={"app_id": f.get("app_id", ""), "title_hash": front_mod.title_hash(f.get("window_title", ""))}
              if f else {}, more_done=getattr(turn, "done_more", 0))
    log.add(e)
    if task is not None:
        ids = list(getattr(task, "turn_ids", []) or [])
        task.turn_ids = [*ids, e.turn_id][-MAX_TURNS:]
    return e


# -- working state: derived from the task's own turns ------------------------------------------------------------------
_SEARCH_KEYS = ("search_query", "q", "query", "search", "k", "keywords", "p")


def _search(url: str) -> str:
    try:
        qs = parse_qs(urlsplit(url).query)
    except ValueError:
        return ""
    for k in _SEARCH_KEYS:
        if qs.get(k):
            return qs[k][0][:120]
    m = re.search(r"/search/([^/?#]+)", url)
    return m.group(1)[:120] if m else ""


def working_state(task, log: Log | None = None) -> dict:
    """What the task has open and where it stands, from its own turns (newest wins). Keys present only when known."""
    log = log or LOG
    out: dict = {}
    if task is None:
        return out
    for e in reversed(log.of_task(task.id)):
        for d in reversed(e.done):
            if d.result != "ok":
                continue
            if d.verb == "open_url" and "page" not in out:
                out["page"] = d.target
                s = _search(d.target)
                if s:
                    out["page_search"] = s
                out["page_source"] = d.source
            elif d.verb in ("launch", "launch_app", "open_app", "launch_app_elsewhere") and "app" not in out:
                out["app"] = d.target
            elif d.verb in ("open", "open_with", "open_path", "reveal") and "file" not in out and d.target:
                out["file"] = d.target
    lists = list(getattr(task, "lists", []) or [])
    if lists:
        out["last_list"] = f"{lists[-1].get('label', '')} ({lists[-1].get('total', 0)})"
    steps = list(getattr(task, "steps", ()) or ())
    if steps:
        out["step"] = f"{getattr(task, 'current', 0)} of {len(steps)}"
    note = getattr(task, "screen_note", "") or ""
    if note:
        out["screen_note"] = note
    return out


def working_lines(state: dict) -> list[str]:
    names = {"page": "Page open", "page_search": "Its search", "app": "App open", "file": "File open",
             "last_list": "Last list shown", "step": "Step", "screen_note": "On screen"}
    return [f"{names[k]}: {state[k]}" for k in names if state.get(k)]


def done_lines(task, log: Log | None = None, per_turn: int = 3) -> list[str]:
    """The task's done records, newest turn first: "- <words>: did <a>; <b>" (at most per_turn actions a turn)."""
    log = log or LOG
    out = []
    for e in reversed(log.of_task(getattr(task, "id", ""))):
        if not e.done:
            continue
        did = "; ".join(d.line() for d in e.done[:per_turn])
        more = len(e.done) - per_turn + e.more_done
        out.append(f"- \"{e.words[:80]}\": did {did}" + (f" (+{more} more)" if more > 0 else ""))
    return out
