"""Escalation (phase 5): what happens when a step gets stuck.

Step (a), the check before any retry. After an action, a fresh look at the
screen (within CHECK_WITHIN_S) says whether it took effect:

    done     the expected change appeared: the target changed state, a new
             window, sheet or popover appeared or the front window changed
             (our own action's result, never "unexpected"), the field holds
             the value, or focus moved onto the target
    failed   nothing changed, and the target is still there and enabled
    unsure   anything else: other things changed, the target is gone, an
             alert appeared, or the screen couldn't be read

Only failed may retry. Unsure goes straight to the user and is never
retried, so a click that worked is never repeated.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from .platform import fingerprint

DONE, FAILED, UNSURE = "done", "failed", "unsure"
CHECK_WITHIN_S = 1.5
POLL_AT = (0.2, 0.5, 1.0, 1.5)  # seconds after the action


@dataclass
class Look:
    """One look at the screen, for the check: the controls of the windows the
    step is in, the ids of every window and popup there, the front window,
    and the element with keyboard focus."""
    controls: list[dict] = field(default_factory=list)
    windows: tuple = ()
    front: int = 0
    focused: dict | None = None
    ok: bool = True  # False: the screen couldn't be read


@dataclass
class Check:
    result: str          # done, failed or unsure
    reason: str          # a code: window, sheet, state, value, focus, no_change, other_change, target_gone,
                         # disabled, alert, unreadable
    ms: int = 0


def _sig(c: dict) -> tuple:
    r = c.get("rect") or [0, 0, 0, 0]
    return (c.get("kind", ""), c.get("name", ""), tuple(sorted(c.get("state") or ())), bool(c.get("enabled", True)),
            c.get("value"), tuple(round(v / 4) for v in r), c.get("dialog") or "")


def _hit(fp: dict | None, controls: list[dict]) -> dict | None:
    got = fingerprint.find(fp, controls) if fp else None
    return got[0] if got else None


def _same(a: dict | None, b: dict | None) -> bool:
    if not a or not b:
        return False
    return (a.get("kind"), a.get("name"), [round(v) for v in a.get("rect") or []]) == \
        (b.get("kind"), b.get("name"), [round(v) for v in b.get("rect") or []])


def judge(before: Look, after: Look, fp: dict | None, kind: str, value: str | None = None,
          value_now: str | None = None) -> Check:
    """done, failed or unsure for one action (see the module's notes)."""
    if not after.ok or (before.controls and not after.controls):
        return Check(UNSURE, "unreadable")
    sigs_before = {_sig(c) for c in before.controls}
    new = [c for c in after.controls if _sig(c) not in sigs_before]
    if any(c.get("dialog") == "alert" for c in new):
        return Check(UNSURE, "alert")  # an alert is never our action's result (sensitive.py decides what it is)
    if after.front != before.front or set(after.windows) - set(before.windows):
        return Check(DONE, "window")  # our action opened it
    if any(c.get("dialog") in ("sheet", "dialog", "popover") for c in new):
        return Check(DONE, "sheet")
    hb, ha = _hit(fp, before.controls), _hit(fp, after.controls)
    if kind in ("set_value", "type") and value is not None and value_now is not None and value_now == value:
        return Check(DONE, "value")
    if ha is not None and hb is not None and (
            tuple(sorted(ha.get("state") or ())) != tuple(sorted(hb.get("state") or ()))
            or ha.get("value") != hb.get("value")):
        return Check(DONE, "state")
    if after.focused and not _same(after.focused, before.focused) and ha is not None and _same(after.focused, ha):
        return Check(DONE, "focus")
    if ha is None:
        return Check(UNSURE, "target_gone")
    if not ha.get("enabled", True):
        return Check(UNSURE, "disabled")
    if {_sig(c) for c in after.controls} == sigs_before:
        return Check(FAILED, "no_change")
    return Check(UNSURE, "other_change")


async def check(look, before: Look, fp: dict | None, kind: str, value: str | None = None, read_value=None,
                within: float = CHECK_WITHIN_S, sleep=asyncio.sleep, clock=time.monotonic) -> Check:
    """Look again at POLL_AT until `within` seconds: done as soon as it shows,
    else the last verdict. `look()` returns a fresh Look (blocking: run in a
    thread); `read_value()` the field's value now, for a typed step."""
    t0 = clock()
    last = Check(UNSURE, "unreadable")
    for at in POLL_AT:
        if at > within + 1e-9:
            break
        wait = at - (clock() - t0)
        if wait > 0:
            await sleep(wait)
        try:
            after = await asyncio.to_thread(look)
        except Exception:
            after = Look(ok=False)
        now = None
        if read_value is not None:
            try:
                now = await asyncio.to_thread(read_value)
            except Exception:
                now = None
        last = judge(before, after, fp, kind, value, now)
        if last.result == DONE:
            break
    last.ms = round((clock() - t0) * 1000)
    return last
