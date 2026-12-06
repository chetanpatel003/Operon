"""F49: how much a Gemini model may think before answering a screen turn.

Off by default (""): every call is sent as before and the model's own
default applies. A level (none, low, medium or high) is sent as Gemini's
OpenAI-compatible `reasoning_effort`, and only on calls that carry a
screenshot or image. Set by the `screen_thinking` setting, so a live eval
run can compare levels (tests/guide_eval.py --screen-thinking).
"""

from __future__ import annotations

LEVELS = ("none", "low", "medium", "high")


def screen_level() -> str:
    """The setting, or "" when off or not a known level."""
    from .. import settings

    v = str(settings.load().get("screen_thinking") or "").strip().lower()
    return v if v in LEVELS else ""
