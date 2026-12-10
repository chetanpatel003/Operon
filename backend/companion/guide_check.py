"""Phase 6 (c), F24: every Guide step is checked before the walkthrough moves on.

When a step's target is shown, Oculiz keeps one look at the screen (the
"before") and watches for a window opening, the focus moving or the
control's value changing. When the user clicks the target or presses Done,
the next turn judges the step with phase 5's check (`escalate.judge`) on a
fresh look, plus what the watch saw:

* done: the walkthrough moves on, as before;
* failed (nothing on screen changed): the same step is shown again, found
  by fingerprint with no model call, with "That didn't seem to take.";
* unsure: it moves on, as before.

A control that was already selected or checked when it was shown is never
"failed": clicking it changes nothing, and that is fine. "Do it for me"
and a step handed to the user have their own check (escalate.py).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from . import escalate

WATCH_KINDS = ("window_opened", "focus_changed", "value_changed")
# Phase 6 (d): a click off the target, but the step's own control shows the
# result anyway (done another way, e.g. from the keyboard): only these count.
ANOTHER_WAY = ("state", "value", "focus", "dialog_closed")
NOT_TAKEN = "That didn't seem to take."
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="oculiz-step-check")
BEFORE_WAIT_S = 3.0


class StepCheck:
    def __init__(self, before, was_done: bool) -> None:
        self.before = before          # a Future of escalate.Look
        self.was_done = was_done      # the control was already selected or checked
        self.seen: list[str] = []     # watch events (kinds only)
        self.stop = None


def start(g, host, prep, ctl: dict | None) -> None:
    """A target was shown: keep a look and watch the step's control."""
    stop(g)
    state = set((ctl or {}).get("state") or [])
    c = StepCheck(_POOL.submit(host.look, prep), bool(state & {"selected", "checked"}))
    try:
        c.stop = host.watch(WATCH_KINDS, lambda e: c.seen.append(str(e.get("kind") or "")), ctl)
    except Exception:
        c.stop = None
    g.step_check = c


def stop(g) -> None:
    c = getattr(g, "step_check", None) if g is not None else None
    if c is not None and c.stop is not None:
        try:
            c.stop()
        except Exception:
            pass
        c.stop = None


def ready(g) -> None:
    """Blocking: the before-look has been taken (called before the turn ends)."""
    c = getattr(g, "step_check", None)
    if c is not None:
        try:
            c.before.result(timeout=BEFORE_WAIT_S)
        except Exception:
            pass


def verdict(g, host, prep, clicked: dict | None, keep: bool = False) -> escalate.Check | None:
    """Blocking: done, failed or unsure for the step just acted on, or None
    when there's nothing to check (no target, a scroll, the user away). For
    a click off the target: done only when the step's own control shows it
    was done another way (ANOTHER_WAY), else None."""
    c = getattr(g, "step_check", None)
    if clicked is not None and clicked.get("away"):
        return None  # still on this step: keep the look and the watch
    if not keep:  # F120: keep=True leaves the watch and the look, so the check can run twice
        stop(g)
        g.step_check = None
    if c is None or g.target_fp is None or g.handed_step is not None:
        return None
    if clicked is not None and clicked.get("scrolled"):
        return None
    off = clicked is not None and not clicked.get("on_target")
    try:
        before = c.before.result(timeout=BEFORE_WAIT_S)
    except Exception:
        return None
    if before is None or not before.ok:
        return None
    for kind in ("window_opened", "value_changed"):
        if kind in c.seen and not off:
            return escalate.Check(escalate.DONE, f"watch:{kind}")
    after = host.look(prep)
    res = escalate.judge(before, after, g.target_fp, "click")
    if off:
        return res if res.result == escalate.DONE and res.reason in ANOTHER_WAY else None
    if res.result == escalate.FAILED and c.was_done:
        return escalate.Check(escalate.UNSURE, "already_selected")
    return res
