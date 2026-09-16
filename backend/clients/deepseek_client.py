from __future__ import annotations

from typing import AsyncIterator

from .. import config
from .base import ModelClient, ModelClientError
from .openai_client import _retry_after_seconds


class DeepSeekClient(ModelClient):
    """DeepSeek's platform API is OpenAI-compatible."""

    provider_name = "deepseek"
    # deepseek-chat/reasoner are text-only; images are silently dropped
    # rather than risking an API error.

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        api_key = config.get_key("deepseek")
        if not api_key:
            raise ModelClientError("deepseek", "no DeepSeek API key configured")

        from openai import AsyncOpenAI, APIError, RateLimitError

        client = AsyncOpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
        full_messages = ([{"role": "system", "content": system}] if system else []) + messages
        try:
            stream = await client.chat.completions.create(model=model, messages=full_messages, stream=True)
            async for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        except RateLimitError as e:
            headers = getattr(getattr(e, "response", None), "headers", None)
            raise ModelClientError("deepseek", str(e), is_quota_error=True,
                                    retry_after_seconds=_retry_after_seconds(headers)) from e
        except APIError as e:
            raise ModelClientError("deepseek", str(e)) from e
