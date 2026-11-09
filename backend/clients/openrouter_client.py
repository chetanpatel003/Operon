"""OpenRouter — one API key, hundreds of models from every major lab.

Its API is OpenAI-compatible, so this is the same shape as the Mistral and
DeepSeek clients: the `openai` SDK pointed at a different base URL.

What makes it worth its own provider rather than just another key: a single
key reaches models Oculiz otherwise needs six separate accounts for, and a
useful slice of them are free — including free models that accept images,
which is the only zero-cost way Oculiz can actually read the user's screen
(a local vision model big enough to do it well doesn't fit on a small
machine). See pick_vision_model().

The model list is fetched live (there are hundreds, and they change weekly)
and cached, the same approach as Ollama's locally-pulled model list.
"""

from __future__ import annotations

from typing import AsyncIterator

from .. import config
from .base import ModelClient, ModelClientError, normalize_images
from .openai_client import _retry_after_seconds

BASE_URL = "https://openrouter.ai/api/v1"

# OpenRouter's own free router: picks a free model per request. Oculiz sends
# text requests here first (same approach as the agent-chat project). The
# requested name is never proof of what actually answered — the reply's own
# `model` is, and a free route always ends in ":free".
FREE_ROUTER_MODEL = "openrouter/free"
FREE_MODEL_SUFFIX = ":free"


def is_free_request(model: str) -> bool:
    return model == FREE_ROUTER_MODEL or model.endswith(FREE_MODEL_SUFFIX)

# OpenRouter asks integrations to identify themselves; these show up on its
# public app leaderboard and are how it attributes traffic to Oculiz.
ATTRIBUTION_HEADERS = {
    "HTTP-Referer": "https://github.com/chetanpatel003/Oculiz",
    "X-OpenRouter-Title": "Oculiz",
}


def request_config(api_key: str) -> dict:
    """Constructor kwargs for the OpenAI SDK pointed at OpenRouter."""
    return {"api_key": api_key, "base_url": BASE_URL, "default_headers": dict(ATTRIBUTION_HEADERS)}


def parse_models(payload: dict) -> list[dict]:
    """GET /api/v1/models -> the fields Oculiz actually routes on.

    `free` is pricing-based rather than a ":free" id suffix: the suffix is a
    naming convention, the price is the fact. `vision` comes from the
    model's declared input modalities.
    """
    models = []
    for m in payload.get("data") or []:
        model_id = m.get("id")
        if not model_id:
            continue
        pricing = m.get("pricing") or {}
        try:
            free = float(pricing.get("prompt") or 0) == 0 and float(pricing.get("completion") or 0) == 0
        except (TypeError, ValueError):
            free = False
        modalities = (m.get("architecture") or {}).get("input_modalities") or []
        models.append({
            "id": model_id,
            "name": m.get("name") or model_id,
            "free": free,
            "vision": "image" in modalities,
            "context": int(m.get("context_length") or 0),
            # Raw per-token USD pricing (strings, as OpenRouter returns them)
            # — unused by the local BYOK path, kept for the Oculiz Pro cloud
            # proxy's usage metering (cloud/billing.py), which needs the
            # actual rate to cost a request, not just the free/paid bucket.
            "pricing": pricing,
        })
    return models


def pick_vision_model(models: list[dict]) -> str:
    """The model to hand a screenshot to. Free and image-capable wins — a
    screen question shouldn't cost anything when it doesn't have to —
    falling back to the largest-context paid vision model, then nothing."""
    vision = [m for m in models if m["vision"]]
    if not vision:
        return ""
    free_vision = [m for m in vision if m["free"]]
    pool = free_vision or vision
    return max(pool, key=lambda m: m["context"])["id"]


