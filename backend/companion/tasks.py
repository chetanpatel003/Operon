"""The shared task context (docs/companion-architecture.md, section 5).

One record per task: the goal in the user's words, the lead profile, the
plan's steps, entries (short findings, never screenshots), files touched,
approvals, and the scope (empty until phase 4's trust gate fills it).

Every entry says where its content came from (`source`: user, model,
screen, web or file) and which profile wrote it (`by`). Phase 4's trust gate
reads both: an idea that came from a screen, page or file is less trusted
than one from the user's own words.

This module makes no OS calls (tests/test_platform_imports.py).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Mapping

TEXT_MAX = 300

KINDS = ("finding", "file", "step", "approval", "note")
# Where content came from, most trusted first. screen, web and file are
# equally untrusted (read from outside); model (a profile's own reasoning)
# sits between them and the user's own words.
SOURCES = ("user", "model", "screen", "web", "file")
_TRUST_RANK = {"user": 0, "model": 1, "screen": 2, "web": 2, "file": 2}
STEP_STATUSES = ("pending", "active", "done", "skipped")
STATES = ("active", "paused", "done", "cancelled", "expired")  # paused: set aside by a new task, resumable (F105)


def least_trusted(*sources: str) -> str:
    """The least-trusted of these sources (an entry made from other entries
    takes it): screen/web/file beat model, model beats user. Among equally
    untrusted sources the first given wins."""
    if not sources:
        raise ValueError("least_trusted needs at least one source")
    for s in sources:
        _check_source(s)
    return max(sources, key=lambda s: _TRUST_RANK[s])


def _check_source(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, not {source!r}")


def _freeze(obj):
    if isinstance(obj, Mapping):
        return MappingProxyType({str(k): _freeze(v) for k, v in obj.items()})
    if isinstance(obj, (list, tuple)):
        return tuple(_freeze(v) for v in obj)
    return obj


def _thaw(obj):
    if isinstance(obj, Mapping):
        return {k: _thaw(v) for k, v in obj.items()}
    if isinstance(obj, tuple):
        return [_thaw(v) for v in obj]
    return obj


@dataclass(frozen=True)
class Entry:
    """One finding, file, step, approval or note. Never edited once added."""
    kind: str
    text: str
    source: str   # where the content came from: user, model, screen, web, file
    by: str       # the profile that wrote it: guide, look, query, shortcut, ...
    at: float = field(default_factory=time.time)
    ref: Mapping = field(default_factory=lambda: MappingProxyType({}))  # small structured detail (a step's control)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}, not {self.kind!r}")
        _check_source(self.source)
        if not self.by or not isinstance(self.by, str):
            raise ValueError("by (the profile that wrote the entry) is required")
        text = " ".join(str(self.text or "").split())
        object.__setattr__(self, "text", text[:TEXT_MAX])
        object.__setattr__(self, "ref", _freeze(dict(self.ref or {})))

    @classmethod
    def combined(cls, kind: str, text: str, by: str, parts: list["Entry"], ref: dict | None = None) -> "Entry":
        """An entry made from other entries: it takes their least-trusted source."""
        return cls(kind, text, least_trusted(*(p.source for p in parts)), by, ref=ref or {})

    def to_dict(self) -> dict:
        return {"kind": self.kind, "text": self.text, "source": self.source, "by": self.by, "at": self.at,
                "ref": _thaw(self.ref)}

    @classmethod
    def from_dict(cls, d: dict) -> "Entry":
        return cls(d["kind"], d.get("text", ""), d["source"], d["by"], float(d.get("at") or 0), d.get("ref") or {})


@dataclass
class Step:
    text: str
    status: str = "pending"

    def __post_init__(self) -> None:
        if self.status not in STEP_STATUSES:
            raise ValueError(f"status must be one of {STEP_STATUSES}, not {self.status!r}")


@dataclass(frozen=True)
class ScopeRule:
    """One kind of action and what it may act on (phase 4): e.g. ("click",
    "System Settings"), ("send", "mail to alex@example.com")."""
    action: str
    on: str = ""
    source: str = "user"  # always the user: their words at task start, or their yes to the gate
    allows: bool = True   # False: it only limits (the kind of file, that the task sends); it lets nothing through
    # Bug 139: the user's own words settled this kind (or this one item): it lifts a limit from other words. `at`:
    # when it was said, in the task's order (TaskRecord._said_now).
    lifts: bool = False
    at: int = field(default=0, compare=False)
    held: tuple[str, ...] = ()  # bug 145, scope.OPEN only: the files these words name, which older limits still hold

    def __post_init__(self) -> None:
        if self.source != "user":
            raise ValueError("a scope rule comes from the user, never from a screen, page, file or model")


@dataclass(frozen=True)
class Scope:
    """What the user's own words allow for this task (phase 4, scope.py):
    set once at task start; widened only by the user's yes to the gate."""
    rules: tuple[ScopeRule, ...] = ()
    set_at: float = 0.0

    def to_dict(self) -> dict:
        return {"rules": [{"action": r.action, "on": r.on, "source": r.source,
                           **({} if r.allows else {"allows": False}),
                           **({"lifts": True} if r.lifts else {}), **({"at": r.at} if r.at else {})}
                          for r in self.rules],
                "set_at": self.set_at}

    @classmethod
    def from_dict(cls, d: dict | None) -> "Scope":
        d = d or {}
        return cls(tuple(ScopeRule(r["action"], r.get("on", ""), allows=r.get("allows") is not False,
                                   lifts=r.get("lifts") is True, at=int(r.get("at") or 0))
                         for r in d.get("rules") or []), float(d.get("set_at") or 0))


