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

One yes per purpose (the user, 20 Dec 2026: "once I ask it to send something to someone, it should ask a confirmation
once, and once I confirm, voila"). Live, "send the screenshot to Chetan on WhatsApp" asked about "Attach", then about
the same Attach clicked by its point ("Attach paperclip"), then about "Send 1 selected": the yes was kept for one control
by its exact name and way of clicking. Two purposes are now kept for the place they were given in, this task only:

- SEND: a yes to a Send press in an app or on a site covers the other Send presses there in this task (the button
  again after a missed click, "Send 1 selected", the same button clicked by its point). Never pay, delete or submit.
- UPLOAD: a yes to attaching a file in a place covers attaching there again (Attach, then the same by its point).

A click and a click on a point (click_at) at the same name are one action. Paying, deleting, posting and submitting
are still asked about control by control.
"""

from __future__ import annotations

import logging
import re
from typing import Optional
from urllib.parse import urlsplit

from ...same_name import readings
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
    """What the yes was for: the action, its target's name and the site or app it was on. Empty: never kept.
    A click on a point (click_at) and a click on a control are the same action."""
    label = " ".join(label_of(cmd, ctl).split()).casefold()
    if not label:
        return ""
    where = "" if cmd.kind in (CommandKind.OPEN_APP, CommandKind.OPEN_URL) else _where(obs)
    kind = CommandKind.CLICK.value if cmd.kind == CommandKind.CLICK_AT else cmd.kind.value
    return f"{kind}|{label}|{where}"


SEND, UPLOAD = "send", "upload"
_SEND_NAME = re.compile(r"^\W*send\b", re.I)  # "Send", "Send 1 selected", "Send message", "Send now"
_NOT_JUST_SEND = re.compile(r"\b(?:pay|payment|money|purchase|buy|order|delete|remove|invite|request|transfer)\b", re.I)
_UPLOAD_NAME = re.compile(r"^\W*(?:attach|upload|add (?:a )?file|choose file|browse files)\b", re.I)


def purpose_of(cmd: Command, ctl: Optional[Control], rule: str = "") -> str:
    """SEND, UPLOAD or "" for an action the user may be asked about: what a yes to it is a yes TO."""
    if cmd.kind not in (CommandKind.CLICK, CommandKind.CLICK_AT, CommandKind.KEY):
        return ""
    if cmd.kind == CommandKind.KEY:
        return SEND if rule == "risky_name:send" else ""
    got = {_label_purpose(" ".join(n.split()), rule) for n in readings(label_of(cmd, ctl))}
    return got.pop() if len(got) == 1 else ""  # a yes reaches further only when every reading is the same act


def _label_purpose(label: str, rule: str) -> str:
    if _SEND_NAME.match(label) and not _NOT_JUST_SEND.search(label):
        return SEND
    if rule == "check:upload" or _UPLOAD_NAME.match(label):
        return UPLOAD
    return ""


def purpose_key(cmd: Command, ctl: Optional[Control], obs: Optional[Observation], rule: str = "") -> str:
    p = purpose_of(cmd, ctl, rule)
    where = _where(obs)
    return f"purpose|{p}|{where}" if p and where else ""


class Approvals:
    """The task's answers, shared by every check. `task` is the task record (its scope reaches the trust gate)."""

    def __init__(self, task=None) -> None:
        self.task = task
        self._yes: set[str] = set()

    def has(self, cmd: Command, ctl: Optional[Control], obs: Optional[Observation], rule: str = "") -> bool:
        k, pk = key_of(cmd, ctl, obs), purpose_key(cmd, ctl, obs, rule)
        return bool(k and k in self._yes) or bool(pk and pk in self._yes)

    def spend(self, cmd: Command, ctl: Optional[Control], obs: Optional[Observation], rule: str = "") -> None:
        """A yes to a commit (send, submit, order, pay) is for that one press: once it has gone, pressing it again
        asks again. Live, 23 Dec round 4: "Submit order" was pressed three times on one yes."""
        self._yes.discard(key_of(cmd, ctl, obs))
        self._yes.discard(purpose_key(cmd, ctl, obs, rule))

    def grant(self, cmd: Command, ctl: Optional[Control], obs: Optional[Observation], rule: str = "") -> None:
        """The user said yes to this action on the engine's card (and so to its purpose here: SEND, UPLOAD)."""
        k = key_of(cmd, ctl, obs)
        pk = purpose_key(cmd, ctl, obs, rule)
        if pk:
            self._yes.add(pk)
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
