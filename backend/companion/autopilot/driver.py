"""The Driver protocol: the one way the executor touches a page or an app (docs/ui-executor-design.md, "Driver").

A Driver is mechanics only. It never decides whether a command may run: Check (UIX-A) and the trust gate do, before
act() is called. It still refuses what no check may allow (defence in depth): a ref that isn't on the screen, and
typing into a secure field. Every Driver passes tests/ui_driver_contract.py.

    lane                 Lane.WEB or Lane.DESKTOP
    observe()            the screen now: a numbered control list (no hidden controls) and its text
    act(command)         carry out one command of types.DRIVER_KINDS; never raises for a refusal, it returns
                         ActResult(ok=False, reason=<errors code>)
    find(fingerprint)    the control matching a fingerprint on a fresh look, or None (platform/fingerprint.py
                         rules: role, name and tree path, never a pixel position)
    pause_requested()    the user is using the window (moved the mouse or typed in it) and hasn't let go yet;
                         the loop waits and acts on nothing meanwhile
    stop_requested()     Esc, the driving bar's Stop, or "stop"
    close()              let go of the window or browser; calling it again does nothing

H0 (Chetan, 15 December 2026): when the window's tree gives no usable control, observe() may carry a screenshot
(Observation.image: types.Screenshot, with its size and its scale to logical points). act(click_at x,y "label") clicks that
point in logical points; a Driver refuses it (ActResult reason) outside the app in front or the image (off_window), on a
secure field (secure_field) or on a sensitive region (sensitive_region), and when what is really at the point has a name
that disagrees with the label and is one that sends, pays or deletes (no_such_control: 19 Dec, any other name only
helps, the picture decides); Check judges the label (and
what is at the point, where the observation shows it) like any click, and Verify checks it like any click. A point
comes from this turn's screenshot only and is never saved. A Driver that can't do it says not_supported.

observe, act, find and close are async (the companion runs on asyncio, and a browser driver awaits its page);
pause_requested and stop_requested are cheap flag reads and are not.
"""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

from .types import ActResult, Command, Control, Lane, Observation


@runtime_checkable
class Driver(Protocol):
    lane: Lane

    async def observe(self) -> Observation: ...

    async def act(self, command: Command) -> ActResult: ...

    async def find(self, fingerprint: dict) -> Optional[Control]: ...

    def pause_requested(self) -> bool: ...

    def stop_requested(self) -> bool: ...

    async def close(self) -> None: ...
