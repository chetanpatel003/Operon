"""F237 (UIX-Z, Z3): a lane's action through act() and the trust gate, before it touches the page or app.

The desktop lane reaches act() through escalate.run_step. The web lane acts inside its own browser page, which act.run()
can't do, so it hands act() a `perform` callback: the gate's rows, its cards (answered only by their ids), approvals and
the trace are exactly those of every other companion action, and the page is touched only when the gate passed or the
user confirmed on the gate's card.

    command     gate kind   args (never a typed value)   label            control app
    click       click       {}                           control name     the page's site
    type/select set_value   {}                           control name     the page's site
    key         key         {}                           the key          the page's site
    open url    open_url    {"url": url}                 ""               the page's site
    scroll, back, wait_for: read-only rows (pass, traced)

A refusal (row not_in_profile) -> not_supported; the user's no on the card -> declined; Stop -> stopped.
"""

from __future__ import annotations

import time
from typing import Awaitable, Callable, Optional

from .. import act as act_mod
from ..gate import commit_label
from . import errors
from .scope import site_of
from .types import PROFILE_NAME, ActResult, Command, CommandKind, Control

GATE_KIND = {CommandKind.CLICK: "click", CommandKind.CLICK_AT: "click", CommandKind.TYPE: "set_value", CommandKind.SELECT: "set_value",
             CommandKind.KEY: "key", CommandKind.OPEN_URL: "open_url", CommandKind.OPEN_APP: "open_app",
             CommandKind.SCROLL: "scroll", CommandKind.BACK: "back", CommandKind.WAIT_FOR: "wait_for",
             CommandKind.DRAG: "drag", CommandKind.HOVER: "hover"}  # Freefall parity


POINT_BUTTONS = frozenset({"button", "splitbutton", "link", "menuitem"})


class Gate:
    def __init__(self, turn, host=None, profile: str = PROFILE_NAME) -> None:
        self.turn, self.host, self.profile = turn, host, profile
        self._confirmed: Optional[Command] = None

    def confirm_next(self, command: Command) -> None:
        """F238 (UIX-T): the user said yes to exactly this command on Check's card (written by code): the gate's own
        card doesn't ask again for it. That one command only (matched by identity); the gate's rows still run."""
        self._confirmed = command

    async def run(self, command: Command, control: Optional[Control], where: str,
                  do: Callable[[], Awaitable[ActResult]], at_point: Optional[dict] = None) -> ActResult:
        """`at_point`: for a click_at, what Accessibility read at the point ({"kind", "name"}), or None."""
        t0 = time.monotonic()
        kind = GATE_KIND.get(command.kind)
        if kind is None:
            return ActResult(False, reason=errors.NOT_SUPPORTED)
        args: dict = {"url": command.url} if command.kind == CommandKind.OPEN_URL else {}
        label = (control.name if control is not None else "") or (command.key if command.kind == CommandKind.KEY
                                                                   else "")
        if not label and command.kind in (CommandKind.DRAG, CommandKind.HOVER):
            label = command.text  # Freefall parity: the gate judges a drag by the name of what it picks up
        if command.kind == CommandKind.CLICK_AT and control is None:
            # A click by pixels: judged by what is at the point, its name and the AI's own label (both only ever add a
            # reason to ask: a name that reads as a commit asks).
            name = " ".join(str((at_point or {}).get("name") or "").split())
            label = name if name and commit_label(name) else (command.text or name)
        app = site_of(where) if "://" in (where or "") else (where or "")  # a page's site, or a desktop app's name
        ctl = {"app": app, "name": label, "role": control.role if control is not None else ""}
        if command.kind == CommandKind.CLICK_AT and control is None and at_point:
            # What Accessibility calls it: only a button, link or menu item is one the task's "submit" makes commit.
            got = str(at_point.get("kind") or "").lower()
            # a link stays a link: it opens a page and commits only by its words (gate.is_link, live 21 Dec)
            ctl["kind"] = "link" if got in ("link", "hyperlink") else "button" if got in POINT_BUTTONS else "control"
        done: list[ActResult] = []

        async def perform(turn, action, tier):
            r = await do()
            done.append(r)
            turn.tr.step(action.kind, {}, "ok" if r.ok else f"failed:{r.reason or 'unknown'}", tier=tier)
            return act_mod.Result("ok" if r.ok else "failed", {"reason": r.reason})

        confirmed = self._confirmed is command
        self._confirmed = None
        res = await act_mod.act(self.turn, self.host, act_mod.Action(kind, args, label=label, control=ctl),
                                profile=self.profile, perform=perform, confirmed=confirmed)
        if done:
            return done[0]
        ms = int((time.monotonic() - t0) * 1000)
        if res.status == "refused":
            return ActResult(False, reason=errors.NOT_SUPPORTED, ms=ms)
        if res.status == "cancelled" or getattr(self.turn, "cancel", None) is not None and self.turn.cancel.is_set():
            return ActResult(False, reason=errors.STOPPED, ms=ms)
        return ActResult(False, reason=errors.DECLINED, ms=ms)  # the user's no, or no answer, on the gate's card
