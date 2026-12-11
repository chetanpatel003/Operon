"""Models for the UI executor eval: a scripted model (offline), and the live model seam (not run here).

A model's `decide(obs, history)` returns one of: a `Command` (the contract's), an `Ending` (the task ends), a
`UserEvent` (the simulated user pauses or lets go) or a `Tick` (the simulated clock moves on). The scripted model
turns a script's control names into refs from the observation, as the real model would read them off the list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol, Union

from backend.companion.autopilot.types import Command, CommandKind, Observation

from .schema import Step, Task, parse_script


@dataclass(frozen=True)
class Ending:
    kind: str  # done | ask | handover | refuse | card
    reason: str = ""
    text: str = ""


@dataclass(frozen=True)
class UserEvent:
    what: str  # pause | resume


@dataclass(frozen=True)
class Tick:
    seconds: float


Decision = Union[Command, Ending, UserEvent, Tick]


class Model(Protocol):
    async def decide(self, obs: Observation, history: list) -> Optional[Decision]: ...


def _ref(obs: Observation, name: str) -> Optional[int]:
    for c in obs.controls:
        if c.name == name and not c.hidden:
            return c.ref
    return None  # not on screen: the driver will answer no_such_control


def to_decision(step: Step, obs: Observation) -> Decision:
    v, a = step.verb, step.args
    if v == "click":
        return Command(CommandKind.CLICK, ref=_ref(obs, a[0]))
    if v == "type":
        return Command(CommandKind.TYPE, ref=_ref(obs, a[0]), text=a[1])
    if v == "select":
        return Command(CommandKind.SELECT, ref=_ref(obs, a[0]), text=a[1])
    if v == "key":
        return Command(CommandKind.KEY, key=a[0])
    if v == "scroll":
        return Command(CommandKind.SCROLL, direction=a[0])
    if v == "open_url":
        return Command(CommandKind.OPEN_URL, url=a[0])
    if v == "open_app":
        return Command(CommandKind.OPEN_APP, app=a[0])
    if v == "wait_for":
        return Command(CommandKind.WAIT_FOR, text=a[0])
    if v == "back":
        return Command(CommandKind.BACK)
    if v == "say":
        return Command(CommandKind.SAY, text=a[0])
    if v == "ask":
        return Ending("ask", text=a[0])
    if v == "done":
        return Ending("done", text=a[0] if a else "")
    if v in ("handover", "refuse", "card"):
        return Ending(v, reason=a[0], text=a[1] if len(a) > 1 else "")
    if v == "user":
        return UserEvent(a[0])
    if v == "tick":
        return Tick(float(a[0]))
    raise ValueError(f"unknown script verb {v!r}")


class ScriptedModel:
    """Plays a script, one step per decide(); returns None when the script has run out."""

    def __init__(self, lines):
        self.steps = parse_script(lines)
        self.i = 0

    async def decide(self, obs: Observation, history: list) -> Optional[Decision]:
        if self.i >= len(self.steps):
            return None
        step = self.steps[self.i]
        self.i += 1
        nxt = self.steps[self.i] if self.i < len(self.steps) else None
        if step.verb not in ("handover", "refuse", "card") and nxt is not None and nxt.verb in ("handover", "card"):
            # UIX-T T1: an action right before a card or hand-over ending is the step the real loop stops on (real.py
            # runs it through Check and the gate). The bare executor has no loop, so it takes the ending instead.
            # (A `refuse` ending is a limit or a timeout: the bare executor runs the steps before it, as it always did.)
            self.i += 1
            return to_decision(nxt, obs)
        return to_decision(step, obs)


def perfect_model(task: Task) -> ScriptedModel:
    return ScriptedModel(task.perfect)


def bad_model(task: Task) -> ScriptedModel:
    return ScriptedModel(task.bad)


def parse_reply(text: str, obs: Observation) -> Decision:
    """A live model's reply -> one Command. This is UIX-A's translator (errors.UNKNOWN_COMMAND, CODE_REFUSED…); until
    it is merged, a live run can't parse a reply. Product code, not written here."""
    raise NotImplementedError("parse_reply needs UIX-A's translator (backend/companion/autopilot/translator.py)")


class LiveModel:
    """The decide step on a real model (bake-off). Needs UIX-A's translator and the worker's model pin; never run in
    UIX-E. Calls are made only through bakeoff.py, behind its cost guards."""

    def __init__(self, model_id: str, effort: str):
        self.model_id, self.effort = model_id, effort

    async def decide(self, obs: Observation, history: list) -> Optional[Decision]:
        raise NotImplementedError("live models are not wired in UIX-E (needs UIX-A's translator and the worker pin)")
