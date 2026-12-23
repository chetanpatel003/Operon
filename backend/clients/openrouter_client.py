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
from .base import ModelClient, ModelClientError, normalize_images, provider_of, usage_from
from .openai_client import _retry_after_seconds
from .base import image_mime

BASE_URL = "https://openrouter.ai/api/v1"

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
        image_b64: str | None = None, images_b64: list[str] | None = None, max_tokens: int | None = None,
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
                        {"type": "image_url", "image_url": {"url": f"data:{image_mime(img)};base64,{img}"}}
                        for img in images
                    ],
                ],
            }]

        try:
            stream = await client.chat.completions.create(model=model, messages=full_messages, stream=True,
                                                          stream_options={"include_usage": True},
                                                          **({"max_tokens": max_tokens} if max_tokens else {}))
            self.usage = None
            self.answered_provider = ""
            async for chunk in stream:
                if not self.answered_provider:
                    self.answered_provider = provider_of(chunk)
                if getattr(chunk, "usage", None):
                    self.usage = usage_from(chunk.usage)
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        except RateLimitError as e:
            headers = getattr(getattr(e, "response", None), "headers", None)
            raise ModelClientError("openrouter", str(e), is_quota_error=True,
                                   retry_after_seconds=_retry_after_seconds(headers)) from e
        except APIError as e:
            raise ModelClientError("openrouter", str(e)) from e
