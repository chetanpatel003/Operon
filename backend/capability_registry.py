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

import asyncio
from typing import TypedDict

from . import config
from . import pro_account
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
    "groq": {
        "label": "Groq",
        "provider_key": "groq",
        "strengths": "very fast open models (Llama, Qwen, GPT-OSS) — quick answers, drafting, simple coding",
        "cheapest_model": "llama-3.1-8b-instant",
        "best_model": "llama-3.3-70b-versatile",
        "models": ["llama-3.1-8b-instant", "llama-3.3-70b-versatile"],
        "requires_key": True,
    },
    "grok": {
        "label": "Grok (xAI)",
        "provider_key": "xai",
        "strengths": "current events and X/Twitter context, reasoning, visual interpretation",
        "cheapest_model": "grok-4.6",
        "best_model": "grok-4.7",
        "models": ["grok-4.6", "grok-4.7"],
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
    "oculiz_ai": {
        "label": "Oculiz AI (built in)",
        "provider_key": None,  # no key: works out of the box with a guest pass (see is_connected())
        "strengths": "built in, no key needed, limited asks per day; can see your screen",
        "cheapest_model": "oculiz-ai",
        "best_model": "oculiz-ai",
        "models": ["oculiz-ai"],
        "requires_key": False,
    },
    "oculiz_pro": {
        "label": "Oculiz Pro",
        "provider_key": None,  # not a BYOK key — gated by pro_account.is_pro_active() instead, see is_connected()
        "strengths": "Claude, GPT, Gemini, Grok, Llama and more, all included in your Oculiz Pro subscription — "
                     "no separate API key needed",
        # Populated live from the cloud service's /pro/models — the same
        # OpenRouter catalogue the BYOK "openrouter" entry uses, since
        # that's what actually backs Oculiz Pro (see cloud/proxy.py).
        "cheapest_model": "",
        "best_model": "",
        "models": [],
        "requires_key": False,
    },
}


# Strength order used both for "best fit isn't connected" fallback (router.py)
# and for "connected tool just hit a rate limit" fallback (main.py). A
# user's own BYOK keys are always preferred over Oculiz Pro (costs Oculiz
# nothing, respects whatever they're already paying for directly); Oculiz
# Pro in turn is preferred over local Ollama (a paying Pro subscriber
# reasonably expects frontier-model quality over a small local model) but
# still behind every direct/BYOK option, so Oculiz's own margin is only
# ever spent when the user has no cheaper option connected.
FALLBACK_ORDER: list[str] = ["claude", "gpt4o", "gemini", "grok", "perplexity", "mistral", "deepseek", "groq",
                             "openrouter", "oculiz_pro", "ollama", "oculiz_ai"]