def pick_free_vision_model(models: list[dict]) -> str:
    """Like pick_vision_model, but free only: "" rather than a paid model.

    Only ":free" ids qualify — the same test the client applies to the reply.
    Price alone isn't enough: OpenRouter lists stealth/preview models (and
    Google's Lyria music models) at 0 without the suffix, and picking one
    meant every screenshot reply was rejected as a non-free route."""
    free_vision = [m for m in models if m["vision"] and m["free"] and m["id"].endswith(FREE_MODEL_SUFFIX)]
    return max(free_vision, key=lambda m: m["context"])["id"] if free_vision else ""


def router_shortlist(models: list[dict]) -> list[str]:
    """A handful of representative models for the routing prompt.

    The router prompt lists each tool's models inline, so it can never carry
    the full catalogue (hundreds of ids would swamp the prompt and the
    classification with it). One free text model, one free vision model and
    the two largest-context paid models is enough for the router to make a
    sensible choice; the full list stays available in the manual override
    dropdown.
    """
    by_context = sorted(models, key=lambda m: m["context"], reverse=True)
    picks: list[str] = []
    for predicate in (
        lambda m: m["free"] and not m["vision"],
        lambda m: m["free"] and m["vision"],
        lambda m: not m["free"] and not m["vision"],
        lambda m: not m["free"] and m["vision"],
    ):
        for m in by_context:
            if predicate(m) and m["id"] not in picks:
                picks.append(m["id"])
                break
    return picks


async def list_models() -> list[dict]:
    """Live catalogue. Needs no API key — the endpoint is public, so Setup
    can show what a key would unlock before the user has one."""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{BASE_URL}/models")
            r.raise_for_status()
            return parse_models(r.json())
    except (httpx.HTTPError, ValueError):
        return []


class OpenRouterClient(ModelClient):
    provider_name = "openrouter"
    # Whether images are accepted depends on the chosen model, not the
    # provider — the registry only ever routes screenshots here after
    # picking a vision-capable model (see pick_vision_model).
    supports_vision = True

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        api_key = config.get_key("openrouter")
        if not api_key:
            raise ModelClientError("openrouter", "no OpenRouter API key configured")
        if not model:
            raise ModelClientError("openrouter", "no OpenRouter model selected")

        from openai import APIError, AsyncOpenAI, RateLimitError

        client = AsyncOpenAI(**request_config(api_key))
        full_messages = ([{"role": "system", "content": system}] if system else []) + messages

        images = normalize_images(image_b64, images_b64)
        if images and full_messages:
            # OpenAI's multimodal content shape, which OpenRouter mirrors.
            last = full_messages[-1]
            full_messages = [*full_messages[:-1], {
                **last,
                "content": [
                    {"type": "text", "text": last.get("content", "")},
                    *[
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img}"}}
                        for img in images
                    ],
                ],
            }]

        # A free request is only accepted from a free model, and only with
        # real text: OpenRouter can route to a paid model, and a reasoning
        # model can spend the whole reply on `reasoning` with no `content`.
        # Both are raised as retryable so the caller falls back to the next
        # connected tool instead of charging the user or answering nothing.
        free_only = is_free_request(model)
        route_checked = False
        produced_text = False
        try:
            stream = await client.chat.completions.create(model=model, messages=full_messages, stream=True)
            async for chunk in stream:
                routed = getattr(chunk, "model", None)
                if free_only and not route_checked and routed:
                    route_checked = True
                    if not routed.endswith(FREE_MODEL_SUFFIX):
                        raise ModelClientError(
                            "openrouter",
                            f"routed to a non-free model ({routed}); refusing to use it",
                            is_retryable=True,
                        )
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    produced_text = True
                    yield delta
            if not produced_text:
                raise ModelClientError("openrouter", "the model returned an empty reply", is_retryable=True)
        except RateLimitError as e:
            headers = getattr(getattr(e, "response", None), "headers", None)
            raise ModelClientError("openrouter", str(e), is_quota_error=True,
                                   retry_after_seconds=_retry_after_seconds(headers)) from e
        except APIError as e:
            raise ModelClientError("openrouter", str(e)) from e