@dataclass(frozen=True)
class Approval:
    """The user said yes to one action: what (kind and target), the source of
    the request it answered, and when."""
    action: str   # the action kind: click, set_value, copy, open_url, send, ...
    target: str   # what it acted on (a control's label, a URL's host, a recipient)
    source: str   # where the request it answered came from (user, model, screen, web, file)
    at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        _check_source(self.source)
        object.__setattr__(self, "target", str(self.target or "")[:TEXT_MAX])

    def to_dict(self) -> dict:
        return {"action": self.action, "target": self.target, "source": self.source, "at": self.at}

    @classmethod
    def from_dict(cls, d: dict) -> "Approval":
        return cls(d["action"], d.get("target", ""), d["source"], float(d.get("at") or 0))


class TaskRecord:
    """One task. Entries, files and approvals are only ever added; only the
    lead profile edits the steps."""

    def __init__(self, goal: str, lead: str, *, id: str | None = None, app: str = "",
                 now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.id = id or uuid.uuid4().hex[:12]
        self.goal = goal                      # the user's words, unchanged (or not their own: goal_pill)
        # Bug 39: a suggestion pill's text is the model's, clicked. What it names is allowed for that request only:
        # its rules are kept apart from the user's, and in any other turn they only limit (ScopeRule.allows).
        # Words that aren't the user's own, a tapped suggestion's (a "pill") or a line not heard clearly
        # (session._not_own): those that started this task, and those the turn under way asks with. "": the user's own.
        self.goal_pill = ""
        self.asking_pill = ""
        self._pill_rules: dict[str, tuple] = {}
        self.open_now: tuple[ScopeRule, ...] = ()  # bug 145: this turn's request only (session._settled); never saved
        self.lead = lead                      # guide, look, query, shortcut
        self.app = app                        # the app the task is in (for its summary)
        self._steps: list[Step] = []
        self._current = 0                     # the step under way, 1-based (may run past the plan)
        self._entries: list[Entry] = []
        self._files: list[str] = []
        self.made: set = set()                # files this task made (oculiz make): its own to change without asking
        self.work_window: dict | None = None  # the window this task last acted in (engine/entry.py: back to it)
        self.opened_windows: set = set()  # (pid, hwnd) its app opened while it worked: a panel, a dialog (entry.py)
        self.late_windows = None  # the short look for one its last press still brings up (engine/late_windows.py)
        self._approvals: list[Approval] = []
        self._scope = Scope()
        self.scope_info: dict = {}            # how the scope was built (scope.build), for the trace
        self.created_at = now
        self.active_at = now
        self.state = "active"
        self.end_reason = ""
        # F105: what the task has been through, whatever profile led each turn. Memory only: never in the task
        # file or the trace (the trace keeps counts).
        self.title = title_of(goal)           # code-made from the goal: the overlay's chip, other tasks' titles
        self.turns: list[dict] = []           # {"user", "assistant", "profile"}: this task's turns
        self.lists: list[dict] = []           # {"label", "paths", "total"}: lists this task put in front of the user
        self.files_offered: list[str] = []    # the picker's other rows ("the other one")
        # F116: text this task read from files (name -> text), so a change based on it in any later turn asks on
        # F85's card naming the file. Memory only: never in to_dict, the task file or the trace.
        self.file_texts: dict[str, str] = {}
        self.user_words: list[str] = []       # F117: the user's own words in this task (memory only)
        self.automation = ""                  # F97: the automation it is about ("*": several)
        self.profiles: list[str] = [lead] if lead else []
        self.ended_on = ""                    # how its last turn ended: card, picker, listing, answer, changes
        self.outcomes: list[str] = []         # the closing lines code said (F78), newest last
        # Part B (intent-first routing): what was on screen, from the intent call's screenshot. One entry with
        # source "screen", replaced, never appended; screen_seen is the front app then (title hashed, never kept).
        # Memory only: never in to_dict, the task file, the undo journal, did.py or the trace.
        self.turn_ids: list[str] = []         # follow-ups PR 1: this task's turns in the conversation log (memory only)
        self.goal_now = ""                    # PR 2: the goal as it stands, the intent call's reading (memory only)
        self.asked_lanes: set[str] = set()    # the acting lanes the user's own words asked for in this task (guard (b);
                                              # memory only; never from a pill, a screen, a page, a file or goal_now)
        self.handover: list[str] = []         # PR 2: a new task's line about the one it set aside (memory only)
        self._screen: Entry | None = None
        self._screen_text = ""                # the note itself (up to 400 characters; an Entry keeps 300)
        self.screen_seen: dict = {}

    # -- read-only views ---------------------------------------------------
    @property
    def entries(self) -> tuple[Entry, ...]:
        return tuple(self._entries)

    @property
    def steps(self) -> tuple[Step, ...]:
        return tuple(Step(s.text, s.status) for s in self._steps)

    @property
    def files(self) -> tuple[str, ...]:
        return tuple(self._files)

    @property
    def approvals(self) -> tuple[Approval, ...]:
        return tuple(self._approvals)

    @property
    def scope(self) -> Scope:
        """The user's rules, and those of the pills clicked in this task: these allow only while a turn asks with that
        same pill, and otherwise still limit (without "PDFs" a later turn could trash any file)."""
        if self.open_now:
            return Scope((*self._with_pills().rules, *self.open_now), self._scope.set_at)
        return self._with_pills()

    def _with_pills(self) -> Scope:
        if not self._pill_rules:
            return self._scope
        extra = tuple(r if pill == self.asking_pill else replace(r, allows=False)
                      for pill, rules in self._pill_rules.items() for r in rules if r not in self._scope.rules)
        return Scope((*self._scope.rules, *extra), self._scope.set_at)

    def set_scope(self, scope: Scope) -> bool:
        """Set the scope, once per task (at its start). False if already set."""
        if self._scope.set_at:
            return False
        rules = self._said_now(scope.rules)
        if self.goal_pill:
            self._keep_for_pill(self.goal_pill, rules)
            rules = ()
        self._scope = Scope(rules, scope.set_at or time.time())
        return True

    def open_for_now(self, rules) -> None:
        """Bug 145: older limits don't hold the request under way, but for the files it names (scope.opened)."""
        self.open_now = ()
        self.open_now = self._said_now(rules)

    def _said_now(self, rules) -> tuple:
        """The rules, those about a kind of file or one item marked with when they were said: after all others."""
        kept = (*self._scope.rules, *(r for rs in self._pill_rules.values() for r in rs))
        n = 1 + max((r.at for r in kept), default=0)
        return tuple(replace(r, at=n) if "|" in r.on else r for r in rules)

    def _keep_for_pill(self, pill: str, rules) -> int:
        rules = self._said_now(replace(r, lifts=False) for r in rules)
        have = tuple(r for r in self._pill_rules.get(pill, ()) if not (r.at and r in rules))  # said again: now
        new = tuple(r for r in rules if r not in have)
        self._pill_rules[pill] = (*have, *new)
        return len(new)

    def add_word_rules(self, rules) -> int:
        """add_user_rules for rules read from the request's words: a pill's hold for the pill's own request only."""
        if self.asking_pill:
            return self._keep_for_pill(self.asking_pill, rules)
        return self.add_user_rules(rules)

    def limit_by(self, words: str, rules) -> int:
        """Bug 115: rules read, in the middle of the task, from words that aren't the user's own: they limit (the kind
        of file) and never allow, their own request included."""
        return self._keep_for_pill(words, tuple(replace(r, allows=False) for r in rules))

    def widen_scope(self, rule: ScopeRule, approval: "Approval") -> None:
        """Add one rule, only with the user's yes to it (the gate's confirmation)."""
        if not isinstance(approval, Approval):
            raise TypeError("the scope widens only with the user's approval")
        self.approve(approval)
        self._scope = Scope((*self._scope.rules, rule), self._scope.set_at or time.time())

    def add_user_rules(self, rules) -> int:
        """F105: a later turn of the task widens its scope with what the user's own words in it allow (as a job's
        typed follow-up does, F44). Only session.py calls this, with the user's words, and (F237, UIX-Z) the UI
        executor's loop, with click/type/open rules for the sites the user's words name and the page their task
        starts on (autopilot/scope.py, the same sites its Check treats as the user's): nothing read from a screen,
        page or file ever gets here. Returns how many rules were new."""
        rules, have = self._said_now(rules), self._scope.rules
        new = tuple(r for r in rules if r not in have)
        again = tuple(r for r in rules if r.at and r in have)  # a kind or an item said again: said now
        if new or again:
            self._scope = Scope((*(r for r in have if r not in again), *new, *again),
                                self._scope.set_at or time.time())
        return len(new)

    @property
    def current(self) -> int:
        """The step under way, 1-based (0: none yet)."""
        return self._current

    # -- changes -----------------------------------------------------------
    def touch(self, now: float | None = None) -> None:
        self.active_at = time.time() if now is None else now

    def add(self, entry: Entry) -> Entry:
        self._entries.append(entry)
        return entry

    SCREEN_NOTE_MAX = 400

    @property
    def screen_note(self) -> str:
        return self._screen_text

    @property
    def screen_entry(self) -> Entry | None:
        return self._screen

    def set_screen_note(self, note: str, front: dict | None, now: float | None = None) -> None:
        """Replace the screen note (at most 400 characters) and the front app it was written for."""
        from .platform import front as front_mod

        text = " ".join(str(note or "").split())[: self.SCREEN_NOTE_MAX]
        if not text:
            self._screen, self._screen_text, self.screen_seen = None, "", {}
            return
        self._screen_text = text
        self._screen = Entry("finding", text, "screen", "intent", time.time() if now is None else now)
        self.screen_seen = front_mod.seen(front, now)

    def add_file(self, path: str) -> None:
        if path and path not in self._files:
            self._files.append(path)

    def approve(self, approval: Approval) -> None:
        self._approvals.append(approval)

    def _lead_only(self, by: str) -> None:
        if by != self.lead:
            raise PermissionError(f"only the lead ({self.lead}) edits the steps, not {by}")

    def set_steps(self, texts: list[str], by: str) -> None:
        """The plan, as the lead planned it (all pending; the active one is kept by number)."""
        self._lead_only(by)
        cur = self.current
        self._steps = [Step(str(t)) for t in texts]
        if cur:
            self.set_current(cur, by)

    def set_current(self, n: int, by: str) -> None:
        """Step n (1-based) is under way: those before it are done, unless skipped."""
        self._lead_only(by)
        self._current = int(n)
        for i, s in enumerate(self._steps, 1):
            if i < n:
                s.status = "done" if s.status != "skipped" else "skipped"
            elif i == n:
                s.status = "active"
            elif s.status == "active":
                s.status = "pending"

    def set_status(self, n: int, status: str, by: str) -> None:
        self._lead_only(by)
        self._steps[n - 1] = Step(self._steps[n - 1].text, status)

    # -- F105: memory that belongs to the task --------------------------------
    TURNS_MAX = 20
    LISTS_MAX = 5
    LIST_ROWS = 50

    def add_turn(self, user: str, assistant: str, profile: str) -> None:
        t = {"user": user, "assistant": assistant, "profile": profile}
        if self.asking_pill:
            t["pill"] = self.asking_pill  # a later turn may bring these words back ("on the browser")
        self.turns = [*self.turns, t][-self.TURNS_MAX:]
        if profile and profile not in self.profiles:
            self.profiles.append(profile)

    def add_list(self, label: str, paths: list[str], total: int | None = None) -> None:
        """A list really put in front of the user (only the rows shown)."""
        rows = [p for p in dict.fromkeys(paths) if p][:self.LIST_ROWS]
        if rows:
            self.lists = [*self.lists, {"label": label, "paths": rows, "total": total or len(rows)}][-self.LISTS_MAX:]

    FILE_TEXTS_MAX = 8
    USER_WORDS_MAX = 20

    def add_user_words(self, text: str) -> None:
        """F117: the user's own words in this task (typed, or heard clearly; never a pill or an unclear voice line),
        so a link's data counts as the user's only when it is in them. Memory only."""
        t = str(text or "").strip()[:2000]
        if t:
            self.user_words = [*self.user_words, t][-self.USER_WORDS_MAX:]

    def add_file_text(self, name: str, text: str) -> None:
        """F116: a file this task read (memory only); the newest FILE_TEXTS_MAX are kept."""
        if not name:
            return
        texts = {k: v for k, v in self.file_texts.items() if k != name}
        texts[name] = str(text or "")
        self.file_texts = dict(list(texts.items())[-self.FILE_TEXTS_MAX:])

    def shown(self) -> list[str]:
        """F101: everything this task showed or touched: its lists, the picker's rows, the files it opened or changed."""
        return list(dict.fromkeys([*(p for lst in self.lists for p in lst["paths"]), *self.files_offered,
                                   *self._files]))

    @property
    def files_memory(self) -> bool:
        """The task has Files memory ("it" can be a file or an automation)."""
        return bool(self._files or self.lists or self.files_offered or self.automation or self.lead == "files"
                    or "files" in self.profiles)

    def end(self, state: str, reason: str = "", now: float | None = None) -> None:
        if state not in STATES or state == "active":
            raise ValueError(f"a task ends as done, cancelled or expired, not {state!r}")
        if self.state not in ("active", "paused"):
            return
        if state == "done":
            for s in self._steps:
                if s.status == "active":
                    s.status = "done"
        self.state, self.end_reason = state, reason or state
        self.touch(now)

    # -- storage -----------------------------------------------------------
    def to_dict(self) -> dict:
        return {"id": self.id, "goal": self.goal, "lead": self.lead, "app": self.app,
                "steps": [{"text": s.text, "status": s.status} for s in self._steps], "current": self._current,
                "entries": [e.to_dict() for e in self._entries], "files": list(self._files),
                "approvals": [a.to_dict() for a in self._approvals], "scope": self._scope.to_dict(),
                "created_at": self.created_at, "active_at": self.active_at, "state": self.state,
                "end_reason": self.end_reason, "title": self.title, "goal_pill": self.goal_pill,
                "pills": [{"pill": p, **Scope(rules).to_dict()} for p, rules in self._pill_rules.items()]}

    @classmethod
    def from_dict(cls, d: dict) -> "TaskRecord":
        t = cls(d.get("goal", ""), d.get("lead", ""), id=d.get("id"), app=d.get("app", ""),
                now=float(d.get("created_at") or 0))
        t._steps = [Step(s.get("text", ""), s.get("status", "pending")) for s in d.get("steps") or []]
        t._current = int(d.get("current") or 0)
        t._entries = [Entry.from_dict(e) for e in d.get("entries") or []]
        t._files = list(d.get("files") or [])
        t._approvals = [Approval.from_dict(a) for a in d.get("approvals") or []]
        t._scope = Scope.from_dict(d.get("scope"))
        t.goal_pill = t.asking_pill = str(d.get("goal_pill") or "")
        t._pill_rules = {str(p.get("pill") or ""): Scope.from_dict(p).rules for p in d.get("pills") or []}
        t.active_at = float(d.get("active_at") or t.created_at)
        t.state = d.get("state", "active") if d.get("state") in STATES else "active"
        t.title = str(d.get("title") or t.title)
        t.end_reason = d.get("end_reason", "")
        return t


TITLE_MAX = 48


def title_of(goal: str) -> str:
    """A short title from the user's words, by code: the chip's text and how other tasks are shown."""
    g = " ".join((goal or "").split())
    if len(g) <= TITLE_MAX:
        return g
    cut = g[:TITLE_MAX].rsplit(" ", 1)[0] or g[:TITLE_MAX]
    return cut.rstrip(" ,.;:") + "…"


def step_entry(action: dict, by: str = "guide") -> Entry:
    """A walkthrough step the user did (a control Oculiz pointed at): the
    control came from the screen. ref keeps what "Keep as skill" needs."""
    action = {k: v for k, v in action.items() if k != "value"}  # what was typed is never kept
    tgt = {k: v for k, v in (action.get("target") or {}).items() if k != "value"}
    action["target"] = tgt
    win = action.get("window") or {}
    text = f'{action.get("action", "click")} “{tgt.get("name", "")}” ({tgt.get("kind", "")})'
    if win.get("title"):
        text += f' in “{win["title"]}”'
    return Entry("step", text, "screen", by, ref=action)


def trail_of(t: TaskRecord) -> list[dict]:
    """The steps a walkthrough pointed at, from its step entries."""
    return [_thaw(e.ref) for e in t._entries if e.kind == "step" and e.ref.get("action")]


# =============================================================== lifetime
IDLE_EXPIRE_S = 15 * 60   # a task nobody touched for this long expires
RECENT_MAX = 3            # one-line summaries of the last finished tasks
GOAL_IN_SUMMARY = 80
_LEADS = {"guide": "Guide", "look": "Look", "query": "Query", "shortcut": "Shortcut", "autopilot": "Autopilot"}


def summary(t: TaskRecord) -> str:
    """One line from the record, without a model call:
    Guide: "switch to dark mode" in System Settings, 4/4 steps (done)"""
    goal = " ".join(t.goal.split())
    if len(goal) > GOAL_IN_SUMMARY:
        goal = goal[:GOAL_IN_SUMMARY - 1].rstrip() + "…"
    out = f'{_LEADS.get(t.lead, t.lead.title() or "Task")}: "{goal}"'
    if t.app:
        out += f" in {t.app}"
    real = t._steps
    if real:
        out += f", {sum(1 for s in real if s.status == 'done')}/{len(real)} steps"
    state = t.state if t.end_reason in ("", t.state) else f"{t.state}: {t.end_reason.replace('_', ' ')}"
    return f"{out} ({state})"


@dataclass(frozen=True)
class Pending:
    """A question Oculiz asked that the next turn may answer ("Do you mean
    your screen?", "Stop that and … instead?", "Want me to walk you through
    it?"): the words it was about, when, and the task it belongs to."""
    text: str
    at: float
    task_id: str | None = None
    pill: str = ""  # the words came from this suggestion pill: a "yes" to them brings the pill's request back


UNDO_FRESH_S = 600  # a bare "undo" reaches this far back into what Oculiz did


@dataclass(frozen=True)
class Undo:
    """How to take back one reversible action (phase 4): the action that
    restores what was there (an old field value, the old clipboard). Held
    in memory only: never saved, traced or logged (it can hold a password
    someone had copied)."""
    kind: str                 # the restoring action: set_value or copy
    args: dict                # its arguments (the old value lives here)
    what: str                 # what it undoes, for the user: "the copy", "typing in “Email”"
    task_id: str = ""
    label: str = ""
    control: dict | None = None
    at: float = field(default_factory=time.time)
    turn: str = ""  # the request it belongs to: one "undo that" takes back all the settings one request changed

    def __repr__(self) -> str:  # never print the old value
        return f"Undo(kind={self.kind!r}, what={self.what!r}, task_id={self.task_id!r})"


UNDO_MAX = 10


class Store:
    """The one active task, the pending questions and the last 3 summaries.
    `clock` is time.time (tests pass a fake one). `events` collects
    started / step / ended for the next turn's trace (no user text)."""

    def __init__(self, clock=None) -> None:
        self.clock = clock or (lambda: time.time())
        self.active: TaskRecord | None = None
        self.recent: list[str] = []
        self.pending: dict[str, Pending] = {}
        self.asking_pill = ""  # the suggestion pill the turn under way asks with (session._request)
        self.events: list[dict] = []
        self.on_change = None  # called after every change (task_file.Saver: the debounced save)
        self._saver = None
        self._undos: list[Undo] = []  # the latest last; in memory only (never in the task file)
        # F105: tasks a new one set aside, the most recent last. Each can be gone back to while it is under
        # 15 minutes idle; other tasks reach a prompt as titles only (F106). Memory only.
        self.others: list[TaskRecord] = []
        self.ended_recently: list[tuple] = []  # F269: (task, how, at): failed, cancelled or handed over (memory only)
        self._titles: dict[str, str] = {}  # task id -> title, for "undo that" naming an older task (memory only)

    @property
    def automation_now(self) -> str:
        """F97, for routing: the automation the active task is about (task membership, not a time window)."""
        return getattr(self.active, "automation", "") if self.active is not None else ""

    @property
    def files_recent(self) -> bool:
        """The active task has Files memory (F101: task membership, not a 10-minute window)."""
        return self.active is not None and self.active.files_memory

    def find(self, task_id: str) -> TaskRecord | None:
        if self.active is not None and self.active.id == task_id:
            return self.active
        return next((t for t in self.others if t.id == task_id), None)

    def titles(self, limit: int = 3) -> list[str]:
        """Other tasks, as titles only, the most recent first (F106)."""
        return [t.title for t in reversed(self.others) if t.title][:limit]

    # -- undo (phase 4) ------------------------------------------------------
    def push_undo(self, u: Undo) -> None:
        self._undos = [*self._undos, u][-UNDO_MAX:]

    def pop_undo(self) -> Undo | None:
        if self._undos:
            return self._undos.pop()
        return self._disk_undo()

    def undo_for(self, task_id: str) -> Undo | None:
        """F106: the newest undo of one task (not taken)."""
        return next((u for u in reversed(self._undos) if task_id and u.task_id == task_id), None)

    def take_undo(self, u: Undo) -> Undo:
        self._undos = [x for x in self._undos if x is not u]
        return u

    def same_request(self, u: Undo) -> list[Undo]:
        """The other settings changed by the request `u` belongs to, the newest first (not taken)."""
        return [x for x in reversed(self._undos) if x is not u and u.turn and x.turn == u.turn and x.kind == u.kind == "setting"]

    def title_for(self, task_id: str) -> str:
        """A task's title, also after it ended (memory only)."""
        t = self.find(task_id)
        return t.title if t is not None else self._titles.get(task_id, "")

    @property
    def can_undo(self) -> bool:
        return bool(self._undos) or self._disk_undo() is not None

    def fresh_undo(self) -> bool:
        """Oculiz changed something itself a moment ago, so a bare "undo" means that. Live, 19 Dec: "undo", said while
        writing in Notepad, asked whether to take back a file change from days before; with nothing of its own this
        recent, "undo" is the front app's. An older change is still taken back by name ("undo the file move")."""
        if any(time.time() - u.at < UNDO_FRESH_S for u in self._undos):
            return True
        from .. import testclock
        from .terminal import journal

        rec = journal.latest()  # Oculiz restarted since: what it did just before is on disk
        return bool(rec) and testclock.now() - float(rec.get("at") or 0) < UNDO_FRESH_S

    @staticmethod
    def _disk_undo() -> Undo | None:
        """F80: after a restart, the newest Files journal still on disk (terminal/journal.py)."""
        from .terminal import journal

        rec = journal.latest()
        if not rec:
            return None
        return Undo("files_undo", {"journal": rec["entries"], "task_id": rec.get("task_id", "")},
                    str(rec.get("what") or "the file changes"), task_id=rec.get("task_id", ""))

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:
                pass

    def _event(self, event: str, t: TaskRecord, **kw) -> None:
        self.events.append({"event": event, "task_id": t.id, "lead": t.lead, **kw})

    # -- lifetime ----------------------------------------------------------
    def start(self, goal: str, lead: str, app: str = "", pill: str = "") -> TaskRecord:
        """A new task; whatever was active is set aside (paused), and can be gone back to (F105). `pill`: the
        suggestion pill it was asked with, if any."""
        t = TaskRecord(goal, lead, app=app, now=self.clock())
        t.goal_pill = t.asking_pill = pill
        self.adopt(t)
        return t

    def oneshot(self, goal: str, lead: str, app: str = "") -> TaskRecord:
        """A task that is over as soon as it starts (open_site): it never
        replaces the active task, and leaves its summary."""
        t = TaskRecord(goal, lead, app=app, now=self.clock())
        self._event("started", t)
        self.end(t, "done")
        return t

    def adopt(self, t: TaskRecord) -> TaskRecord:
        """Make `t` the active task (a walkthrough built with its own record)."""
        if self.active is t:
            return t
        if self.active is not None:
            self.park(self.active)
        self.others = [x for x in self.others if x is not t]
        self.active = t
        self._titles = {**dict(list(self._titles.items())[-50:]), t.id: t.title}
        t.touch(self.clock())
        self._event("started", t)
        self._changed()
        return t

    OTHERS_MAX = 3

    def park(self, t: TaskRecord) -> None:
        """Set the active task aside (a new one starts): paused, resumable while under 15 minutes idle."""
        if t.state != "active":
            if self.active is t:
                self.active = None
            return
        t.state = "paused"
        if self.active is t:
            self.active = None
        self.others = [*[x for x in self.others if x is not t], t]
        self._event("paused", t)
        while len(self.others) > self.OTHERS_MAX:
            self.end(self.others[0], "expired", "set_aside")
        self._changed()

    def resume(self, t: TaskRecord) -> TaskRecord:
        """Go back to a task set aside (the resolver's "back")."""
        if self.active is t:
            return t
        if self.active is not None:
            self.park(self.active)
        self.others = [x for x in self.others if x is not t]
        t.state = "active"
        t.touch(self.clock())
        self.active = t
        self._event("resumed", t)
        self._changed()
        return t

    def end(self, t: TaskRecord, state: str, reason: str = "") -> str | None:
        """End `t` (done, cancelled, expired) and keep its summary. A
        cancelled or expired task's pending questions go with it."""
        if t.state not in ("active", "paused"):
            return None
        t.end(state, reason, now=self.clock())
        line = summary(t)
        self.recent = [*self.recent, line][-RECENT_MAX:]
        self.others = [x for x in self.others if x is not t]
        if self.active is t:
            self.active = None
        if state == "cancelled":  # F269: failed, cancelled or handed over: "just ended" for JUST_ENDED_S
            now = self.clock()
            self.ended_recently = [x for x in self.ended_recently if now - x[2] <= self.JUST_ENDED_S and x[0] is not t]
            self.ended_recently.append((t, t.end_reason or "cancelled", now))
        if state != "done":
            self.pending = {k: p for k, p in self.pending.items() if p.task_id != t.id}
        self._event("ended", t, state=t.state, reason=t.end_reason)
        self._changed()
        return line

    JUST_ENDED_S = 5 * 60

    def just_ended(self):
        """F269: the most recent task that ended failed, cancelled or handed over in the last 5 minutes:
        (task, how, at), or None."""
        now = self.clock()
        live = [x for x in self.ended_recently if now - x[2] <= self.JUST_ENDED_S and x[0].state == "cancelled"]
        self.ended_recently = live
        return live[-1] if live else None

    def revive(self, t: TaskRecord) -> TaskRecord | None:
        """F269: a just-ended task comes back (paused, then resumed by the caller), with its own scope and turns."""
        hit = next((x for x in self.ended_recently if x[0] is t), None)
        if hit is None or self.clock() - hit[2] > self.JUST_ENDED_S:
            return None
        self.ended_recently = [x for x in self.ended_recently if x[0] is not t]
        t.state, t.end_reason = "paused", ""
        self.others = [*[x for x in self.others if x is not t], t]
        self._event("revived", t)
        self._changed()
        return t

    def touch(self, t: TaskRecord | None = None) -> None:
        t = t or self.active
        if t is not None:
            t.touch(self.clock())
            self._changed()

    def step_changed(self, t: TaskRecord) -> None:
        self._event("step", t, n=t.current, total=len(t._steps))
        self._changed()

    def tick(self) -> bool:
        """At the start of a turn: the active task expires after 15 minutes
        idle. True when it did."""
        for o in list(self.others):
            if self.clock() - o.active_at > IDLE_EXPIRE_S:
                self.end(o, "expired", "idle")
        t = self.active
        if t is not None and self.clock() - t.active_at > IDLE_EXPIRE_S:
            self.end(t, "expired", "idle")
            return True
        return False

    # -- pending questions -------------------------------------------------
    def ask(self, kind: str, text: str) -> None:
        self.pending[kind] = Pending(text, self.clock(), self.active.id if self.active else None,
                                     pill=self.asking_pill)
        self._changed()

    def take(self, kind: str, max_age_s: float | None = None) -> str:
        """The pending question's words, used up (one turn only); "" when
        there is none, or it is older than max_age_s."""
        p = self.pending.pop(kind, None)
        if p is None:
            return ""
        self._changed()
        if max_age_s is not None and self.clock() - p.at >= max_age_s:
            return ""
        return p.text

    def peek(self, kind: str) -> Pending | None:
        return self.pending.get(kind)

    def drain_events(self) -> list[dict]:
        out, self.events = self.events, []
        return out



# =============================================================== slices
@dataclass(frozen=True)
class Needs:
    """Which entries a profile is given (by kind and by source). Step
    entries are left out by default: the walkthrough's plan already says
    where it stands."""
    kinds: frozenset = frozenset({"finding", "file", "note", "approval"})
    sources: frozenset = frozenset(SOURCES)


@dataclass(frozen=True)
class Slice:
    """What a profile (or a helper) is given of a task: never the whole record."""
    goal: str
    step: str                 # "Step 2 of 4: Click Appearance", or ""
    entries: tuple[Entry, ...]


def slice(t: TaskRecord, needs: Needs) -> Slice:  # noqa: A001 (the design's name for it)
    """The goal, the current step and only the entries `needs` asks for."""
    step = ""
    if t._current and t._current <= len(t._steps):
        step = f"Step {t._current} of {len(t._steps)}: {t._steps[t._current - 1].text}"
    return Slice(t.goal, step, tuple(e for e in t._entries if e.kind in needs.kinds and e.source in needs.sources))
