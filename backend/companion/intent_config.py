"""Intent-first routing's settings (Part C), read from settings.json at each turn.

Only settings.json changes them (the Settings window, or a person editing the file): no words, model output, page or
file can, as with `autopilot_enabled`. Unknown or missing values fall back to the defaults below.

| key                    | values (default first)              |
|------------------------|-------------------------------------|
| router_mode            | intent, rules                       |  Chetan, 12 Dec 2026: "keep intent live"
| screen_at_task_start   | false, true                         |  pending decision 1
| screen_policy          | proposed, start, every, never       |  internal, for experiments
| intent_image           | full, small                         |  pending decision 2 (small: longest side 768 px)
| intent_answers         | true, false                         |  the intent call speaks a plain answer itself
| resolver_unsure        | capture, label                      |  pending decision 3
| autopilot_off_mode     | files, line                         |  Part A (settings.autopilot_off_mode)
"""

from __future__ import annotations

CHOICES: dict[str, tuple] = {
    "router_mode": ("intent", "rules"),
    "screen_at_task_start": (False, True),
    "screen_policy": ("proposed", "start", "every", "never"),
    "intent_image": ("full", "small"),
    "intent_answers": (True, False),
    "resolver_unsure": ("capture", "label"),
}
SMALL_EDGE = 768

# The suite pins this to "rules" (tests/conftest.py) so tests written for the rules router keep testing it; tests of
# intent mode opt in with @pytest.mark.intent_mode.
_DEFAULT_ROUTER_MODE = "intent"


def get(key: str):
    choices = CHOICES[key]
    default = _DEFAULT_ROUTER_MODE if key == "router_mode" else choices[0]
    try:
        from .. import settings

        v = settings.load().get(key, default)
    except Exception:
        return default
    return v if v in choices and type(v) is type(choices[0]) else default


def router_mode() -> str:
    return get("router_mode")


def intent_on() -> bool:
    return router_mode() == "intent"
