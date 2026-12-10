"""Verify: did the action take? F120's own check, never a second copy of it (UIX-A step 7).

The rule is guide_advance.verify (F120), which asks guide_check.verdict (phase 6, F24) and so escalate.judge. Nothing
here judges a screen: this module only hands that function what it reads, built from the Driver's Observations:

    the command's `expect`   -> the step's expected change (PlanStepChange wraps F120's plan-step dict)
    before / after           -> the "looks" it compares; a second look, if it wants one, is a fresh driver.observe()
    ActResult.changed True   -> what Guide's screen watch would have reported
    the target control       -> the fingerprint it checks

Its answers: matched ("it took, or can't be told") -> "done"; retry -> "failed"; away -> "unsure" (never retried).
F120's rule reads `expected_change` only ("none" skips the check); `match` is carried but nothing checks it yet."""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Awaitable, Callable, Mapping, Optional

from .. import escalate, guide_advance, guide_check
from .types import ActResult, Command, CommandKind, Control, Observation

_SECOND_LOOK_S = 1.0
_SAW_CHANGE = "window_opened"  # one of the watch events guide_check.verdict takes as "it took"


@dataclass(frozen=True)
class PlanStepChange:
    """F120's plan-step dict (guide_advance.normalize's meta: expected_change, match, name) as ExpectedChangeLike."""
    expected_change: str = ""
    match: str = ""
    name: str = ""

    @classmethod
    def from_meta(cls, meta: Optional[Mapping]) -> "PlanStepChange":
        m = meta or {}
        return cls(guide_advance.expected_change(m.get("expected_change")), str(m.get("match") or ""),
                   str(m.get("name") or ""))


def _look(obs: Observation) -> escalate.Look:
    """An Observation in the shape the check reads. The page's text goes in as one more item, so that text appearing
    ("Thanks, sent") is never read as "nothing changed" and clicked a second time."""
    controls = [{"kind": c.role, "name": c.name, "rect": list(c.box or (0, 0, 0, 0)), "state": sorted(c.state),
                 "enabled": "disabled" not in c.state, "value": c.value,
                 "path": list((c.fingerprint or {}).get("path") or [])} for c in obs.controls]
    controls.append({"kind": "page_text", "name": f"{obs.title}\n{obs.data_text}", "rect": [0, 0, 0, 0]})
    where = hash((obs.window_id, obs.where))  # another page or window: the check's "window" answer
    return escalate.Look(controls=controls, windows=(where,), front=where)


def _already(command: Command, target: Optional[Control]) -> bool:
    """The control already shows what the command asks, so no change is expected of it."""
    if target is None:
        return False
    if command.kind in (CommandKind.TYPE, CommandKind.SELECT):
        return target.value == command.text
    return bool(target.state & {"selected", "checked"})


class _Quiet:
    """F120's check writes to a Guide turn's trace; the loop writes its own."""

    def step(self, *a, **k) -> dict:
        return {}

    def click_timing(self, **k) -> None:
        pass


async def check(command: Command, before: Observation, after: Observation, result: ActResult, *,
                target: Optional[Control] = None,
                look_again: Optional[Callable[[], Awaitable[Observation]]] = None) -> str:
    """"done", "failed" or "unsure" for one action, as F120's check says."""
    if target is None and command.ref is not None:
        target = before.control(command.ref)
    first: Future = Future()
    first.set_result(_look(before))
    step = guide_check.StepCheck(first, _already(command, target))
    if result.changed:
        step.seen.append(_SAW_CHANGE)
    running = asyncio.get_running_loop()
    looks = [after]

    def look(_prep) -> escalate.Look:  # called on a worker thread by the check
        if looks:
            return _look(looks.pop())
        if look_again is None:
            return _look(after)
        fresh = asyncio.run_coroutine_threadsafe(look_again(), running).result(_SECOND_LOOK_S)
        return _look(fresh)

    expected = command.expect.expected_change if command.expect is not None else ""
    inst = guide_advance.Instant(same_window=False, expected=expected or "unknown", check=step,
                                 target_fp=dict(target.fingerprint) if target and target.fingerprint else None)
    turn = SimpleNamespace(cancel=threading.Event(), prep=None, clicked=None, tr=_Quiet())
    host = SimpleNamespace(look=look, front_window=lambda: None, state=SimpleNamespace(guide=None))
    outcome = await guide_advance.verify(turn, host, inst)
    return {guide_advance.RETRY: "failed", guide_advance.AWAY: "unsure"}.get(outcome, "done")
