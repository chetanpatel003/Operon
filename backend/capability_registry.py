"""Capability registry — what each connectable AI tool is good at, and
which ones are actually usable right now.

Two kinds of "connected":
  - Cloud API providers (Claude, GPT-4o, Perplexity, Gemini, Mistral,
    DeepSeek) — connected means an API key is stored in the OS keychain.
  - Local runtimes (Ollama) — no key exists at all. Connected means the
    local server is reachable right now, and the "models" list is whatever
    the user has actually pulled, fetched live rather than hardcoded.

Mirrors Engineering Spec Section 05 and PRD Section 13.1.
"""

from __future__ import annotations

from typing import TypedDict

from . import config
from .clients import ollama_client
from .clients import openrouter_client


class ToolProfile(TypedDict):
    label: str
    provider_key: str | None  # key into config.PROVIDERS, or None for key-less tools
    strengths: str
    cheapest_model: str
    best_model: str
    models: list[str]
    requires_key: bool


TOOL_REGISTRY: dict[str, ToolProfile] = {
    "openrouter": {
        "label": "OpenRouter",
        "provider_key": "openrouter",
        "strengths": "one key for hundreds of models from every major lab — including free models that can read "
                     "images; good default when a specific provider isn't connected",
        # Populated live from openrouter.ai/api/v1/models — see
        # openrouter_status(). Hundreds of models exist and the lineup
        # changes weekly, so nothing here is hardcoded.
        "cheapest_model": "",
        "best_model": "",
        "models": [],
        "requires_key": True,
    },
    "claude": {
        "label": "Claude (Anthropic)",
        "provider_key": "anthropic",
        "strengths": "long documents, analysis, writing, deep reasoning, visual interpretation",
        "cheapest_model": "claude-haiku-4-5-20251001",
        "best_model": "claude-opus-5",
        "models": ["claude-haiku-4-5-20251001", "claude-sonnet-5", "claude-opus-5"],
        "requires_key": True,
    },
    "gpt4o": {
        "label": "GPT-4o (OpenAI)",
        "provider_key": "openai",
        "strengths": "coding, structured output, tool use, function calling, visual interpretation",
        "cheapest_model": "gpt-4o-mini",
        "best_model": "gpt-4o",
        "models": ["gpt-4o-mini", "gpt-4o"],
        "requires_key": True,
    },
    "perplexity": {
        "label": "Perplexity",
        "provider_key": "perplexity",
        "strengths": "real-time web search, current events, cited research",
        "cheapest_model": "sonar",
        "best_model": "sonar-pro",
        "models": ["sonar", "sonar-pro"],
        "requires_key": True,
    },
    "gemini": {
        "label": "Gemini (Google)",
        "provider_key": "google",
        "strengths": "very long context (1M tokens), Google Workspace integration",
        # Google's own "-latest" aliases rather than a pinned dated model —
        # Google retires/renames pinned model IDs surprisingly often (this
        # registry has broken on it twice already), and these aliases are
        # built specifically so integrations don't have to chase renames.
        "cheapest_model": "gemini-flash-latest",
        "best_model": "gemini-pro-latest",
        "models": ["gemini-flash-latest", "gemini-pro-latest"],
        "requires_key": True,
    },
    "mistral": {
        "label": "Mistral",
        "provider_key": "mistral",
        "strengths": "fast European-hosted general reasoning and coding",
        "cheapest_model": "mistral-small-latest",
        "best_model": "mistral-large-latest",
        "models": ["mistral-small-latest", "mistral-large-latest"],
        "requires_key": True,
    },
    "deepseek": {
        "label": "DeepSeek",
        "provider_key": "deepseek",
        "strengths": "low-cost coding and step-by-step reasoning",
        "cheapest_model": "deepseek-chat",
        "best_model": "deepseek-reasoner",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "requires_key": True,
    },
    "ollama": {
        "label": "Ollama (local)",
        "provider_key": None,
        "strengths": "runs entirely on this PC — free, private, works offline; quality depends on the model pulled",
        "cheapest_model": "",
        "best_model": "",
        "models": [],  # populated live from the local server, see ollama_models()
        "requires_key": False,
    },
}


# Strength order used both for "best fit isn't connected" fallback (router.py)
# and for "connected tool just hit a rate limit" fallback (main.py). Local
# Ollama goes last: free and private, but typically weaker than the
# frontier cloud models, so it's the fallback-of-last-resort rather than
# a bumped-up default.
FALLBACK_ORDER: list[str] = ["claude", "gpt4o", "gemini", "perplexity", "mistral", "deepseek",
                             "openrouter", "ollama"]

# Tools whose client implementations know how to attach an image (see each
# client's `supports_vision`). Perplexity/Mistral/DeepSeek's configured
# models are text-only. Kept as a preference order for "this query needs to
# see the screen" routing.
VISION_CAPABLE_ORDER: list[str] = ["claude", "gpt4o", "gemini", "openrouter", "ollama"]


def next_fallback(tried: set[str], connected: list[str]) -> str | None:
    for tool in FALLBACK_ORDER:
        if tool in connected and tool not in tried:
            return tool
    for tool in connected:
        if tool not in tried:
            return tool
    return None


_ollama_models_cache: list[str] = []

