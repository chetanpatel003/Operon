"""act(): the one door every action goes through (docs/companion-architecture.md,
sections 1 and 4).

Actions are copy, open_url, handoff, set_value (a replayed skill's auto-type)
and click ("Do it for me"). Drawing and speech are output, not actions: they
stream to the overlay and never come here.

Each action gets a permission tier tag:

    read_only     reads, changes nothing
    reversible    changes something the user can undo
    irreversible  send, submit, pay, delete: can't be taken back

In phase 1 the tiers are tags only: every action passes, and the trace
records its tier. The trust gate (phase 4) is where a tier will confirm or
block; `gate()` is its place.

A click is never done by the backend and never repeated automatically. act()
asks the Rust shell for it over the shell socket (T2, platform/shell.py),
which clicks and answers. When the socket isn't there (nothing was sent), the
overlay carries it instead: an "input" event on the turn's stream; the
overlay runs the Tauri companion_click and reports the result to
POST /api/companion/input_result. The trace records which path was used.
When the answer is anything but "ok", or doesn't come in time, the result is
not "ok" and the caller stops and asks the user.
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from dataclasses import dataclass, field

READ_ONLY, REVERSIBLE, IRREVERSIBLE = "read_only", "reversible", "irreversible"
TIERS = (READ_ONLY, REVERSIBLE, IRREVERSIBLE)


@dataclass(frozen=True)
class Tool:
    """One row of the tool table: its tier, and how it is undone (or why it can't be)."""
    kind: str
    tier: str
    undo: str


# Every tool, in one table (F16). A click or set_value on a control that sends,
# submits, pays or deletes is irreversible (tier_of: the control's role, then its label).
TOOLS: dict[str, Tool] = {t.kind: t for t in (
    Tool("look", READ_ONLY, "nothing to undo: it only reads the screen"),
    Tool("copy", REVERSIBLE, "restore the clipboard as it was"),
    Tool("open_url", REVERSIBLE, "none: it opens a page in a new tab, which the user closes"),
    Tool("handoff", REVERSIBLE, "none here: the background job can be stopped in Oculiz"),
    Tool("set_value", REVERSIBLE, "restore the field's old value"),
    Tool("click", REVERSIBLE, "none: a click can't be taken back, so irreversible ones always ask first"),
)}
KINDS = tuple(k for k in TOOLS if k != "look")  # the actions act() runs

# How long a click waits for the overlay's report before the turn stops and asks.
INPUT_TIMEOUT_S = 10.0

# A control whose name says it sends, submits, pays or deletes.
_IRREVERSIBLE = re.compile(
    r"\b(send|submit|pay|purchase|buy|order|place order|checkout|check out|delete|remove|erase|discard|"
    r"don'?t save|empty trash|confirm|transfer|post|publish|sign|unsubscribe|cancel subscription)\b", re.I)


@dataclass
class Action:
    kind: str                      # one of KINDS
    args: dict = field(default_factory=dict)
    label: str = ""                # the control's name, for a click or set_value (never logged as text)


@dataclass
class Result:
    status: str                    # ok, failed, timeout, unknown, cancelled
    detail: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def tier_of(action: Action) -> str:
    if action.kind not in TOOLS:
        raise ValueError(f"not an action: {action.kind}")
    if action.kind in ("click", "set_value"):
        return IRREVERSIBLE if _IRREVERSIBLE.search(action.label or "") else REVERSIBLE
    return TOOLS[action.kind].tier


def gate(action: Action, tier: str) -> bool:
    """The trust gate's place (phase 4). Phase 1: every action passes."""
    return True


class Inputs:
    """Clicks the backend has asked the overlay for, waiting for its report."""

    def __init__(self) -> None:
        self._waiting: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Future]] = {}

    def open(self) -> tuple[str, asyncio.Future]:
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        iid = uuid.uuid4().hex[:12]
        self._waiting[iid] = (loop, fut)
        return iid, fut

    def close(self, iid: str) -> None:
        self._waiting.pop(iid, None)

    def report(self, iid: str, status: str, detail: dict | None = None) -> bool:
        """The overlay's report for one input. False when nothing is waiting
        for it (already timed out, stopped, or never asked)."""
        entry = self._waiting.pop(iid, None)
        if entry is None:
            return False
        loop, fut = entry
        status = status if status in ("ok", "failed") else "unknown"

        def settle() -> None:
            if not fut.done():
                fut.set_result(Result(status, dict(detail or {})))

        loop.call_soon_threadsafe(settle)
        return True


