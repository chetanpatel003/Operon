"""Small interfaces UIX-C needs from the rest of the executor (UIX-A's loop and card, the task system).

UIX-C never imports UIX-A or UIX-B code. It calls these protocols; UIX-Z connects the real task, trace and card to
them. The fakes below are for tests. None of these ever carries a profile VALUE: only field names, task ids and times.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class TaskEntry:
    """One entry on the task (tasks.py entries have `source` and `by`). `kind` is "profile_approval" for the one-time
    approval of form-profile fields: `fields` holds field NAMES only, never values."""
    task_id: str
    kind: str
    source: str  # types.Source value: "user" (the user's Confirm on the plan card)
    by: str  # "user"
    fields: tuple[str, ...] = ()
    ts: float = 0.0


@runtime_checkable
class TaskLog(Protocol):
    def add_entry(self, entry: TaskEntry) -> None: ...


@runtime_checkable
class UseLog(Protocol):
    def log_use(self, task_id: str, field_name: str, ts: float) -> None:
        """One line per use of a profile field: its NAME, the task and the time. Never the value."""


@runtime_checkable
class Asker(Protocol):
    async def ask(self, text: str, choices: tuple[str, ...]) -> str:
        """Show a card worded by code; return the chosen choice, or "" for a timeout or cancel."""


@dataclass
class FakeTaskLog:
    entries: list[TaskEntry] = field(default_factory=list)

    def add_entry(self, entry: TaskEntry) -> None:
        self.entries.append(entry)


@dataclass
class FakeUseLog:
    uses: list[tuple[str, str, float]] = field(default_factory=list)

    def log_use(self, task_id: str, field_name: str, ts: float) -> None:
        self.uses.append((task_id, field_name, ts))


@dataclass
class FakeAsker:
    answers: list[str] = field(default_factory=list)  # played in order; "" when empty
    asked: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)

    async def ask(self, text: str, choices: tuple[str, ...]) -> str:
        self.asked.append((text, tuple(choices)))
        return self.answers.pop(0) if self.answers else ""
