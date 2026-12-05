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
from dataclasses import dataclass, field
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
STATES = ("active", "done", "cancelled", "expired")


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


@dataclass(frozen=True)
class Scope:
    """What the user's own words allow for this task. Empty in phase 3;
    phase 4's trust gate fills it at task start."""
    rules: tuple[ScopeRule, ...] = ()
    set_at: float = 0.0

    def to_dict(self) -> dict:
        return {"rules": [{"action": r.action, "on": r.on} for r in self.rules], "set_at": self.set_at}

    @classmethod
    def from_dict(cls, d: dict | None) -> "Scope":
        d = d or {}
        return cls(tuple(ScopeRule(r["action"], r.get("on", "")) for r in d.get("rules") or []),
                   float(d.get("set_at") or 0))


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
        self.goal = goal                      # the user's words, unchanged
        self.lead = lead                      # guide, look, query, shortcut
        self.app = app                        # the app the task is in (for its summary)
        self._steps: list[Step] = []
        self._entries: list[Entry] = []
        self._files: list[str] = []
        self._approvals: list[Approval] = []
        self.scope = Scope()
        self.created_at = now
        self.active_at = now
        self.state = "active"
        self.end_reason = ""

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
    def current(self) -> int:
        """The active step, 1-based (0: none)."""
        for i, s in enumerate(self._steps, 1):
            if s.status == "active":
                return i
        return 0

    # -- changes -----------------------------------------------------------
    def touch(self, now: float | None = None) -> None:
        self.active_at = time.time() if now is None else now

    def add(self, entry: Entry) -> Entry:
        self._entries.append(entry)
        return entry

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
        """Step n (1-based) is active: those before it are done, unless skipped."""
        self._lead_only(by)
        while len(self._steps) < n:
            self._steps.append(Step(""))  # a step number past the plan: placeholders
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

    def end(self, state: str, reason: str = "", now: float | None = None) -> None:
        if state not in STATES or state == "active":
            raise ValueError(f"a task ends as done, cancelled or expired, not {state!r}")
        if self.state != "active":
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
                "steps": [{"text": s.text, "status": s.status} for s in self._steps],
                "entries": [e.to_dict() for e in self._entries], "files": list(self._files),
                "approvals": [a.to_dict() for a in self._approvals], "scope": self.scope.to_dict(),
                "created_at": self.created_at, "active_at": self.active_at, "state": self.state,
                "end_reason": self.end_reason}

    @classmethod
    def from_dict(cls, d: dict) -> "TaskRecord":
        t = cls(d.get("goal", ""), d.get("lead", ""), id=d.get("id"), app=d.get("app", ""),
                now=float(d.get("created_at") or 0))
        t._steps = [Step(s.get("text", ""), s.get("status", "pending")) for s in d.get("steps") or []]
        t._entries = [Entry.from_dict(e) for e in d.get("entries") or []]
        t._files = list(d.get("files") or [])
        t._approvals = [Approval.from_dict(a) for a in d.get("approvals") or []]
        t.scope = Scope.from_dict(d.get("scope"))
        t.active_at = float(d.get("active_at") or t.created_at)
        t.state = d.get("state", "active") if d.get("state") in STATES else "active"
        t.end_reason = d.get("end_reason", "")
        return t
