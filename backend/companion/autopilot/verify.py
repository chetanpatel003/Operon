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

F120's rule reads `expected_change` only ("none": nothing to see, so nothing is checked).

Per-action checks (F228, UIX-Z), the executor's own, read from the Observations (Guide's check is unchanged):

    type     the field is read back (found by ref, else by fingerprint): the typed text -> done; its old value -> failed;
             anything else (another value, gone, secure: never read) -> unsure
    key      a key on no control (the model's own): focus moved or another page/window -> done; nothing changed at all ->
             failed; anything else -> unsure. A key meant for a control (the loop's Enter on a focused button) keeps
             F120's rule with that control.
    scroll   a control moved or the list of controls changed -> done; positions known and nothing moved -> failed;
             no positions -> unsure

F244 (UIX-R): a click whose control is gone from the fresh look, on the same address and window, where F120 can't
tell ("target gone"): done when the page changed in a way tied to the click (another control under the control's own
parent went or came, or a new heading, dialog or list appeared, or a new title); otherwise still can't tell. Only the
control vanishing, only the page's text changing, or a change in another region is never done (an irreversible click
whose control merely vanished stays can't tell, so the loop stops with verify_unknown).

F226: after a "done", a plan step's `match` (a title or a name that shows the change) must be on the screen, and its
`name` must be the control acted on; otherwise "unsure". A command with no `expect` is checked as before."""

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


def _norm(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def _ident(c: Optional[Control]):
    if c is None:
        return None
    fp = c.fingerprint or {}
    return (c.role, c.name, tuple(fp.get("path") or ()))


def _focused(obs: Observation) -> Optional[Control]:
    return next((c for c in obs.controls if "focused" in c.state), None)


def _place(obs: Observation) -> tuple:
    return (obs.window_id, obs.where, obs.title)


def _same_look(a: Observation, b: Observation) -> bool:
    def rows(o):
        return sorted((c.role, c.name, c.value or "", tuple(sorted(c.state)), tuple(c.box or ())) for c in o.controls)
    return _place(a) == _place(b) and a.data_text == b.data_text and rows(a) == rows(b)


def _found_again(after: Observation, target: Control) -> Optional[Control]:
    """The target in the later look: the same ref if it is still the same control, else its fingerprint, else the one
    control with its role and name. Never a position."""
    c = after.control(target.ref)
    if c is not None and c.role == target.role and c.name == target.name:
        return c
    want = _ident(target)
    hits = [c for c in after.controls if _ident(c) == want]
    if len(hits) == 1:
        return hits[0]
    hits = [c for c in after.controls if c.role == target.role and c.name == target.name]
    return hits[0] if len(hits) == 1 else None


_FIELD_ROLES = frozenset({"textbox", "searchbox", "textarea", "combobox", "edit"})


def _focused_field(after: Observation, target: Control) -> Optional[Control]:
    """PR C: a field that re-renders as you type (a search box drawing its suggestions) has another ref and path
    after, so it isn't found again. The control holding focus then, when it is an editable field of the same role, on
    the observed page (the observation holds only the page's controls) and not secure, is that field."""
    f = _focused(after)
    if f is None or f.secure or f.role not in _FIELD_ROLES or f.role != target.role:
        return None
    return f


def typed_detail(command: Command, target: Optional[Control], after: Observation) -> str:
    """PR C: why a type step was unsure, as a code for the trace (never a value): not_found_again, value_none,
    differs; "" when the value reads back as typed."""
    if target is None or target.secure:
        return "value_none"
    now = _found_again(after, target)
    if now is None:
        return "not_found_again"
    if now.secure or now.value is None:
        return "value_none"
    return "" if now.value.strip() == (command.text or "").strip() else "differs"


def _typed(command: Command, target: Optional[Control], after: Observation) -> str:
    if target is None or target.secure:
        return "unsure"  # a secure field's value is never read
    now = _found_again(after, target) or _focused_field(after, target)
    if now is None or now.secure or now.value is None:
        return "unsure"
    if now.value.strip() == (command.text or "").strip():
        return "done"
    if now.value == (target.value or ""):
        return "failed"
    return "unsure"


def _key_moved(before: Observation, after: Observation) -> str:
    if _place(before) != _place(after):
        return "done"
    fb, fa = _focused(before), _focused(after)
    if (fb is not None or fa is not None) and _ident(fb) != _ident(fa):
        return "done"
    return "failed" if _same_look(before, after) else "unsure"


def _scrolled(before: Observation, after: Observation) -> str:
    if _place(before) != _place(after):
        return "unsure"  # a scroll doesn't go to another page: something else happened
    b = {_ident(c): c.box for c in before.controls}
    a = {_ident(c): c.box for c in after.controls}
    if set(a) != set(b):
        return "done"
    shared = [k for k in a if a[k] is not None and b.get(k) is not None]
    if any(tuple(a[k]) != tuple(b[k]) for k in shared):
        return "done"
    return "failed" if shared else "unsure"


def _matches(command: Command, target: Optional[Control], after: Observation) -> str:
    """F226: the plan step's name is the control acted on, and its match shows on the screen after."""
    exp = command.expect
    if exp is None:
        return "done"
    name = _norm(getattr(exp, "name", "") or "")
    if name and (target is None or _norm(target.name) != name):
        return "unsure"
    match = _norm(getattr(exp, "match", "") or "")
    if match:
        seen = _norm(" ".join([after.title, after.where, after.data_text, *(c.name for c in after.controls)]))
        if match not in seen:
            return "unsure"
    return "done"


async def check(command: Command, before: Observation, after: Observation, result: ActResult, *,
                target: Optional[Control] = None,
                look_again: Optional[Callable[[], Awaitable[Observation]]] = None) -> str:
    """"done" (the change the action should make is seen), "failed" (nothing changed) or "unsure" (anything else)
    for one action: the per-action checks (F228) where there is one, else F120's rule; then the plan step's match
    and name (F226)."""
    named_target = target is not None
    if target is None and command.ref is not None:
        target = before.control(command.ref)
    if command.kind == CommandKind.TYPE:
        out = _typed(command, target, after)
    elif command.kind == CommandKind.KEY and not named_target:
        out = _key_moved(before, after)
    elif command.kind == CommandKind.SCROLL:
        out = _scrolled(before, after)
    else:
        out = await _f120(command, before, after, target, look_again)
        if out == "unsure" and command.kind == CommandKind.CLICK and target is not None:
            out = _vanished(before, after, target)  # F244
    return _matches(command, target, after) if out == "done" else out


# F244: what a click may bring up on the same address (a new control with one of these roles)
_NEW_ROLES = frozenset({"heading", "dialog", "alertdialog", "alert", "list", "listbox", "table", "grid", "tabpanel"})


def _parent(c: Control) -> tuple:
    path = tuple((c.fingerprint or {}).get("path") or ())
    return path[:-1]


def _vanished(before: Observation, after: Observation, target: Control) -> str:
    """F244: "done" when the clicked control is gone on the same address and window AND the page changed in a way
    tied to the click: its own region changed (another control under the same parent went or came), or a new heading,
    dialog or list appeared (a new control with that role, or a new title). Anything else: "unsure"."""
    if (before.window_id, before.where) != (after.window_id, after.where):
        return "unsure"  # another page or window: F120's own rule decides
    if _found_again(after, target) is not None:
        return "unsure"  # still there: not this rule
    was = {_ident(c) for c in before.controls}
    new = [c for c in after.controls if _ident(c) not in was]
    if any(c.role in _NEW_ROLES for c in new) or (after.title and after.title != before.title):
        return "done"
    parent = _parent(target)
    if parent:
        mine = _ident(target)
        sib_before = {_ident(c) for c in before.controls if _parent(c) == parent and _ident(c) != mine}
        sib_after = {_ident(c) for c in after.controls if _parent(c) == parent}
        if sib_before != sib_after:
            return "done"
    return "unsure"


async def _f120(command: Command, before: Observation, after: Observation, target: Optional[Control],
                look_again: Optional[Callable[[], Awaitable[Observation]]]) -> str:
    """F120's own rule, read strictly (F225)."""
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
