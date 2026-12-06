"""F51: what this build offers.

v1 runs on Oculiz AI only. With OWN_AI_KEYS off (every v1 build):
- no provider key (OpenAI, Claude, Gemini, OpenRouter, ...) is read from the
  keychain or used, and none can be saved; Settings hides the key fields;
- only Oculiz AI is "connected": no local Ollama, no Oculiz Pro, so the
  model picker, the router, the companion and background jobs never fall
  back to another AI. When Oculiz AI can't answer, Oculiz says it's busy
  (or the server's daily-limit message);
- keys a user saved before stay where they are, untouched and unused.
The code for other providers stays; turning this on brings it back.
"""

from __future__ import annotations

OWN_AI_KEYS = False

ONLY_TOOL = "oculiz_ai"
BUSY = "Oculiz AI is busy; try again in a bit."
V1_SWITCH = "This version of Oculiz uses Oculiz AI for everything, so there's nothing to switch to."


def own_keys() -> bool:
    return OWN_AI_KEYS


def busy_message(msg: str) -> str:
    """What to say when Oculiz AI couldn't answer (v1 has nothing to fall
    back to): the server's own words for a daily limit or a sign-in problem,
    otherwise "busy"."""
    import re

    low = (msg or "").lower()
    if any(k in low for k in ("daily", "today", "tomorrow", "allowance", "sign in", "signed out", "credits")):
        clean = re.sub(r"^.*?error code:\s*\d+\s*-\s*", "", msg, flags=re.I | re.S).strip()
        clean = re.sub(r"^oculiz_ai error:\s*", "", clean, flags=re.I).strip()
        clean = re.sub(r"^\{.*?['\"]message['\"]:\s*['\"]([^'\"]+).*$", r"\1", clean, flags=re.S)
        return clean[:300] or BUSY
    return BUSY


def tool_allowed(tool: str) -> bool:
    """May this AI answer anything in this build?"""
    return OWN_AI_KEYS or tool == ONLY_TOOL
