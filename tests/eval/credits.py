"""F66: what a live eval spends, and a cap it stops at.

Both evals (Guide, Files) sum the credits the server charged for each call
(the worker's x-oculiz-credits, `meter["credits"]`) per task and in total,
and take --max-credits. Before each task the run asks the budget whether
the next task still fits: spent so far plus the cost of a task (the most
expensive task so far in this run, or before the first task the last
saved run's per-task cost). When it doesn't, the remaining tasks are
marked "credit_cap" and not run: no call is made for them.

`estimate()` quotes a run before it starts, from the newest saved results
of the same eval (credits per task × tasks).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

CAP_STATUS = "credit_cap"
CAP_NOTE = "not run: credit cap reached"


@dataclass
class Budget:
    cap: float | None = None            # None: no cap
    prior_per_task: float | None = None  # the last saved run's credits per task (before this run has a figure)
    spent: float = 0.0
    per_task: list[float] = field(default_factory=list)

    def add(self, credits: float) -> None:
        self.per_task.append(round(float(credits or 0.0), 3))
        self.spent = round(self.spent + float(credits or 0.0), 3)

    def next_task_cost(self) -> float:
        if self.per_task:
            return max(self.per_task)
        return float(self.prior_per_task or 0.0)

    def allows_next(self) -> bool:
        if self.cap is None:
            return True
        return self.spent < self.cap and self.spent + self.next_task_cost() <= self.cap

    def report(self) -> dict:
        return {"total": round(self.spent, 2), "per_task": self.per_task, "cap": self.cap,
                "stopped_at_cap": self.cap is not None and not self.allows_next()}


def last_per_task(results: Path, pattern: str) -> float | None:
    """Credits per task in the newest results file matching `pattern` that
    reports them (Guide: summary.cost_per_task.credits; Files: summary.credits.per_task_mean)."""
    for p in sorted(results.glob(pattern), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            s = json.loads(p.read_text(encoding="utf-8")).get("summary") or {}
        except (OSError, ValueError):
            continue
        v = ((s.get("credits") or {}).get("per_task_mean") if isinstance(s.get("credits"), dict) else None) \
            or (s.get("cost_per_task") or {}).get("credits")
        if v:
            return float(v)
    return None


def estimate(results: Path, pattern: str, tasks: int) -> dict:
    per = last_per_task(results, pattern)
    return {"per_task": per, "tasks": tasks, "total": round(per * tasks, 1) if per else None}
