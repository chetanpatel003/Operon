"""A step that was refused: what was in the way, said to the planner and, when nothing else works, to the user; and
whether the same step may be tried once more.

Bug 149 (live, 25 Dec, eng-80224fd72b): typing into a listed box was refused, the planner was told the box was "outside
the window or the window isn't in front" (it was neither: something was over it) with no picture, and wrote the same line
on five looks. Then: "I couldn't find a way to do that, so I stopped." """

from __future__ import annotations

from typing import Optional

from ..autopilot import errors
from ..autopilot.types import Command, CommandKind, Control
from .frames import FrameGate

# Refused with nothing done, for something the screen shows: on the same screen the same step is refused again. (A page
# still loading, or a step that ran and changed nothing, may go differently the next time.)
SAME_AGAIN = frozenset({errors.OFF_WINDOW, errors.CONTROL_DISABLED, errors.NOT_SUPPORTED,
                        errors.SENSITIVE_REGION})
MAX_REPEATS = 2  # the same refused step written again this often: there is no other way the planner can find


class Screen:
    """The screen a step was refused on."""

    def __init__(self, obs, names: list) -> None:
        self.is_ = (obs.where or "", obs.title or "", tuple(names))
        self.image = obs.image
        self.gate = FrameGate()
        if obs.image is not None:
            self.gate.pick(obs.image)

    def same(self, obs, names: list) -> bool:
        if self.is_ != (obs.where or "", obs.title or "", tuple(names)) or (obs.image is None) != (self.image is None):
            return False
        return obs.image is None or not self.gate.changed(obs.image)


def is_over(driver, cmd: Command) -> bool:
    """A listed control that is inside the task's window, with that window in front, and still couldn't be reached:
    something the list doesn't name is over it."""
    raw = (getattr(driver, "_raw", None) or {}).get(cmd.ref) or (getattr(driver, "_seen", None) or {}).get(cmd.ref) or {}
    window = getattr(getattr(driver, "scope", None), "window", None) or {}
    front = getattr(driver, "_app_in_front", None)
    if cmd.ref is None or not raw.get("rect") or not window.get("rect") or not callable(front):
        return False
    (x, y, w, h), (wx, wy, ww, wh) = raw["rect"], window["rect"]
    try:
        return wx <= x + w / 2 < wx + ww and wy <= y + h / 2 < wy + wh and bool(front(int(window.get("pid") or 0)))
    except Exception:
        return False


OVER = "it is in the window, but something the list doesn't name is over it there, so nothing was done. "


def keyboard_there(cmd: Command, ctl: Optional[Control]) -> str:
    if cmd.kind == CommandKind.TYPE and ctl is not None and "focused" in (ctl.state or ()):
        return 'The list shows the keyboard already in that box: type "text" with no @ number writes where it is. '
    return ""


_USERS = {"sign_in": "a sign-in", "code": "a one-time code", "payment": "payment details",
          "captcha": "a check that the user is a person",
          "dialog": "a message or sheet that no step of this task opened"}


def users_own(kind: str) -> str:
    """The planner's note for a place Oculiz leaves to the user (sensitive.py's kind)."""
    return (f"{_USERS.get(kind, 'something private')} is on this screen, and that is the user's: nothing was done, "
            'and no key or another way is right either. Write yours "what to do" for it, then go on from there. ')


def for_user(what: str, reason: str, there: str, over: bool, app: str) -> str:
    """The last line, when every try was refused: which step, and what was in the way."""
    step = what.split(" (")[0].strip()[:80]
    step = step[:1].lower() + step[1:]
    app = " ".join(app.split())[:40] or "the app"
    if there or over:
        way = f'"{there[:60]}" is over it' if there else "something is over it"
        return f'I couldn\'t {step}: {way} in {app}. Move or close it, then say "continue".'
    why = {errors.OFF_WINDOW: f"I can't reach that place in {app}'s window",
           errors.CONTROL_DISABLED: "it's greyed out", errors.NOT_SUPPORTED: f"{app} doesn't let me do that",
           errors.NO_SUCH_CONTROL: "it isn't on the screen any more",
           errors.NOTHING_CHANGED: "I tried and nothing happened"}.get(reason)
    if why is None:
        why = errors.LINES.get(reason, "I tried and it didn't work").split(", so ")[0].rstrip(".")
        why = why[:1].lower() + why[1:] if why[:2] != "I " else why
    return f"I couldn't {step}: {why}. So I've stopped there."
