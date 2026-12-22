"""The engine's only way to act: Autopilot's gated.Gate, so every command goes through act() and the trust gate (its
rows, cards, approvals and trace) before the driver touches the screen. There is no second path to input."""

from __future__ import annotations

from typing import Optional

from ..autopilot.gated import Gate
from ..autopilot.types import ActResult, Command, Control, Observation, PROFILE_NAME


class GateActor:
    def __init__(self, turn, host, driver, profile: str = PROFILE_NAME) -> None:
        self.gate = Gate(turn, host, profile=profile)
        self.driver = driver

    async def __call__(self, cmd: Command, ctl: Optional[Control], obs: Observation, confirmed: bool) -> ActResult:
        if confirmed:
            self.gate.confirm_next(cmd)  # the user said yes on the engine's card: the gate's card doesn't ask again
            to_driver = getattr(self.driver, "confirm_next", None)
            if callable(to_driver):
                to_driver(cmd)  # and the driver's own gate (a key, a pointer op) doesn't either: live, 22 Dec
        return await self.gate.run(cmd, ctl, obs.where if obs is not None else "", lambda: self.driver.act(cmd))
