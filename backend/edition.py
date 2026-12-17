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

Jarvis build (engine/freefall-parity, the user's strategy decision 3, "bring your keys", and their 17 December
instruction that it is not switched off): OWN_AI_KEYS is on. Oculiz AI stays the default and the fallback (brain.pick
puts it first; background jobs use it when no own key runs tools); a key the user connects is used when they pick
it (orb menu, Settings, or saying "use Claude"). With the flag off, the Settings → Engine row (settings_only route)
turns it on for one computer; the key is not in settings._DEFAULTS, so the generic save drops it.
"""

from __future__ import annotations

OWN_AI_KEYS = True
OWN_KEYS_SETTING = "own_ai_keys"

ONLY_TOOL = "oculiz_ai"
BUSY = "Oculiz AI is busy; try again in a bit."
V1_SWITCH = "This version of Oculiz uses Oculiz AI for everything, so there's nothing to switch to."


def own_keys() -> bool:
    if OWN_AI_KEYS:
        return True
    try:
        from . import settings

        return settings.load().get(OWN_KEYS_SETTING) is True
    except Exception:
        return False


def set_own_keys(on: bool) -> bool:
    """Settings → Engine only. Turning it on means the user's own provider may see their screen, so "What leaves your
    computer" must be read again (the engine sends nothing until then)."""
    from . import settings

    data: dict = {OWN_KEYS_SETTING: bool(on)}
    if on:
        data["engine_disclosure_seen"] = 0
    settings.save_raw(data)
    return own_keys() is bool(on) or OWN_AI_KEYS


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
    return own_keys() or tool == ONLY_TOOL


# F74: in v1 a follow-up chip is about the content, never about which AI answers.
_MODEL_CHOICE = None


def offers_a_model_choice(text: str) -> bool:
    """ "Route to the best model", "Try Claude instead", "Which AI is best?": a routing or model choice."""
    import re

    global _MODEL_CHOICE
    if _MODEL_CHOICE is None:
        _MODEL_CHOICE = re.compile(
            r"\b(?:route|routing|reroute|models?|llms?|which\s+ai|another\s+ai|other\s+ais?|best\s+ai|"
            r"different\s+ai|smarter\s+ai|claude|chat\s*gpt|gpt[-\s]?\d|gemini|llama|mistral|deepseek|grok|"
            r"openrouter|oculiz\s+ai|api\s+keys?|connect\s+(?:an?\s+|your\s+)?ai)\b", re.I)
    return bool(_MODEL_CHOICE.search(text or ""))


def followups(items) -> list[str]:
    """The follow-up chips this build shows: in v1, none that offer a routing or model choice."""
    items = [str(x) for x in (items or [])]
    return items if own_keys() else [x for x in items if not offers_a_model_choice(x)]


def card_event(ev: dict) -> dict:
    """F74: an event as the companion's card gets it. In v1 the card names no model: a "model"
    event says Oculiz AI, a status carries no model (the local trace keeps the real one)."""
    if own_keys() or not isinstance(ev, dict):
        return ev
    if ev.get("type") == "model":
        return {**ev, "tool": ONLY_TOOL, "model": "", "label": "Oculiz AI"}
    if ev.get("type") == "status" and "model" in ev:
        return {k: v for k, v in ev.items() if k != "model"}
    if ev.get("type") == "next":
        return {**ev, "items": followups(ev.get("items"))}
    return ev
