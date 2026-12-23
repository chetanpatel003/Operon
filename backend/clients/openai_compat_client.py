"""Providers whose APIs are OpenAI-compatible and need nothing special:
the openai SDK pointed at their base URL with the user's key."""

from __future__ import annotations

from typing import AsyncIterator

from .. import config
from .base import ModelClient, ModelClientError, normalize_images
from .openai_client import _retry_after_seconds
from .base import image_mime

BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "xai": "https://api.x.ai/v1",
}


class OpenAICompatClient(ModelClient):
    provider_name = "openai_compat"
    provider_key = ""
    supports_vision = False

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        api_key = config.get_key(self.provider_key)
        if not api_key:
            raise ModelClientError(self.provider_name, f"no {self.provider_name} API key configured")
        from openai import APIError, AsyncOpenAI, RateLimitError

        client = AsyncOpenAI(api_key=api_key, base_url=BASE_URLS[self.provider_key])
        full = ([{"role": "system", "content": system}] if system else []) + messages
        images = normalize_images(image_b64, images_b64) if self.supports_vision else []
        if images and full:
            last = full[-1]
            full = [*full[:-1], {**last, "content": [
                {"type": "text", "text": last.get("content", "")},
                *[{"type": "image_url", "image_url": {"url": f"data:{image_mime(i)};base64,{i}"}} for i in images],
            ]}]
        try:
            stream = await client.chat.completions.create(model=model, messages=full, stream=True)
            async for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        except RateLimitError as e:
            headers = getattr(getattr(e, "response", None), "headers", None)
            raise ModelClientError(self.provider_name, str(e), is_quota_error=True,
                                   retry_after_seconds=_retry_after_seconds(headers)) from e
        except APIError as e:
            raise ModelClientError(self.provider_name, str(e)) from e


class GroqClient(OpenAICompatClient):
    provider_name = "groq"
    provider_key = "groq"


class XAIClient(OpenAICompatClient):
    provider_name = "grok"
    provider_key = "xai"
    supports_vision = True
