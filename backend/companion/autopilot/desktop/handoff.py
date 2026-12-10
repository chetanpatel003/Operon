"""A step the desktop driver couldn't do, handed to Guide (docs/companion-architecture.md, section 7, step 2).

The escalation ladder (escalate.run_step) already tried every way it may. When every way that ran changed nothing
(failed), the step goes to the user as Guide would: the control is ringed on screen with Guide's own line
(loop.HANDOFF_STEP, "I couldn't do this one. Click here and I'll carry on."), and the hand-off is recorded as
Guide's are (escalate.record: a task step entry and the trace's escalation list, codes only). The driver answers
errors.HANDED_TO_GUIDE; the loop (UIX-A) waits for the user and carries on.

The ring's box is the control's, converted for the overlay the way Guide's targets are (Platform.to_overlay:
physical pixels on Windows).
"""

from __future__ import annotations

from ... import escalate, platform
from ...loop import HANDOFF_STEP
from .. import errors


def overlay_rect(rect) -> list:
    try:
        return list(platform.get().to_overlay({"type": "target", "screen": list(rect)}).get("screen") or rect)
    except Exception:
        return list(rect)


def to_guide(driver, raw: dict, reason: str) -> str:
    """Ring `raw` (a platform control of the driven window) for the user; returns the reason code."""
    screen = overlay_rect(raw.get("rect") or [0, 0, 0, 0])
    label = str(raw.get("name") or "")
    bar = getattr(driver, "bar", None)
    if bar is not None and bar.id:
        bar.handoff(screen, label, HANDOFF_STEP)
    else:
        driver.turn.emit({"type": "driving", "state": "handoff", "id": "", "screen": screen, "label": label[:80],
                          "text": HANDOFF_STEP})
    escalate.record(driver.turn, driver.host, "handoff", reason, "screen")
    return errors.HANDED_TO_GUIDE
