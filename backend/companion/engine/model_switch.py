"""Which AI answers, by voice or typing: "use Claude", "go back to Oculiz", "use the best model".

One rule for the whole app (intent.model_command is this one too). Code switches with no model call only when the
WHOLE request is that switch and names an AI (`asked`). Anything longer, or that may mean a site, an app, a tab or
something on the screen, is the planner's to read: it writes `switch_ai "Claude"` when the user wants another AI
(`by_planner`). Until bug 182 a name anywhere after "go", "use" or "ask" switched the AI.

The choice is one saved setting (brain.current_choice / set_choice): the orb's model menu, Settings → Engine's AI
dropdown and these words all set it, and the engine plans with it (engine/models.py). "auto" is Oculiz AI; a
named provider is used only when it is connected, else a line says how to connect it. A single Oculiz model
can't be chosen.
"""

from __future__ import annotations

import re
from typing import Optional

_HEY = re.compile(r"^(?:(?:hey|ok|okay|oculiz|please|now)[\s,]+)+(?=\w)", re.I)
# Verbs that put an AI in place, and ones that need the word "AI" or "model" beside them to mean it ("select Claude" and
# "go back to Claude" may be a menu, a tab or an app). "go back to" is enough for Oculiz itself.
_NOUN = r"(?:ai\s+model|model|ai|assistant)"
_VERB = re.compile(
    rf"^(?:(?P<plain>use|(?:switch|change)\s+(?:back\s+)?to|(?:answer|reply)\s+with)"
    rf"|(?P<said>(?:switch|change|set)\s+(?:the\s+|my\s+)?{_NOUN}\s+(?:back\s+)?to)"
    rf"|(?P<back>go\s+back\s+to)|(?P<loose>route\s+(?:it\s+)?to|pick|choose|select))\s+(?P<m>.+)$", re.I)
_AS = re.compile(rf"\s+(?:as|for)\s+(?:the\s+|my\s+)?{_NOUN}$", re.I)
_AFTER = re.compile(r"\s+(?:instead|from now on|please|for now|now|for this|going forward)$", re.I)

# Own-key providers (capability_registry ids) by the names people say.
OWN = {
    "claude": "claude", "anthropic": "claude", "sonnet": "claude", "opus": "claude", "haiku": "claude",
    "gpt": "gpt4o", "gpt 4o": "gpt4o", "gpt-4o": "gpt4o", "gpt4o": "gpt4o", "chatgpt": "gpt4o", "openai": "gpt4o",
    "gemini": "gemini", "grok": "grok", "xai": "grok", "mistral": "mistral",
    "deepseek": "deepseek", "groq": "groq", "perplexity": "perplexity", "openrouter": "openrouter",
    "ollama": "ollama", "oculiz pro": "oculiz_pro",
}
AUTO = {"auto", "automatic", "oculiz", "oculiz ai"}
# Ordinary words: an AI only with "AI" or "model" beside them ("use the default model", never "select default").
AUTO_WORDS = {"default", "normal", "usual"}
BEST = {"best", "strongest", "smartest", "most capable"}


def _norm(s: str) -> str:
    s = re.sub(r"[^\w.+ -]", " ", (s or "").lower()).replace("-", " ")
    s = re.sub(r"^(?:the|my)\s+", "", " ".join(s.split()))
    return s.strip()


def _known(name: str, said_ai: bool) -> Optional[str]:
    n = _norm(name)
    if n in AUTO or (said_ai and n in AUTO_WORDS):
        return "auto"
    if said_ai and n in BEST:
        return "best"
    return OWN.get(n)


def asked(words: str) -> Optional[str]:
    """The choice ("auto", "best" or a tool id) when these words are nothing but a switch to a named AI, else None."""
    s = _HEY.sub("", " ".join(str(words or "").split()).rstrip(".!"))
    m = _VERB.match(s)
    if not m:
        return None
    name, said_ai = m.group("m"), bool(m.group("said"))
    while (cut := _AFTER.sub("", name)) != name:
        name = cut
    if (cut := _AS.sub("", name)) != name:
        name, said_ai = cut, True
    if _norm(name) not in AUTO and (cut := re.sub(rf"\s+{_NOUN}$", "", name, flags=re.I)) != name:
        name, said_ai = cut, True
    choice = _known(name, said_ai)
    if choice is None or said_ai or m.group("plain") or (m.group("back") and choice == "auto"):
        return choice
    return None


def in_words(choice: str, words: str) -> bool:
    """The user's own words name this AI. A page can't change which AI reads the user's screen."""
    text = f" {_norm(words)} "
    names = {"auto": AUTO | AUTO_WORDS, "best": BEST}.get(choice) or {k for k, v in OWN.items() if v == choice}
    return any(f" {n} " in text for n in names)


async def by_planner(name: str, words: str) -> tuple[bool, str]:
    """`switch_ai "name"`, for a request that says more than the switch: (switched, the line)."""
    choice = _known(re.sub(rf"\s+{_NOUN}$", "", name.strip(), flags=re.I) if _norm(name) not in AUTO else name, True)
    if choice is None:
        return False, f"I don't know an AI called {name[:30]}."
    if not in_words(choice, words):
        return False, ""
    return await _switch(choice)


async def resolve(choice: str) -> tuple[str, str]:
    """(choice, label) when that AI can answer; ("", line) when it isn't connected."""
    from .. import brain

    if choice == "auto":
        return "auto", "Oculiz AI"
    if choice == "best":
        return "best", "the best AI you have"
    try:
        connected = await brain.registry.connected_tools()
    except Exception:
        connected = []
    if choice in connected:
        return choice, brain.label(choice)
    from ... import edition

    if not edition.own_keys():
        return "", edition.V1_SWITCH
    return "", f"{brain.label(choice)} isn't connected. Add its key in Oculiz, under Settings, Connect AI."


async def _switch(choice: str) -> tuple[bool, str]:
    from .. import brain

    got, label = await resolve(choice)
    if not got:
        return False, label
    brain.set_choice(got)
    if got == "auto":
        return True, "Back to Oculiz AI: Oculiz picks the model for each request."
    return True, f"Now using {label}."


async def handle(words: str) -> Optional[str]:
    """The line to say when these words are a switch of AI (made, or why it can't be), else None. No model call."""
    choice = asked(words)
    return None if choice is None else (await _switch(choice))[1]
