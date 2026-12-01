"""Every AI a user can connect with their own key, in one place: what it's
called, where to get a key, how to check a key really works, and how to list
the models that key can use.

The Connect AI screen is built from this; connecting a key validates it
against the provider *before* it's stored, so "Connect" either works or
says exactly why not.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import httpx

from . import config
from . import settings as app_settings


@dataclass(frozen=True)
class Provider:
    id: str              # key in config.PROVIDERS
    tool: str            # key in capability_registry.TOOL_REGISTRY
    name: str
    tagline: str
    color: str           # brand-ish tint for the logo badge
    mark: str            # 1-2 letters shown in the badge
    key_url: str
    note: str
    key_hint: str = ""   # what a key looks like, e.g. "sk-or-..."
    free: bool = False
    recommended: bool = False
    vision: bool = True
    models: list[str] = field(default_factory=list)  # sensible picks if the live list can't be read
    aliases: tuple[str, ...] = ()


CATALOG: list[Provider] = [
    Provider("openrouter", "openrouter", "OpenRouter", "One key for Claude, GPT, Gemini, Grok, Llama and 400+ more",
             "#6467f2", "OR", "https://openrouter.ai/settings/keys",
             "One key reaches nearly every model, including free ones. Best single choice.",
             "sk-or-…", recommended=True,
             models=["anthropic/claude-haiku-5.5", "anthropic/claude-sonnet-5.5", "openai/gpt-6-luna", "openai/gpt-6.2-sol",
                     "google/gemini-3.8-flash", "x-ai/grok-4.7"],
             aliases=("openrouter", "router", "all models")),
    Provider("openai", "gpt4o", "OpenAI", "GPT models from the makers of ChatGPT",
             "#10a37f", "AI", "https://platform.openai.com/api-keys",
             "Separate from a ChatGPT subscription — the API needs a small prepaid balance.",
             "sk-…", models=["gpt-4o-mini", "gpt-4o"], aliases=("chatgpt", "gpt", "openai")),
    Provider("anthropic", "claude", "Anthropic Claude", "Claude: careful writing, analysis and coding",
             "#d97757", "C", "https://console.anthropic.com/settings/keys",
             "Separate from a Claude Pro/Max plan — the API needs a small prepaid balance.",
             "sk-ant-…", models=["claude-haiku-4-5-20251001", "claude-sonnet-5", "claude-opus-5"], aliases=("claude", "anthropic")),
    Provider("google", "gemini", "Google Gemini", "Gemini, with a generous free tier",
             "#4285f4", "G", "https://aistudio.google.com/apikey",
             "Free tier available — no card needed. Click 'Create API key' and paste it here.",
             "AIza…", free=True, models=["gemini-flash-latest", "gemini-pro-latest"], aliases=("gemini", "google", "bard")),
    Provider("groq", "groq", "Groq", "Very fast open models (Llama, Qwen, GPT-OSS), free tier",
             "#f55036", "Gq", "https://console.groq.com/keys",
             "Free tier available — no card needed. Extremely fast replies.",
             "gsk_…", free=True, vision=False,
             models=["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "openai/gpt-oss-120b", "qwen/qwen3-32b"],
             aliases=("groq", "llama", "fast")),
    Provider("xai", "grok", "xAI Grok", "Grok models from xAI",
             "#111111", "X", "https://console.x.ai/",
             "Needs a prepaid API balance on xAI's console.",
             "xai-…", models=["grok-4.7", "grok-4.6"], aliases=("grok", "xai", "x.ai", "twitter")),
    Provider("perplexity", "perplexity", "Perplexity", "Answers from the live web, with sources",
             "#20808d", "P", "https://www.perplexity.ai/settings/api",
             "Separate from Perplexity Pro — the API needs a small prepaid balance.",
             "pplx-…", vision=False, models=["sonar", "sonar-pro", "sonar-reasoning"], aliases=("perplexity", "search", "web")),
    Provider("mistral", "mistral", "Mistral", "Fast European models",
             "#fa520f", "M", "https://console.mistral.ai/api-keys/",
             "Needs a Mistral account with API access (a small prepaid balance).",
             "", vision=False, models=["mistral-small-latest", "mistral-medium-latest", "mistral-large-latest"],
             aliases=("mistral", "le chat")),
    Provider("deepseek", "deepseek", "DeepSeek", "Low-cost reasoning and coding",
             "#4d6bfe", "D", "https://platform.deepseek.com/api_keys",
             "Very low-cost prepaid API balance.",
             "sk-…", vision=False, models=["deepseek-chat", "deepseek-reasoner"], aliases=("deepseek",)),
]
BY_ID = {p.id: p for p in CATALOG}
BY_TOOL = {p.tool: p for p in CATALOG}


class KeyCheckFailed(RuntimeError):
    pass


def _friendly(provider: Provider, status: int, body: str) -> str:
    low = body.lower()
    if status in (401, 403) or "invalid" in low and "key" in low:
        return f"{provider.name} didn't accept that key. Check you copied all of it (it usually starts with {provider.key_hint or 'a prefix'})."
    if status == 402 or "credit" in low or "billing" in low or "balance" in low or "quota" in low:
        return f"The key works, but your {provider.name} account has no credit yet. Add a little credit on their site, then connect again."
    if status == 429:
        return f"{provider.name} is rate-limiting this key right now. Try again in a minute."
    return f"{provider.name} said: HTTP {status}. {body[:160]}"


async def list_models(provider_id: str, api_key: str | None = None) -> list[str]:
    """The models this key can use, straight from the provider. Raises
    KeyCheckFailed with a plain-English reason if the key doesn't work."""
    p = BY_ID[provider_id]
    key = api_key or config.get_key(provider_id)
    if not key:
        raise KeyCheckFailed(f"Paste your {p.name} key first.")
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            if p.id == "anthropic":
                r = await client.get("https://api.anthropic.com/v1/models?limit=100",
                                     headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
                if r.status_code >= 400:
                    raise KeyCheckFailed(_friendly(p, r.status_code, r.text))
                return [m["id"] for m in r.json().get("data") or [] if m.get("id")]
            if p.id == "google":
                r = await client.get("https://generativelanguage.googleapis.com/v1beta/models",
                                     params={"key": key, "pageSize": 200})
                if r.status_code >= 400:
                    raise KeyCheckFailed(_friendly(p, r.status_code, r.text))
                skip = ("tts", "image", "transcribe", "robotics", "lyria", "banana", "computer-use", "embedding",
                        "deep-research", "antigravity", "customtools", "aqa", "imagen", "veo")
                out = []
                for m in r.json().get("models") or []:
                    name = m["name"].removeprefix("models/")
                    if "generateContent" in (m.get("supportedGenerationMethods") or []) and not any(k in name for k in skip):
                        out.append(name)
                return out
            if p.id == "openrouter":
                r = await client.get("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"})
                if r.status_code >= 400:
                    raise KeyCheckFailed(_friendly(p, r.status_code, r.text))
                from . import capability_registry as registry

                return [m["id"] for m in await registry.openrouter_catalogue()] or list(p.models)
            if p.id == "perplexity":
                # No model-list endpoint: a 1-token request proves the key.
                r = await client.post("https://api.perplexity.ai/chat/completions",
                                      headers={"Authorization": f"Bearer {key}"},
                                      json={"model": "sonar", "max_tokens": 1,
                                            "messages": [{"role": "user", "content": "hi"}]})
                if r.status_code >= 400:
                    raise KeyCheckFailed(_friendly(p, r.status_code, r.text))
                return list(p.models)
            base = {
                "openai": "https://api.openai.com/v1",
                "mistral": "https://api.mistral.ai/v1",
                "deepseek": "https://api.deepseek.com",
                "groq": "https://api.groq.com/openai/v1",
                "xai": "https://api.x.ai/v1",
            }[p.id]
            r = await client.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
            if r.status_code >= 400:
                raise KeyCheckFailed(_friendly(p, r.status_code, r.text))
            ids = [m["id"] for m in r.json().get("data") or [] if m.get("id")]
            if p.id == "openai":
                ids = [m for m in ids if m.startswith(("gpt", "o1", "o3", "o4", "chatgpt")) and "audio" not in m
                       and "realtime" not in m and "transcribe" not in m and "tts" not in m and "image" not in m]
            if p.id == "groq":
                ids = [m for m in ids if "whisper" not in m and "guard" not in m and "tts" not in m]
            return ids
        except httpx.HTTPError as e:
            raise KeyCheckFailed(f"Couldn't reach {p.name} ({e.__class__.__name__}). Check your internet connection.") from e


