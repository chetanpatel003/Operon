"""Control names that always ask first, whatever any model says (the engine's safety floor).

This is a safety floor, not intent routing: it never decides what the user wants, only that a press on a control whose
own name says it sends, deletes, pays or submits waits for the user's yes. A name that backs out (Cancel, No, Close)
is never risky by itself.
"""

from __future__ import annotations

import re

from ...same_name import both, either

# Stems, matched at a word start (so "Sender" and "Payments" count, "Display" doesn't).
_STEMS = (
    "send", "delete", "remove", "erase", "trash", "recycle bin", "discard", "destroy", "wipe",
    "pay", "purchase", "buy", "checkout", "check out", "order", "subscribe", "donate", "transfer", "withdraw",
    "submit", "publish", "post", "share", "confirm", "place order", "book now", "sign out", "log out",
    "uninstall", "reset", "format", "unsubscribe", "cancel subscription", "close account",
)
_RISKY = re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(s) for s in _STEMS) + r")", re.IGNORECASE)
_BACKS_OUT = re.compile(r"^\s*(?:cancel|no|not now|close|back|dismiss|keep|don'?t\s+\w+|never\s?mind)\s*$",
                        re.IGNORECASE)


def backs_out(name: str) -> bool:
    """The whole name says it only backs out ("Cancel", "Close", "Not now"), however its invisible marks are read."""
    return both(lambda n: bool(_BACKS_OUT.match(n)), name or "")


def risky_name(name: str) -> bool:
    return bool(which(name))


def which(name: str) -> str:
    """The risky stem found in a name ("" when none), for the trace's rule."""
    return either(_which, name)  # "Del\u200bete" is Delete, and so is "New\u200bdelete"


def _which(name: str) -> str:
    if not name or _BACKS_OUT.match(name):
        return ""
    m = _RISKY.search(name)
    return m.group(0).lower() if m else ""
