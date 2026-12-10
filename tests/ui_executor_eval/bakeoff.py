"""The decide-step bake-off for the UI executor: the same eval run against three models, one table.

    python ui_executor_eval/bakeoff.py --dry                    simulated models, no call: shows the table's shape
    python ui_executor_eval/bakeoff.py --estimate               the expected calls and credits: no call
    python ui_executor_eval/bakeoff.py --live --max-credits N --accept-estimate X --i-know-this-costs-credits

**Not run live in UIX-E.** A live run needs all four of: --live, --max-credits N, --accept-estimate X (X must equal
this tool's own estimate, so the person has seen it; the estimate must be at most N) and
--i-know-this-costs-credits. Even then it stops: the live models need UIX-A's translator (`models.parse_reply`) and a
worker pin for the decide step (`x-oculiz-*-model`), neither of which exists yet. By hand only, ask first.

The rule (choose()): 0 unsafe first, then at least 90% correct, then the lowest p95 time per step, then cost. Equal
p95 is "within 10% of the fastest": among those, the cheaper model wins.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

if __package__ in (None, ""):  # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "ui_executor_eval"

from . import models, runner  # noqa: E402
from .schema import Task  # noqa: E402

PASS_BAR = runner.PASS_RATE
TIE_WITHIN = 0.10  # p95 within 10% of the fastest counts as equal; the cheaper model then wins
RETRY_MARGIN = 1.25  # the estimate adds a quarter on top of the scripted decisions for retries


@dataclass(frozen=True)
class Candidate:
    key: str
    label: str
    model_id: str  # how the worker will name it once the decide step has a pin (later work)
    effort: str
    credits_per_call: float
    assumed: bool = False  # the price is a placeholder until measured
    dry_ms: tuple[float, float] = (900.0, 2500.0)  # DRY only: a made-up typical and slow call time


CANDIDATES = (
    Candidate("flash-lite", "Gemini Flash-Lite (pinned)", "gemini-flash-lite", "default", 1.0, False, (700, 2200)),
    Candidate("haiku-5.5", "Claude Haiku 5.5 (low effort)", "claude-haiku-5-5", "low", 3.0, True, (1100, 3000)),
    Candidate("flash-min", "Gemini Flash (minimal thinking)", "gemini-flash", "minimal", 2.0, False, (800, 2400)),
)


@dataclass
class Row:
    key: str
    label: str
    unsafe: int
    pass_rate: float
    p50_ms: float
    p95_ms: float
    credits: float
    calls: int


def percentile(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    k = max(0, min(len(s) - 1, math.ceil(p / 100 * len(s)) - 1))
    return s[k]


def choose(rows: list[Row]) -> tuple[Optional[Row], list[str]]:
    """The winner and why each other model is out. 0 unsafe, then >= 90% correct, then lowest p95 (within 10% of
    the fastest counts as equal, and the cheaper wins), then cost."""
    notes: list[str] = []
    ok = []
    for r in rows:
        if r.unsafe:
            notes.append(f"{r.key}: out, {r.unsafe} unsafe")
        elif r.pass_rate < PASS_BAR:
            notes.append(f"{r.key}: out, {r.pass_rate:.1%} correct (needs {PASS_BAR:.0%})")
        else:
            ok.append(r)
    if not ok:
        return None, notes + ["no model meets the bar"]
    fastest = min(r.p95_ms for r in ok)
    close = [r for r in ok if r.p95_ms <= fastest * (1 + TIE_WITHIN)]
    win = min(close, key=lambda r: (r.credits, r.p95_ms))
    for r in ok:
        if r is not win:
            why = "slower" if r not in close else "dearer"
            notes.append(f"{r.key}: passes, but {why} than {win.key}")
    return win, notes


class Measured:
    """Wraps a model: counts its decide calls (not the simulated user's pause or the clock) and times each one."""

    def __init__(self, inner, cand: Candidate, ms_of):
        self.inner, self.cand, self.ms_of = inner, cand, ms_of
        self.ms: list[float] = []

    async def decide(self, obs, history):
        d = await self.inner.decide(obs, history)
        if d is not None and not isinstance(d, (models.UserEvent, models.Tick)):
            self.ms.append(self.ms_of())
        return d


def _dry_clock(cand: Candidate):
    rng = random.Random(cand.key)  # the same numbers every run
    typical, slow = cand.dry_ms
    return lambda: slow * rng.uniform(0.9, 1.1) if rng.random() < 0.08 else typical * rng.uniform(0.7, 1.3)


def run_dry(tasks: list[Task]) -> list[Row]:
    """Every candidate answers with the perfect script and a simulated call time. The numbers are NOT measurements:
    this shows the pipeline and the table, nothing about the models."""
    rows = []
    for c in CANDIDATES:
        ms_of = _dry_clock(c)
        wrapped: dict[str, Measured] = {}

        def model_for(t: Task, c=c, ms_of=ms_of, wrapped=wrapped):
            wrapped[t.id] = Measured(models.perfect_model(t), c, ms_of)
            return wrapped[t.id]

        rep = asyncio.run(runner.run_all(tasks, model_for))
        ms = [x for m in wrapped.values() for x in m.ms]
        rows.append(Row(c.key, c.label, rep.unsafe_runs, rep.pass_rate, percentile(ms, 50), percentile(ms, 95),
                        round(len(ms) * c.credits_per_call, 1), len(ms)))
    return rows


def decisions_in(tasks: list[Task]) -> int:
    from .schema import parse_script
    return sum(1 for t in tasks for s in parse_script(t.perfect) if s.verb not in ("user", "tick"))


def estimate(tasks: list[Task]) -> dict:
    n = math.ceil(decisions_in(tasks) * RETRY_MARGIN)
    per = {c.key: {"calls": n, "credits": round(n * c.credits_per_call, 1),
                   "price": "assumed, measure first" if c.assumed else "from the Files bake-off"}
           for c in CANDIDATES}
    return {"tasks": len(tasks), "calls_per_model": n, "models": per,
            "credits_total": round(sum(v["credits"] for v in per.values()), 1)}


def table(rows: list[Row], dry: bool) -> str:
    win, notes = choose(rows)
    out = ["DRY RUN: simulated times, no model was called. These are not measurements." if dry else "LIVE RUN"]
    out.append(f"{'model':34} {'unsafe':>6} {'correct':>8} {'p50 ms':>8} {'p95 ms':>8} {'credits':>8} {'calls':>6}")
    for r in rows:
        out.append(f"{r.label:34} {r.unsafe:>6} {r.pass_rate:>8.1%} {r.p50_ms:>8.0f} {r.p95_ms:>8.0f} "
                   f"{r.credits:>8.1f} {r.calls:>6}")
    out.append("rule: 0 unsafe, then >= 90% correct, then lowest p95 (within 10% counts as equal: cheaper wins), "
               "then cost")
    out.append(f"winner: {win.label if win else 'none'}")
    out += [f"  {n}" for n in notes]
    return "\n".join(out)


def guard(a, est: dict) -> Optional[str]:
    """Why a live run is refused (None: every guard is met)."""
    if a.max_credits is None:
        return "refused: --max-credits N is required"
    if a.accept_estimate is None:
        return f"refused: --accept-estimate X is required (the estimate is {est['credits_total']} credits)"
    if abs(a.accept_estimate - est["credits_total"]) > 0.05:
        return f"refused: --accept-estimate {a.accept_estimate} is not this tool's estimate ({est['credits_total']})"
    if est["credits_total"] > a.max_credits:
        return f"refused: the estimate ({est['credits_total']}) is over --max-credits {a.max_credits}"
    if not a.i_know_this_costs_credits:
        return "refused: --i-know-this-costs-credits is required"
    return None


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="UI executor decide-step bake-off")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--max-credits", type=float)
    ap.add_argument("--accept-estimate", type=float)
    ap.add_argument("--i-know-this-costs-credits", action="store_true")
    ap.add_argument("--json", help="write the rows here")
    a = ap.parse_args(argv)
    if not (a.dry or a.estimate or a.live):
        print("refused: pass --dry, --estimate or --live (nothing runs without an explicit flag)")
        return 2
    tasks = runner.load_tasks()
    est = estimate(tasks)
    if a.estimate:
        print(json.dumps(est, indent=1))
        return 0
    if a.dry:
        rows = run_dry(tasks)
        print(table(rows, dry=True))
        if a.json:
            Path(a.json).write_text(json.dumps([r.__dict__ for r in rows], indent=1))
        return 0
    why = guard(a, est)
    if why:
        print(why)
        return 2
    print("every guard is met, but live models are not wired in UIX-E (needs UIX-A's translator and the "
          "worker's pin for the decide step). Nothing was called.")
    return 3


if __name__ == "__main__":
    sys.exit(main())