INPUTS = Inputs()


NOT_HERE = "I can't do that from here."
NOT_IN_LOOK = "I can only look and point here. Ask me to copy or open it and I'll do that."


async def act(turn, host, action: Action, profile: str | None = None) -> Result:
    """Run one action for `profile` (the profile or shortcut acting). Records
    it in the trace with its tier. A tool not in that profile's list is
    refused (F16): traced, and the user told in one line."""
    from . import profiles

    tier = tier_of(action)
    who = profile or getattr(turn, "profile", "") or ""
    if action.kind not in profiles.tools_of(who):
        turn.tr.step(action.kind, action.args, "refused:not_in_profile", tier=tier)
        turn.emit({"type": "notice", "message": NOT_IN_LOOK if who == "look" else NOT_HERE})
        return Result("refused", {"profile": who})
    if not gate(action, tier):  # never in phase 1
        turn.tr.step(action.kind, action.args, "blocked", tier=tier)
        return Result("blocked")
    if action.kind == "copy":
        ok = await asyncio.to_thread(host.set_clipboard, action.args["text"])
        turn.emit({"type": "notice", "message": "Copied to your clipboard" if ok else "Couldn't copy that"})
        res = Result("ok" if ok else "failed")
        turn.tr.step("copy", action.args, "copied" if ok else "failed", tier=tier)
    elif action.kind == "open_url":
        await asyncio.to_thread(host.open_url, action.args["url"])
        turn.emit({"type": "notice", "message": "Opened in your browser"})
        res = Result("ok")
        turn.tr.step("open_url", action.args, "opened", tier=tier)
    elif action.kind == "handoff":
        try:
            job = await host.start_job(action.args["task"], action.args.get("title") or "")
            turn.emit({"type": "handoff", "job": job["id"], "title": job["title"]})
            res = Result("ok", {"job": job["id"]})
            turn.tr.step("handoff", action.args, f"job:{job['id']}", tier=tier)
        except Exception as e:  # agents unavailable (no key, etc.)
            turn.emit({"type": "notice", "message": f"Couldn't start that job: {e}"})
            res = Result("failed")
            turn.tr.step("handoff", action.args, "failed", tier=tier)
    elif action.kind == "set_value":
        a = action.args
        ok = await asyncio.to_thread(host.set_value_at, a["x"], a["y"], a.get("value", ""))
        res = Result("ok" if ok else "failed")
        turn.tr.step("set_value", a, "typed" if ok else "failed", tier=tier)
    elif action.kind == "click":
        res = await _click(turn, host, action)
        turn.tr.step("click", {"x": action.args["x"], "y": action.args["y"]}, res.status, tier=tier,
                     path=res.detail.get("path", ""))
    else:
        raise ValueError(action.kind)
    return res


async def _click(turn, host, action: Action) -> Result:
    """The shell clicks (socket); without the socket, the overlay. Once, never again."""
    from .platform.base import NoShell

    try:
        ok = await asyncio.to_thread(host.input, "click", x=action.args["x"], y=action.args["y"])
        return Result("ok" if ok else "failed", {"path": "socket"})
    except NoShell:
        pass  # nothing was sent: the overlay carries it
    res = await _click_by_overlay(turn, action)
    res.detail["path"] = "overlay"
    return res


async def _click_by_overlay(turn, action: Action) -> Result:
    """Ask the overlay to click, then wait for its report: once, never again."""
    iid, fut = INPUTS.open()
    try:
        turn.emit({"type": "input", "id": iid, "action": "click", "x": action.args["x"], "y": action.args["y"]})
        deadline = time.monotonic() + INPUT_TIMEOUT_S
        while not fut.done():
            if turn.cancel.is_set():
                return Result("cancelled")  # Esc / Stop: the user ended it
            left = deadline - time.monotonic()
            if left <= 0:
                return Result("timeout")
            await asyncio.wait({fut}, timeout=min(0.1, left))
        return fut.result()
    finally:
        INPUTS.close(iid)
