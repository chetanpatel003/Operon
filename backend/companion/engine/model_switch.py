"""Which AI answers, by voice or typing: "use Claude", "switch to Gemini Flash", "go back to auto", "use the best
model". Matched before any model call; anything that doesn't name a known AI is not a switch (it goes on as a task:
"use the calculator").

The choice is one saved setting (brain.current_choice / set_choice): the orb's model menu, Settings → Engine's AI
dropdown and these words all set it, and the engine plans with it (engine/models.py). A provider the user named:
their own connected key when there is one, else Oculiz AI's model of the same family (Gemini, Llama, GPT-OSS,
Mistral, Qwen), else a line saying how to connect it.
"""

from __future__ import annotations

import re
from typing import Optional

_LEAD = re.compile(
    r"^(?:please\s+|hey oculiz[\s,]+|oculiz[\s,]+)*"
    r"(?:use|switch(?:\s+(?:the\s+)?(?:model|ai))?\s+to|change(?:\s+(?:the\s+)?(?:model|ai))?\s+to|"
    r"set(?:\s+the)?\s+(?:model|ai)\s+to|go\s+back\s+to|talk\s+(?:to|with)|answer\s+with|reply\s+with|"
    r"(?:pick|choose|select))\s+(?P<m>.+?)$", re.I)
_TAIL = re.compile(r"(?:\s+(?:model|ai|instead|from now on|please|for now|now|for this|going forward))+$", re.I)

# Own-key providers (capability_registry ids) by the names people say.
OWN = {
    "claude": "claude", "anthropic": "claude", "sonnet": "claude", "opus": "claude", "haiku": "claude",
    "gpt": "gpt4o", "gpt 4o": "gpt4o", "gpt-4o": "gpt4o", "gpt4o": "gpt4o", "chatgpt": "gpt4o", "openai": "gpt4o",
    "gemini": "gemini", "google": "gemini", "grok": "grok", "xai": "grok", "mistral": "mistral",
    "deepseek": "deepseek", "groq": "groq", "perplexity": "perplexity", "openrouter": "openrouter",
    "ollama": "ollama", "local": "ollama", "my local model": "ollama", "oculiz pro": "oculiz_pro",
}
# A provider's family on Oculiz AI, when the user has no key of their own for it.
FAMILY = {"gemini": "gemini-flash", "google": "gemini-flash", "mistral": "mistral-small-3.1",
          "llama": "llama-3.3-70b", "meta": "llama-3.3-70b", "qwen": "qwen-3.8-27b", "gpt oss": "gpt-oss-120b",
          "openai": "gpt-oss-120b", "gpt": "gpt-oss-120b", "granite": "granite-micro", "ibm": "granite-micro"}
AUTO = {"auto", "automatic", "default", "oculiz", "oculiz ai", "the default", "normal"}
BEST = {"best", "the best", "the best one", "strongest", "the strongest", "the smartest", "smartest", "best model",
        "the best model", "best ai", "the best ai"}


def _norm(s: str) -> str:
    s = re.sub(r"[^\w.+ -]", " ", (s or "").lower()).replace("-", " ")
    s = re.sub(r"^(?:the|my)\s+", "", " ".join(s.split()))
    return s.strip()


def name_of(words: str) -> Optional[str]:
    """The AI these words ask for (as said), or None when they aren't a model switch."""
    s = " ".join(str(words or "").split()).rstrip(".!?")
    m = _LEAD.match(s)
    if not m:
        return None
    return _TAIL.sub("", m.group("m")).strip() or None


async def resolve(name: str) -> tuple[str, str]:
    """(choice id, label) for a spoken AI name; ("", line) when it isn't connected or known ("" for not a model)."""
    from .. import brain
    from ... import ai_models

    n = _norm(name)
    if n in AUTO:
        return "auto", "Auto"
    if n in BEST or n.replace(" ", "") in {b.replace(" ", "") for b in BEST}:
        return "best", "the best AI you have"
    try:
        connected = await brain.registry.connected_tools()
    except Exception:
        connected = []
    by_name = {_norm(m["name"]): k for k, m in ai_models.MODELS.items()}
    by_name.update({_norm(k): k for k in ai_models.MODELS})
    if n in by_name and "oculiz_ai" in connected:
        key = by_name[n]
        return "oculiz_ai:" + key, ai_models.MODELS[key]["name"]
    tool = OWN.get(n)
    if tool and tool in connected:
        return tool, brain.label(tool)
    fam = FAMILY.get(n)
    if fam and "oculiz_ai" in connected:
        return "oculiz_ai:" + fam, ai_models.MODELS[fam]["name"]
    if tool:
        from ... import edition

        if not edition.own_keys():
            return "", edition.V1_SWITCH
        return "", f"{brain.label(tool)} isn't connected. Add its key in Oculiz, under Settings, Connect AI."
    return "", ""


async def handle(words: str) -> Optional[str]:
    """The line to say when these words switch the AI (and the switch is made), else None."""
    from .. import brain

    name = name_of(words)
    if not name or len(name) > 40:
        return None
    choice, label = await resolve(name)
    if not choice:
        return label or None
    brain.set_choice(choice)
    if choice == "auto":
        return "Back to Auto: Oculiz picks the AI for each request."
    return f"Now using {label}."
