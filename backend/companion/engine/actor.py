"""The engine's only way to act: Autopilot's gated.Gate, so every command goes through act() and the trust gate (its
rows, cards, approvals and trace) before the driver touches the screen. There is no second path to input."""

from __future__ import annotations

from typing import Optional

from ..autopilot.gated import Gate, focus_of, screen_of
from ..autopilot.types import ActResult, Command, CommandKind, Control, Observation, PROFILE_NAME


class GateActor:
    def __init__(self, turn, host, driver, profile: str = PROFILE_NAME) -> None:
        self.gate = Gate(turn, host, profile=profile)
        self.driver = driver

    async def __call__(self, cmd: Command, ctl: Optional[Control], obs: Observation, confirmed: bool) -> ActResult:
        if confirmed:
            self.gate.confirm_next(cmd)  # the user said yes on the engine's card: the gate's card doesn't ask again
            self._tell_driver(cmd)  # and the driver's own gate (a key, a pointer op) doesn't either: live, 22 Dec
        # The look `cmd` was chosen on: the driver goes by it when it finds a row's button again (bug 53); it may have
        # looked since (to check the last step).
        self.driver.chosen_on = obs
        # A key is judged by the control that has the keyboard as it is pressed. The desktop and browser drivers read
        # that and have a gate of their own; this look may be from before the last click or the typing (bug 71).
        focus = focus_of(obs, ctl) if cmd.kind == CommandKind.KEY and not getattr(self.driver, "gates_keys", False) else None
        return await self.gate.run(cmd, ctl, obs.where if obs is not None else "", lambda: self.driver.act(cmd),
                                   focus=focus, on_yes=lambda: self._tell_driver(cmd),
                                   screen=screen_of(cmd, obs))

    def _tell_driver(self, cmd: Command) -> None:
        to_driver = getattr(self.driver, "confirm_next", None)
        if callable(to_driver):
            to_driver(cmd)
