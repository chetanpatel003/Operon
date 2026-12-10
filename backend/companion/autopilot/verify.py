"""Verify: did the action take? F120's own check, never a second copy of it (UIX-A step 7), read strictly (F225).

The rule is guide_advance.verify (F120), which asks guide_check.verdict (phase 6, F24) and so escalate.judge. Nothing
here judges a screen: this module only hands those what they read, built from the Driver's Observations:

    the command's `expect`   -> the step's expected change (PlanStepChange wraps F120's plan-step dict)
    before / after           -> the "looks" they compare; a second look, if wanted, is a fresh driver.observe()
    the target control       -> the fingerprint they check

Guide is lenient: its "matched" means "it took, or can't be told". The executor clicks and types by itself, so after a
"matched" this asks the same rule which of the two it was, and only its DONE is "done". "Can't tell", a check past
F120's time limit and an error are all "unsure": the loop looks once more and then stops. F120's retry (nothing
changed) is "failed". ActResult.changed is not used: "something changed" is not the expected change.

F120's rule reads `expected_change` only ("none": nothing to see, so nothing is checked); `match` is carried but nothing
checks it (F226)."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Awaitable, Callable, Mapping, Optional

from .. import escalate, guide_advance, guide_check
from .types import ActResult, Command, CommandKind, Control, Observation

log = logging.getLogger("oculiz.autopilot.verify")

_SECOND_LOOK_S = 1.0
# For a command on no control (open a page, go back, a bare key): matches nothing, so the rule can still say DONE for
# another page or window, and otherwise can't tell.
_NO_CONTROL = {"role": "", "name": "", "path": []}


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


# The check's own word for a text field (escalate.FOCUS_KINDS): only a field's taking focus is a click's result.
_KINDS = {"textbox": "edit", "searchbox": "edit"}


def _look(obs: Observation) -> escalate.Look:
    """An Observation in the shape the check reads. The page's text goes in as one more item, so that text appearing
    ("Thanks, sent") is never read as "nothing changed" and clicked a second time. "focused" is the focused element,
    not a state: a button that merely took focus has not changed."""
    controls, focused = [], None
    for c in obs.controls:
        item = {"kind": _KINDS.get(c.role, c.role), "name": c.name, "rect": list(c.box or (0, 0, 0, 0)),
                "state": sorted(c.state - {"focused"}), "enabled": "disabled" not in c.state, "value": c.value,
                "path": list((c.fingerprint or {}).get("path") or [])}
        controls.append(item)
        if "focused" in c.state:
            focused = item
    controls.append({"kind": "page_text", "name": f"{obs.title}\n{obs.data_text}", "rect": [0, 0, 0, 0]})
    where = hash((obs.window_id, obs.where))  # another page or window: the check's "window" answer
    return escalate.Look(controls=controls, windows=(where,), front=where, focused=focused)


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
    """"done" (F120's rule saw the change), "failed" (nothing changed) or "unsure" (anything else) for one action."""
    if target is None and command.ref is not None:
        target = before.control(command.ref)
    first: Future = Future()
    first.set_result(_look(before))
    step = guide_check.StepCheck(first, _already(command, target))
    running = asyncio.get_running_loop()
    unused = [after]
    seen: list[escalate.Look] = []

    def look(_prep) -> escalate.Look:  # called on a worker thread by the check
        if unused:
            got = _look(unused.pop())
        elif look_again is None:
            got = _look(after)
        else:
            got = _look(asyncio.run_coroutine_threadsafe(look_again(), running).result(_SECOND_LOOK_S))
        seen.append(got)
        return got

    expected = command.expect.expected_change if command.expect is not None else ""
    fp = dict(target.fingerprint) if target and target.fingerprint else dict(_NO_CONTROL)
    fp["role"] = _KINDS.get(fp.get("role", ""), fp.get("role", ""))
    inst = guide_advance.Instant(same_window=False, expected=expected or "unknown", check=step, target_fp=fp)
    turn = SimpleNamespace(cancel=threading.Event(), prep=None, clicked=None, tr=_Quiet())
    host = SimpleNamespace(look=look, front_window=lambda: None, state=SimpleNamespace(guide=None))
    limit = guide_advance.VERIFY_S
    t0 = time.monotonic()
    try:
        outcome = await guide_advance.verify(turn, host, inst)
        if outcome == guide_advance.RETRY:
            return "failed"
        if outcome != guide_advance.MATCHED or time.monotonic() - t0 >= limit - 0.02:
            return "unsure"  # F120 says "matched" when its time runs out
        if inst.expected == "none":
            return "done"
        if not seen:
            return "unsure"
        last = seen[-1]
        shim = SimpleNamespace(step_check=step, target_fp=fp, handed_step=None)
        said = guide_check.verdict(shim, SimpleNamespace(look=lambda _prep: last), None, None, True)
        return "done" if said is not None and said.result == escalate.DONE else "unsure"
    except Exception as e:  # noqa: BLE001
        log.warning("autopilot verify failed: %s", type(e).__name__)  # never the message: it may hold page text
        return "unsure"