# Tools whose client implementations know how to attach an image (see each
# client's `supports_vision`). Perplexity/Mistral/DeepSeek's configured
# models are text-only. Kept as a preference order for "this query needs to
# see the screen" routing.
VISION_CAPABLE_ORDER: list[str] = ["claude", "gpt4o", "gemini", "grok", "openrouter", "oculiz_pro", "ollama", "oculiz_ai"]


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
    Oculiz Pro means a locally-stored Pro token whose subscription the
    cloud service currently reports as active (cached briefly — see
    pro_account.is_pro_active()).
    """
    profile = TOOL_REGISTRY.get(tool)
    if not profile:
        return False
    from . import edition

    if not edition.tool_allowed(tool):
        return False  # F51: v1 is Oculiz AI only (no own keys, Ollama or Pro)
    if tool == "oculiz_ai":
        from . import oculiz_account

        return await oculiz_account.ensure_guest()
    if tool == "oculiz_pro":
        active = await pro_account.is_pro_active()
        if active:
            await oculiz_pro_catalogue()  # warm the model list, same pattern as openrouter below
        return active
    if not profile["requires_key"]:
        _, models = await ollama_status()
        return bool(models)
    return bool(config.get_key(profile["provider_key"]))


_connected_cache: tuple[float, list[str]] | None = None
_connected_gen = 0  # bumped when keys change, so an older background check can't overwrite a fresh one
CONNECTED_TTL_S = 20.0


def invalidate_connected() -> None:
    """A key was added/removed or a sign-in changed: re-check next time."""
    global _connected_cache, _connected_gen
    _connected_cache = None
    _connected_gen += 1


async def connected_tools() -> list[str]:
    """Connected AIs, cached briefly: checking every provider (and probing a
    local Ollama) on every message cost over a second each time."""
    import time as _time

    global _connected_cache, _connected_refresh
    if _connected_cache:
        if _time.monotonic() - _connected_cache[0] >= CONNECTED_TTL_S and _connected_refresh is None:
            # Stale: answer at once with the last result and re-check in the
            # background (a cold check probes Ollama and takes ~1 s, which made
            # menus and the first message wait). Key changes invalidate the
            # cache outright, so those are always checked fresh.
            _connected_refresh = asyncio.ensure_future(_check_connected())
        return list(_connected_cache[1])
    return list(await _check_connected())


_connected_refresh: "asyncio.Future | None" = None


async def _check_connected() -> list[str]:
    import time as _time

    global _connected_cache, _connected_refresh
    gen = _connected_gen
    try:
        names = list(TOOL_REGISTRY)
        results = await asyncio.gather(*(is_connected(n) for n in names), return_exceptions=True)
        out = [n for n, ok in zip(names, results) if ok is True]
        if gen == _connected_gen:
            _connected_cache = (_time.monotonic(), out)
        return out
    finally:
        _connected_refresh = None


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
    # Never a text-only model: it can't take the screenshot and the turn fails
    # ("qwen2.5:1.5b doesn't support images"). No vision model = not an option.
    return vision_models[0] if vision_models else ""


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


_oculiz_pro_models_cache: list[dict] | None = None


async def oculiz_pro_catalogue() -> list[dict]:
    """Oculiz Pro's model list, fetched from the cloud service (which
    proxies the same OpenRouter catalogue the BYOK path uses — see
    cloud/proxy.py::available_models). Requires an active Pro session;
    returns [] rather than raising if the cloud service can't be reached,
    same fail-open-to-empty behavior as openrouter_catalogue() has when
    unauthenticated."""
    global _oculiz_pro_models_cache
    if _oculiz_pro_models_cache is not None:
        return _oculiz_pro_models_cache
    token = pro_account.get_token()
    if not token or not pro_account.CLOUD_URL:
        return []
    try:
        import httpx

        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{pro_account.CLOUD_URL}/pro/models",
                                  headers={"Authorization": f"Bearer {token}"})
            r.raise_for_status()
            models = r.json()["models"]
    except Exception:
        return []
    _oculiz_pro_models_cache = models
    profile = TOOL_REGISTRY["oculiz_pro"]
    if models:
        shortlist = openrouter_client.router_shortlist(models)
        profile["models"] = shortlist
        free = [m["id"] for m in models if m["free"]]
        profile["cheapest_model"] = (free or [m["id"] for m in models])[0]
        profile["best_model"] = models[0]["id"]
    return models


async def oculiz_pro_vision_model() -> str:
    models = await oculiz_pro_catalogue()
    vision = [m for m in models if m.get("vision")]
    if not vision:
        return ""
    free_vision = [m for m in vision if m.get("free")]
    pool = free_vision or vision
    return pool[0]["id"]


def reset_oculiz_pro_cache() -> None:
    global _oculiz_pro_models_cache
    _oculiz_pro_models_cache = None


async def vision_model_for(tool: str) -> str:
    """The model to use when `tool` was chosen specifically to look at an
    image. A few providers need a live lookup rather than the profile's
    `best_model`: Ollama (whichever vision model happens to be pulled),
    OpenRouter and Oculiz Pro (both prefer a free image-capable model).
    Everything else routes images to its strongest model."""
    if tool == "ollama":
        return await ollama_vision_model()
    if tool == "openrouter":
        return await openrouter_vision_model()
    if tool == "oculiz_pro":
        return await oculiz_pro_vision_model()
    return TOOL_REGISTRY[tool]["best_model"]


async def model_can_see(tool: str, model: str) -> bool:
    """Whether this *specific* model accepts images.

    Being in VISION_CAPABLE_ORDER only says the tool has some model that
    can see. For Ollama, OpenRouter and Oculiz Pro the catalogue is a mix,
    so the chosen model has to be checked individually — otherwise a
    screenshot can be sent to a text-only model, which fails or (worse)
    answers confidently about an image it never received.
    """
    if tool == "ollama":
        return _is_vision_model(model)
    if tool == "openrouter":
        return any(m["id"] == model and m["vision"] for m in await openrouter_catalogue())
    if tool == "oculiz_pro":
        return any(m["id"] == model and m["vision"] for m in await oculiz_pro_catalogue())
    # The rest expose only vision-capable models in their profiles.
    return tool in VISION_CAPABLE_ORDER


async def capability_summary_for_prompt() -> str:
    lines = []
    for name, profile in TOOL_REGISTRY.items():
        connected = "connected" if await is_connected(name) else "NOT connected"
        lines.append(f"- {name} ({connected}): {profile['strengths']}")
    return "\n".join(lines)
