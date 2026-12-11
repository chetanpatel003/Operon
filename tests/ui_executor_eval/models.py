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
    """A live model's reply -> one Command, through the product's own translator (autopilot/translator.py). A reply it
    refuses (unknown command, code, a missing argument) is an Ending("refuse", <code>): the task stops there."""
    from backend.companion.autopilot.translator import translate

    parsed = translate(text or "")
    if not parsed.ok:
        return Ending("refuse", reason=parsed.reason)
    c = parsed.command
    if c.kind == CommandKind.DONE:
        return Ending("done", text=c.text)
    if c.kind == CommandKind.ASK:
        return Ending("ask", text=c.text)
    return c


class LiveModel:
    """The decide step on a real model (bake-off, UIX-T T2). One Decide call per decision: the product's own prompt
    (decide.SYSTEM, decide.build_prompt) to `send(system, prompt) -> Reply`, then parse_reply. Calls are made only
    through bakeoff.py, behind its cost guards; tests give it a stub `send`."""

    def __init__(self, goal: str, send, budget=None):
        self.goal, self.send, self.budget = goal, send, budget
        self.calls = 0
        self.lines: list[str] = []  # UIX-R R3: earlier steps as the product writes them (history_line), with outcomes
        self._prev = None  # (Command, the Observation it was sent on)
        self.last_text = ""  # the last raw reply (bakeoff.py keeps it, cut short, only when it failed to parse)

    async def decide(self, obs: Observation, history: list) -> Optional[Decision]:
        from backend.companion.autopilot.decide import SYSTEM, DecideRequest, build_prompt, history_line, redacted
        from backend.companion.autopilot.types import DRIVER_KINDS
        from backend.companion.autopilot.verify import _same_look

        if self.budget is not None and not self.budget.room():
            return Ending("refuse", reason="step_limit")  # the run's credit cap: stop asking
        if self._prev is not None:  # what the last command did, read from this look: the loop's own words for it
            cmd, before = self._prev
            if cmd.kind in DRIVER_KINDS:
                outcome = "nothing changed" if _same_look(before, obs) else "done"
            else:
                outcome = "said"
            self.lines.append(history_line(len(self.lines) + 1, redacted(cmd), outcome))
            self._prev = None
        reply = await self.send(SYSTEM, build_prompt(DecideRequest(self.goal, obs, tuple(self.lines[-8:]))))
        self.calls += 1
        self.last_text = reply.text or ""
        if self.budget is not None:
            self.budget.spend(reply.credits)
        d = parse_reply(reply.text, obs)
        if isinstance(d, Command):
            self._prev = (d, obs)
        return d
