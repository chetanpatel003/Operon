"""The engine's safety check for one command, before it can reach act() and the trust gate.

    allow    run it (act() and the trust gate still apply underneath)
    confirm  ask the user on a card written by code, then run only on yes
    deny     never run; the user is told why (a code line)

T1 holds the rules every mode needs from the start: a secure field is never typed into, and Background never moves
the pointer. T2 adds the hard-deny and always-confirm tables, the risk check and the risky-name floor.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..autopilot.types import Command, CommandKind, Control, Observation
from .modes import Mode

ALLOW, CONFIRM, DENY = "allow", "confirm", "deny"

POINTER_KINDS = frozenset({CommandKind.CLICK_AT})
VALUE_KINDS = frozenset({CommandKind.TYPE, CommandKind.SELECT})


@dataclass(frozen=True)
class Verdict:
    action: str
    rule: str = ""
    card: str = ""  # confirm: the card's words; deny: the line the user hears. Written by code.
    risk: Optional[float] = None
    ms: int = 0
    source: str = ""  # who scored the risk: model, offline, "" when no score was needed


def _app(obs: Observation) -> str:
    return (obs.where or obs.title or "this app")[:60]


def secure_target(cmd: Command, ctl: Optional[Control]) -> bool:
    return cmd.kind in VALUE_KINDS and ctl is not None and bool(ctl.secure)


def base_rules(cmd: Command, ctl: Optional[Control], obs: Observation, mode: Mode) -> Optional[Verdict]:
    if secure_target(cmd, ctl):
        return Verdict(DENY, "secure_field", "That field is for a password or code. Please fill it in yourself.")
    if mode == Mode.BACKGROUND and cmd.kind in POINTER_KINDS:
        return Verdict(DENY, "background_no_pointer",
                       "That needs the pointer, and Background mode never moves it. Switch to Drive in Settings.")
    return None


class Safety:
    async def assess(self, cmd: Command, ctl: Optional[Control], obs: Observation, mode: Mode,
                     goal: str = "") -> Verdict:
        return base_rules(cmd, ctl, obs, mode) or Verdict(ALLOW)
