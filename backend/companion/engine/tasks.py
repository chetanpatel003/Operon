"""The engine's task list: the steps the planner announced (`step "…"` lines) and the commands it ran or planned.

In dry-run every command becomes a planned entry for the plan card: what would happen and what the gate would say
(run, ask first, refused). Entries hold the command's kind, its target's role and name, and never a typed value.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

PLANNED, RUNNING, DONE, ASKED, REFUSED, SKIPPED, FAILED = (
    "planned", "running", "done", "asked", "refused", "skipped", "failed")


@dataclass
class Entry:
    n: int
    text: str  # for a step: the planner's words; for a command: a line written by code (never a typed value)
    kind: str  # "step" or a command kind
    state: str = PLANNED
    rule: str = ""  # the safety rule that decided it, when one did
    target: Optional[dict] = None  # E2: {"screen": [x, y, w, h], "label"}: this look's control, or click_at's point


@dataclass
class TaskList:
    goal: str = ""
    entries: list = field(default_factory=list)

    def _next_n(self) -> int:
        return len(self.entries) + 1

    def add_step(self, text: str) -> Entry:
        e = Entry(self._next_n(), text.strip()[:120], "step")
        self.entries.append(e)
        return e

    def add_command(self, line: str, kind: str, state: str = PLANNED, rule: str = "",
                    target: Optional[dict] = None) -> Entry:
        e = Entry(self._next_n(), line[:160], kind, state, rule, target)
        self.entries.append(e)
        return e

    def steps(self) -> list:
        return [e for e in self.entries if e.kind == "step"]

    def commands(self) -> list:
        return [e for e in self.entries if e.kind != "step"]

    def last(self) -> Optional[Entry]:
        return self.entries[-1] if self.entries else None

    def card_lines(self) -> list[str]:
        """The plan card's lines, in order."""
        out = []
        for e in self.entries:
            if e.kind == "step":
                out.append(e.text)
            else:
                tag = {ASKED: " (would ask you first)", REFUSED: " (would not do this)"}.get(e.state, "")
                out.append(f"  {e.text}{tag}")
        return out

    def opened(self) -> list[str]:
        """The sites and apps this task opened, each once, for the request after it ("close the tabs", bug 107)."""
        return list(dict.fromkeys(re.sub(r"^Open (?:it on |the )?", "", e.text) for e in self.entries
                                  if e.kind in ("open_url", "open_app") and e.state == DONE))[:8]

    def summary(self, limit: int = 12) -> str:
        """For the planner's next prompt: what has happened so far (code-written lines)."""
        rows = [f"{e.n}. {e.text} [{e.state}]" for e in self.entries[-limit:]]
        return "\n".join(rows)

    def targets(self) -> list:
        """E2: the planned commands' targets, in order (the plan card rings them)."""
        return [e.target for e in self.commands() if e.target]
