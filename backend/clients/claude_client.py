from __future__ import annotations

from typing import AsyncIterator

from .. import config
from .base import ModelClient, ModelClientError, normalize_images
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
    # Anthropic also sends e.g. anthropic-ratelimit-requests-reset (RFC3339 timestamp)
    for key in ("anthropic-ratelimit-tokens-reset", "anthropic-ratelimit-requests-reset"):
        raw = headers.get(key)
        if raw:
            try:
                from datetime import datetime, timezone

                reset_at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                delta = (reset_at - datetime.now(timezone.utc)).total_seconds()
                return max(delta, 0)
            except ValueError:
                continue
    return None


def _with_images(last_message: dict, images: list[str]) -> dict:
    text = last_message.get("content", "")
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": image_mime(img), "data": img}}
        for img in images
    ]
    content.append({"type": "text", "text": text})
    return {"role": last_message.get("role", "user"), "content": content}


class ClaudeClient(ModelClient):
    provider_name = "claude"
    supports_vision = True

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        api_key = config.get_key("anthropic")
        if not api_key:
            raise ModelClientError("claude", "no Anthropic API key configured")

        import anthropic

        images = normalize_images(image_b64, images_b64)
        if images and messages:
            messages = [*messages[:-1], _with_images(messages[-1], images)]

        client = anthropic.AsyncAnthropic(api_key=api_key)
        try:
            async with client.messages.stream(
                model=model,
                max_tokens=2048,
                system=system or "You are a helpful assistant.",
                messages=messages,
            ) as stream:
                self.usage = None
                async for text in stream.text_stream:
                    yield text
                try:
                    u = (await stream.get_final_message()).usage
                    self.usage = {"input": int(u.input_tokens or 0), "output": int(u.output_tokens or 0)}
                except Exception:
                    self.usage = None
        except anthropic.RateLimitError as e:
            headers = getattr(getattr(e, "response", None), "headers", None)
            raise ModelClientError("claude", str(e), is_quota_error=True,
                                    retry_after_seconds=_retry_after_seconds(headers)) from e
        except anthropic.APIStatusError as e:
            if e.status_code == 429:
                headers = getattr(getattr(e, "response", None), "headers", None)
                raise ModelClientError("claude", str(e), is_quota_error=True,
                                        retry_after_seconds=_retry_after_seconds(headers)) from e
            raise ModelClientError("claude", str(e)) from e
        except anthropic.APIError as e:
            raise ModelClientError("claude", str(e)) from e
