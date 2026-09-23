"""The actual Oculiz Pro model-access proxy. Same request/response shape as
a local ModelClient.complete() call (see backend/clients/base.py) so the
desktop app's OculizProClient can sit in the router next to every BYOK
client with zero special-casing elsewhere.

Auth -> quota -> call OpenRouter with Oculiz's own master key -> meter ->
stream back. The master key never leaves this process.
"""

from __future__ import annotations

import json
import time
from typing import AsyncIterator

from . import config, db
from .auth import ProIdentity, period_start_fallback

_model_cache: list[dict] | None = None
_model_cache_at: float = 0.0
_MODEL_CACHE_TTL_S = 300


class ProxyError(RuntimeError):
    def __init__(self, message: str, *, quota_exceeded: bool = False, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.quota_exceeded = quota_exceeded
        self.status_code = status_code


async def _priced_models() -> list[dict]:
    """OpenRouter's live catalogue, including raw per-token pricing — same
    parser the local BYOK OpenRouter client uses (backend/clients/
    openrouter_client.py::parse_models), reused here rather than
    reimplemented so the two never quietly disagree about what a model
    costs or supports."""
    global _model_cache, _model_cache_at
    now = time.time()
    if _model_cache is not None and now - _model_cache_at < _MODEL_CACHE_TTL_S:
        return _model_cache

    import httpx

    from backend.clients.openrouter_client import BASE_URL, parse_models

    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"{BASE_URL}/models")
        r.raise_for_status()
        models = parse_models(r.json())
    _model_cache = models
    _model_cache_at = now
    return models


def _cost_usd(pricing: dict, tokens_in: int, tokens_out: int) -> float:
    try:
        prompt_rate = float(pricing.get("prompt") or 0)
        completion_rate = float(pricing.get("completion") or 0)
    except (TypeError, ValueError):
        return 0.0
    return prompt_rate * tokens_in + completion_rate * tokens_out


async def available_models() -> list[dict]:
    """What the desktop app's Settings/model-picker shows for the "Oculiz
    Pro" tool — the same practical spread OpenRouter aggregates (Claude,
    GPT, Gemini, Grok, Llama/Meta, and more) under one key, just billed to
    the subscription instead of a personal API key."""
    return await _priced_models()


async def stream_complete(
    identity: ProIdentity,
    model: str,
    messages: list[dict],
    system: str | None,
    images_b64: list[str] | None,
) -> AsyncIterator[str]:
    """Yields newline-delimited JSON: {"delta": "..."} chunks, then exactly
    one final {"done": true, "usage": {...}} line. Raises ProxyError before
    yielding anything if the request should be refused outright (no active
    subscription, quota exceeded, proxy not configured, unknown model) —
    callers should check those conditions and surface them as a clean 4xx
    rather than a mid-stream failure wherever possible (see main.py).
    """
    if not config.proxy_configured():
        raise ProxyError(
            "Oculiz Pro model access isn't configured on this deployment yet "
            "(OCULIZ_MASTER_OPENROUTER_KEY missing).", status_code=503,
        )
    if not identity.subscription_active:
        raise ProxyError(
            "Your Oculiz Pro subscription isn't active — check Settings > Oculiz Pro.",
            status_code=402,
        )

    period_start = identity.period_start or period_start_fallback()
    usage_so_far = db.usage_this_period(identity.customer_id, period_start)
    if usage_so_far["cost_usd"] >= config.PRO_MONTHLY_USD_ALLOWANCE:
        raise ProxyError(
            "You've used your Oculiz Pro allowance for this billing period. "
            "It resets at your next renewal — or use your own API key for this tool in the meantime.",
            quota_exceeded=True, status_code=429,
        )

    models = await _priced_models()
    model_info = next((m for m in models if m["id"] == model), None)
    if model_info is None:
        raise ProxyError(f"Unknown or unavailable model: {model}", status_code=400)

    from openai import AsyncOpenAI

    from backend.clients.openrouter_client import request_config

    client = AsyncOpenAI(**request_config(config.OCULIZ_MASTER_OPENROUTER_KEY))
    full_messages = ([{"role": "system", "content": system}] if system else []) + messages
    if images_b64 and full_messages:
        last = full_messages[-1]
        full_messages = [*full_messages[:-1], {
            **last,
            "content": [
                {"type": "text", "text": last.get("content", "")},
                *[{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img}"}}
                  for img in images_b64],
            ],
        }]

    tokens_in = 0
    tokens_out = 0
    try:
        stream = await client.chat.completions.create(
            model=model, messages=full_messages, stream=True,
            stream_options={"include_usage": True},
        )
        async for chunk in stream:
            if chunk.usage:
                tokens_in = chunk.usage.prompt_tokens or 0
                tokens_out = chunk.usage.completion_tokens or 0
            if chunk.choices:
                delta = chunk.choices[0].delta.content
                if delta:
                    yield json.dumps({"delta": delta}) + "\n"
    except Exception as e:
        raise ProxyError(f"Oculiz Pro's model provider had an issue: {e}") from e

    cost = _cost_usd(model_info["pricing"], tokens_in, tokens_out)
    db.record_usage(identity.customer_id, model, tokens_in, tokens_out, cost)
    yield json.dumps({
        "done": True,
        "usage": {"tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": round(cost, 6)},
    }) + "\n"
