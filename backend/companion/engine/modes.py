"""The engine's three modes, and which one a request really gets.

    dry_run     plans on the real screen and shows the plan; acts on nothing. The default, always.
    background  acts through Accessibility (press, set value, keys to the app in front); the pointer never moves, so
                a command that needs it (click_at) is refused.
    drive       the real mouse and keyboard (click_at too), through the same act() and gate.
    guide       (Freefall parity) shows the user each step on the real screen (a ring, a pointer, ink) and says it;
                acts on nothing, so it needs no consent row. It watches the screen and shows the next step after the
                user has done this one.

A fresh profile can only dry-run. An acting mode needs BOTH its consent switch (a click on its own Settings row:
settings_only route, never words, a model, a page or a file) and the chosen mode set to it. The keys are deliberately
not in settings._DEFAULTS, so the generic save drops them.
"""

from __future__ import annotations

from enum import Enum

from ... import settings


class Mode(str, Enum):
    DRY_RUN = "dry_run"
    BACKGROUND = "background"
    DRIVE = "drive"
    GUIDE = "guide"


MODE_KEY = "engine_mode"
CONSENT_KEYS = {Mode.BACKGROUND: "engine_background_allowed", Mode.DRIVE: "engine_drive_allowed"}
DEFAULT = Mode.DRY_RUN


def consented(mode: Mode) -> bool:
    if mode in (Mode.DRY_RUN, Mode.GUIDE):
        return True
    return settings.load().get(CONSENT_KEYS[mode]) is True


def chosen() -> Mode:
    try:
        return Mode(settings.load().get(MODE_KEY) or DEFAULT.value)
    except ValueError:
        return DEFAULT


def effective(requested: "Mode | str | None" = None) -> Mode:
    """The mode a task runs in: the requested (or chosen) mode when its consent row is on; otherwise dry-run."""
    try:
        m = Mode(requested) if requested is not None else chosen()
    except ValueError:
        return DEFAULT
    return m if consented(m) else DEFAULT


def acts(mode: Mode) -> bool:
    return mode in (Mode.BACKGROUND, Mode.DRIVE)


def set_consent(mode: "Mode | str", on: bool) -> bool:
    """Settings row only (its route checks the Settings window's key). Turning consent off also drops the chosen mode
    back to dry-run when it was that mode."""
    m = Mode(mode)
    if m in (Mode.DRY_RUN, Mode.GUIDE):
        return True
    data = {CONSENT_KEYS[m]: bool(on)}
    if not on and chosen() == m:
        data[MODE_KEY] = DEFAULT.value
    settings.save_raw(data)
    return consented(m) is bool(on)


def set_mode(mode: "Mode | str") -> Mode:
    """Choose a mode (Settings only). An acting mode without its consent stays chosen-but-inactive: effective() still
    gives dry-run."""
    m = Mode(mode)
    settings.save_raw({MODE_KEY: m.value})
    return effective()


def listing() -> dict:
    return {"chosen": chosen().value, "effective": effective().value,
            "consent": {m.value: consented(m) for m in (Mode.BACKGROUND, Mode.DRIVE)}}