def _sort_models(provider: Provider, ids: list[str]) -> list[str]:
    """Suggested models first, then the rest alphabetically."""
    picks = [m for m in provider.models if m in ids]
    rest = sorted(m for m in ids if m not in picks)
    return picks + rest


def preferred_model(provider_id: str) -> str:
    return (app_settings.load_all().get("preferred_models") or {}).get(provider_id, "")


def set_preferred_model(provider_id: str, model: str) -> None:
    prefs = dict(app_settings.load_all().get("preferred_models") or {})
    if model:
        prefs[provider_id] = model
    else:
        prefs.pop(provider_id, None)
    app_settings.save_raw({"preferred_models": prefs})
    apply_preferences()


def apply_preferences() -> None:
    """Make a user's chosen model the one Oculiz routes to for that AI."""
    from . import capability_registry as registry

    prefs = app_settings.load_all().get("preferred_models") or {}
    for provider_id, model in prefs.items():
        p = BY_ID.get(provider_id)
        if not p or not model or p.tool not in registry.TOOL_REGISTRY:
            continue
        profile = registry.TOOL_REGISTRY[p.tool]
        profile["best_model"] = model
        if model not in profile["models"]:
            profile["models"] = [model, *profile["models"]][:12]


async def connect(provider_id: str, api_key: str, model: str = "") -> dict:
    p = BY_ID.get(provider_id)
    if not p:
        raise KeyCheckFailed("Unknown AI provider.")
    api_key = api_key.strip()
    if len(api_key) < 8:
        raise KeyCheckFailed(f"That doesn't look like a {p.name} key — it's too short.")
    models = await list_models(provider_id, api_key)
    config.set_key(provider_id, api_key)
    models = _sort_models(p, models)
    chosen = model if model and (model in models or not models) else (preferred_model(provider_id) or (models[0] if models else ""))
    if chosen:
        set_preferred_model(provider_id, chosen)
    if provider_id == "openrouter":
        from . import capability_registry as registry

        registry.reset_openrouter_cache()
    return {"ok": True, "model": chosen, "models": models[:400]}


def catalog() -> list[dict]:
    meta = config.key_metadata()
    out = []
    for p in CATALOG:
        m = meta.get(p.id, {})
        d = asdict(p)
        d["aliases"] = list(p.aliases)
        d.update(connected=bool(m.get("connected")), masked=m.get("masked", ""), added_at=m.get("added_at"),
                 model=preferred_model(p.id))
        out.append(d)
    return out
