"""F239 (UIX-T, T2): saved details in the Autopilot loop, behind the profile switch (off by default).

The loop stays value-free. It asks this adapter, only when the switch is on:

    offered()        the saved fields' NAMES (for the Decide prompt and the plan card's approval)
    card_lines()     the plan card's lines WITH the values: the one place a value is shown, so the user approves it
    approve()        the plan card's yes, for this task only (profile_data.Approvals)
    fill(cmd, ctl)   at the typing step, after Check allowed it: `type @n "{profile:email}"` -> the value, through
                     profile_data.fill (never into a secure field, only an approved field, only a matching control)
    end()            the task ended: the approval is gone and can't come back

With the switch off, `for_turn` returns None and nothing reads the saved profile file.
"""

from __future__ import annotations

import time
from typing import Optional, Sequence

from . import profile_data
from .types import Command, Control


class Profile:
    def __init__(self, task_id: str, values: dict, turn=None) -> None:
        self.task_id = task_id or "autopilot"
        self._values = {k: v for k, v in values.items() if k in profile_data.FIELDS and v}
        self._approvals = profile_data.Approvals()
        self._turn = turn

    def offered(self) -> tuple[str, ...]:
        return tuple(f for f in profile_data.FIELDS if f in self._values)

    def card_lines(self, fields: Sequence[str]) -> list[str]:
        return [f'Type your saved {f.replace("_", " ")} "{self._values[f]}" where a form asks for it'
                for f in fields if f in self._values]

    def approve(self, fields: Sequence[str]) -> None:
        self._approvals.approve(self.task_id, fields)

    def fill(self, command: Command, control: Optional[Control]) -> "profile_data.FillResult":
        return profile_data.fill(command, control, self.task_id, self._approvals, use_log=_UseLog(self._turn),
                                 profile=self._values)

    def end(self) -> None:
        self._approvals.end_task(self.task_id)


class _UseLog:
    """Each use, by field NAME, in the turn's trace (never the value)."""

    def __init__(self, turn) -> None:
        self.turn = turn

    def log_use(self, task_id: str, field_name: str, ts: float) -> None:
        tr = getattr(self.turn, "tr", None)
        if tr is not None:
            try:
                tr.step("profile_use", {"field": field_name}, "filled")
            except Exception:
                pass


def for_turn(turn) -> Optional[Profile]:
    """The saved details for this turn's task, only when the profile switch is on (else None: nothing is read)."""
    if not profile_data.enabled():
        return None
    values = profile_data.load_profile()
    rec = getattr(turn, "task", None)
    p = Profile(str(getattr(rec, "id", "") or f"autopilot-{int(time.time())}"), values, turn)
    return p if p.offered() else None
