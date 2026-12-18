"""One safety policy per task (architecture item 4, 18 Dec 2026): the user's yes is asked once and honoured by every
layer underneath.

An engine action passes up to four checks: the engine's own safety (engine/safety.py), Autopilot's Check tiers, the
trust gate (gate.py) and, for an app or a page, the opener's scope check. Each was right on its own; together they
could ask about the same action two or three times (live: "Book now" asked twice; "open my email" was asked by the
engine and then again by the opener). The decision stays with the strictest layer; the ANSWER is now one record:

- a yes on the engine's card is kept here for the task, as (what is done, on what, where): a click on "Book now" on
  irctc.co.in, typing into "To" in Outlook, opening Spotify
- the same action asks no second time in this task: not from the engine, and not from the gate below it (the task's
  scope gets the same narrow APPROVED rule the UI executor writes, F236, which gate.decide honours)
- never wider: another control, another kind of action, another site or app, or a nameless control is asked about
- a DENY is never turned into anything else; nothing here can allow what a layer refuses
"""

from __future__ import annotations

import logging
from typing import Optional
from urllib.parse import urlsplit

from ..autopilot.types import Command, CommandKind, Control, Observation

log = logging.getLogger(__name__)

# The trust gate's action names for an engine command (as the UI executor's GATE_KINDS)
GATE_KINDS = {CommandKind.CLICK: ("click",), CommandKind.CLICK_AT: ("click",), CommandKind.TYPE: ("set_value",),
              CommandKind.SELECT: ("set_value",), CommandKind.OPEN_APP: ("open_app",),
              CommandKind.KEY: ("key",)}


def _where(obs: Optional[Observation]) -> str:
    w = str(getattr(obs, "where", "") or "").strip()
    if w.lower().startswith(("http://", "https://")):
        return (urlsplit(w).hostname or "").lower().removeprefix("www.")
    return " ".join(w.lower().split())


def label_of(cmd: Command, ctl: Optional[Control]) -> str:
    if cmd.kind == CommandKind.OPEN_APP:
        return cmd.app or ""
    if cmd.kind == CommandKind.OPEN_URL:
        return (urlsplit(cmd.url if "://" in cmd.url else f"https://{cmd.url}").hostname or "").removeprefix("www.")
    if cmd.kind == CommandKind.KEY:
        return f"{cmd.key} on {ctl.name}" if ctl is not None and ctl.name else ""
    if cmd.kind == CommandKind.CLICK_AT:
        return cmd.text or ""
    return (ctl.name if ctl is not None else "") or ""


def key_of(cmd: Command, ctl: Optional[Control], obs: Optional[Observation]) -> str:
    """What the yes was for: the action, its target's name and the site or app it was on. Empty: never kept."""
    label = " ".join(label_of(cmd, ctl).split()).casefold()
    if not label:
        return ""
    where = "" if cmd.kind in (CommandKind.OPEN_APP, CommandKind.OPEN_URL) else _where(obs)
    return f"{cmd.kind.value}|{label}|{where}"


class Approvals:
    """The task's answers, shared by every check. `task` is the task record (its scope reaches the trust gate)."""

    def __init__(self, task=None) -> None:
        self.task = task
        self._yes: set[str] = set()

    def has(self, cmd: Command, ctl: Optional[Control], obs: Optional[Observation]) -> bool:
        k = key_of(cmd, ctl, obs)
        return bool(k) and k in self._yes

    def grant(self, cmd: Command, ctl: Optional[Control], obs: Optional[Observation]) -> None:
        """The user said yes to this action on the engine's card."""
        k = key_of(cmd, ctl, obs)
        if not k:
            return
        self._yes.add(k)
        widen = getattr(self.task, "widen_scope", None)
        label = label_of(cmd, ctl)
        if not callable(widen) or not label:
            return
        from .. import scope as gate_scope, tasks as tasks_mod

        for kind in GATE_KINDS.get(cmd.kind, ()):
            on = gate_scope.approved_on(kind, label)
            if on:
                try:
                    widen(tasks_mod.ScopeRule(gate_scope.APPROVED, on), tasks_mod.Approval(kind, label, "user"))
                except Exception:
                    log.exception("approval not kept in the task's scope")