# Name substrings that mark an Ollama model as vision/image-specialized
# (moondream, llava and friends) rather than a general text model. These are
# typically small and specifically trained for image captioning — picking
# one as the default "best"/"cheapest" text model produces confident-sounding
# nonsense for plain-text questions, and makes a genuinely bad router brain.
# Only ever used for actual "see my screen" requests (VISION_CAPABLE_ORDER).
_VISION_MODEL_HINTS = ("llava", "moondream", "bakllava", "vl", "vision", "minicpm-v", "cogvlm")


def _is_vision_model(name: str) -> bool:
    lowered = name.lower()
    return any(hint in lowered for hint in _VISION_MODEL_HINTS)


async def ollama_status() -> tuple[bool, list[str]]:
    """(server_running, models_pulled). Also refreshes TOOL_REGISTRY's
    ollama entry in place so _pick_model()/best_model/cheapest_model stay
    in sync with whatever is actually installed locally.
    """
    global _ollama_models_cache
    running = await ollama_client.is_running()
    models: list[str] = []
    profile = TOOL_REGISTRY["ollama"]
    if running:
        models = await ollama_client.list_models()
        _ollama_models_cache = models
    if models:
        profile["models"] = models
        # Prefer a text model for general-purpose use (routing, plain Q&A);
        # only fall back to a vision model if that's literally all that's
        # pulled — see _is_vision_model above for why.
        text_models = [m for m in models if not _is_vision_model(m)]
        default_pool = text_models or models
        profile["cheapest_model"] = default_pool[0]
        profile["best_model"] = default_pool[0]
    else:
        profile["models"] = []
        profile["cheapest_model"] = ""
        profile["best_model"] = ""
    return running, models


async def is_connected(tool: str) -> bool:
    """Whether this tool can actually handle a query right now. For Ollama
    that means the server is running AND at least one model is pulled —
    a running-but-empty Ollama can't serve anything, so the router must
    never treat it as a valid route target (see ollama_status() for the
    finer-grained "running but empty" state, used by the Settings UI).
    """
    profile = TOOL_REGISTRY.get(tool)
    if not profile:
        return False
    if not profile["requires_key"]:
        _, models = await ollama_status()
        return bool(models)
    return bool(config.get_key(profile["provider_key"]))


async def connected_tools() -> list[str]:
    out = []
    for name in TOOL_REGISTRY:
        if await is_connected(name):
            out.append(name)
    return out


async def ollama_models() -> list[str]:
    _, models = await ollama_status()
    return models


async def ollama_vision_model() -> str:
    """Best model to use when Ollama is chosen specifically to look at a
    screenshot — the inverse preference of ollama_status()'s general
    text-model default, since a vision request genuinely needs one of the
    (usually weaker/smaller) image-captioning models, not the text model.
    Falls back to whatever's pulled if nothing vision-tagged is available
    (the caller already only reaches here when it needs an image).
    """
    _, models = await ollama_status()
    vision_models = [m for m in models if _is_vision_model(m)]
    if vision_models:
        return vision_models[0]
    return models[0] if models else ""


_openrouter_models_cache: list[dict] | None = None


def reset_openrouter_cache() -> None:
    global _openrouter_models_cache
    _openrouter_models_cache = None


async def openrouter_catalogue() -> list[dict]:
    """Full live model list (hundreds of entries), fetched once per run.

    Only the router shortlist goes into the profile's `models` — that field
    is rendered into the routing prompt, and the full catalogue would swamp
    it. The whole list is still returned here for the Settings UI and the
    manual model-override dropdown.
    """
    global _openrouter_models_cache
    if _openrouter_models_cache is None:
        models = await openrouter_client.list_models()
        _openrouter_models_cache = models
        profile = TOOL_REGISTRY["openrouter"]
        if models:
            shortlist = openrouter_client.router_shortlist(models)
            profile["models"] = shortlist
            free = [m["id"] for m in models if m["free"]]
            profile["cheapest_model"] = (free or [m["id"] for m in models])[0]
            profile["best_model"] = max(models, key=lambda m: (not m["free"], m["context"]))["id"]
    return _openrouter_models_cache or []


async def openrouter_models() -> list[str]:
    return [m["id"] for m in await openrouter_catalogue()]


async def openrouter_vision_model() -> str:
    """Model to hand a screenshot to — free and image-capable if possible,
    which is what makes screen questions cost nothing on this provider."""
    return openrouter_client.pick_vision_model(await openrouter_catalogue())


async def vision_model_for(tool: str) -> str:
    """The model to use when `tool` was chosen specifically to look at an
    image. Two providers need a live lookup rather than the profile's
    `best_model`: Ollama (whichever vision model happens to be pulled) and
    OpenRouter (prefers a free image-capable model). Everything else routes
    images to its strongest model."""
    if tool == "ollama":
        return await ollama_vision_model()
    if tool == "openrouter":
        return await openrouter_vision_model()
    return TOOL_REGISTRY[tool]["best_model"]


async def capability_summary_for_prompt() -> str:
    lines = []
    for name, profile in TOOL_REGISTRY.items():
        connected = "connected" if await is_connected(name) else "NOT connected"
        lines.append(f"- {name} ({connected}): {profile['strengths']}")
    return "\n".join(lines)
