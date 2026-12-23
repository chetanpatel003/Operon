from __future__ import annotations

from typing import AsyncIterator

from .. import config
from .base import ModelClient, ModelClientError, normalize_images, usage_from
from .base import image_mime


def _retry_after_seconds(headers) -> float | None:
    if not headers:
        return None
    raw = headers.get("retry-after")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    # OpenAI also sends e.g. x-ratelimit-reset-requests: "6m0s" style durations.
    for key in ("x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        raw = headers.get(key)
        if raw:
            parsed = _parse_duration(raw)
            if parsed is not None:
                return parsed
    return None


def _parse_duration(text: str) -> float | None:
    import re

    match = re.match(r"^(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)s)?$", text.strip())
    if not match or not any(match.groups()):
        return None
    h, m, s = (float(g) if g else 0.0 for g in match.groups())
    return h * 3600 + m * 60 + s


def _with_images(last_message: dict, images: list[str]) -> dict:
    text = last_message.get("content", "")
    content: list = [{"type": "text", "text": text}]
    content.extend(
        {"type": "image_url", "image_url": {"url": f"data:{image_mime(img)};base64,{img}"}}
        for img in images
    )
    return {"role": last_message.get("role", "user"), "content": content}


class OpenAIClient(ModelClient):
    provider_name = "gpt4o"
    supports_vision = True

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        api_key = config.get_key("openai")
        if not api_key:
            raise ModelClientError("gpt4o", "no OpenAI API key configured")

        from openai import AsyncOpenAI, APIError, RateLimitError

        images = normalize_images(image_b64, images_b64)
        if images and messages:
            messages = [*messages[:-1], _with_images(messages[-1], images)]

        client = AsyncOpenAI(api_key=api_key)
        full_messages = ([{"role": "system", "content": system}] if system else []) + messages
        try:
            stream = await client.chat.completions.create(
                model=model,
                messages=full_messages,
                stream=True,
                stream_options={"include_usage": True},
            )
            self.usage = None
            async for chunk in stream:
                if getattr(chunk, "usage", None):
                    self.usage = usage_from(chunk.usage)
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        except RateLimitError as e:
            headers = getattr(getattr(e, "response", None), "headers", None)
            raise ModelClientError("gpt4o", str(e), is_quota_error=True,
                                    retry_after_seconds=_retry_after_seconds(headers)) from e
        except APIError as e:
            raise ModelClientError("gpt4o", str(e)) from e
