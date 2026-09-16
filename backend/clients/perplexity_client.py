from __future__ import annotations

from typing import AsyncIterator

from .. import config
from .base import ModelClient, ModelClientError
from .openai_client import _retry_after_seconds


class PerplexityClient(ModelClient):
    """Perplexity exposes an OpenAI-compatible API surface."""

    provider_name = "perplexity"
    # sonar/sonar-pro are text-only; images are silently dropped rather than
    # risking a 400 from the API on an unsupported content shape.

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        api_key = config.get_key("perplexity")
        if not api_key:
            raise ModelClientError("perplexity", "no Perplexity API key configured")

        from openai import AsyncOpenAI, APIError, RateLimitError

        client = AsyncOpenAI(api_key=api_key, base_url="https://api.perplexity.ai")
        full_messages = ([{"role": "system", "content": system}] if system else []) + messages
        try:
            stream = await client.chat.completions.create(
                model=model,
                messages=full_messages,
                stream=True,
            )
            async for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        except RateLimitError as e:
            headers = getattr(getattr(e, "response", None), "headers", None)
            raise ModelClientError("perplexity", str(e), is_quota_error=True,
                                    retry_after_seconds=_retry_after_seconds(headers)) from e
        except APIError as e:
            raise ModelClientError("perplexity", str(e)) from e
