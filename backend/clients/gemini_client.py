from __future__ import annotations

from typing import AsyncIterator

from .. import config
from .base import ModelClient, ModelClientError, normalize_images
from .base import image_mime

GEMINI_COMPAT = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _to_gemini_contents(messages: list[dict], images: list[dict]) -> list[dict]:
    """Chat messages -> Gemini `contents`. Assistant turns become role
    "model" (Gemini's name for them); any images ride on the final user
    turn, which is the one they were captured for."""
    contents = [
        {"role": "model" if m.get("role") == "assistant" else "user", "parts": [m["content"]]}
        for m in messages
    ]
    if images and contents and contents[-1]["role"] == "user":
        contents[-1]["parts"].extend(images)
    return contents


class GeminiClient(ModelClient):
    provider_name = "gemini"
    supports_vision = True

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        api_key = config.get_key("google")
        if not api_key:
            raise ModelClientError("gemini", "no Google API key configured")

        import base64

        import google.generativeai as genai
        from google.api_core.exceptions import ResourceExhausted, ServiceUnavailable, TooManyRequests

        if normalize_images(image_b64, images_b64):
            from .thinking import screen_level

            level = screen_level()
            if level:
                # F49: this SDK can't set thinking; Gemini's OpenAI-compatible endpoint can.
                async for piece in self._complete_compat(api_key, model, messages, system,
                                                         normalize_images(image_b64, images_b64), level):
                    yield piece
                return

        genai.configure(api_key=api_key)
        gm = genai.GenerativeModel(model_name=model, system_instruction=system)

        images = [
            {"mime_type": image_mime(img), "data": base64.b64decode(img)}
            for img in normalize_images(image_b64, images_b64)
        ]
        contents = _to_gemini_contents(messages, images)

        try:
            response = await gm.generate_content_async(contents, stream=True)
            self.usage = None
            async for chunk in response:
                um = getattr(chunk, "usage_metadata", None)
                if um is not None and (getattr(um, "prompt_token_count", 0) or getattr(um, "candidates_token_count", 0)):
                    self.usage = {"input": int(um.prompt_token_count or 0), "output": int(um.candidates_token_count or 0)}
                if chunk.text:
                    yield chunk.text
        except (ResourceExhausted, TooManyRequests) as e:
            # The free Google AI Studio tier doesn't expose a precise reset
            # timestamp via this SDK; its quotas are commonly per-minute, so
            # a short fixed backoff is a reasonable default.
            raise ModelClientError("gemini", str(e), is_quota_error=True, retry_after_seconds=60) from e
        except ServiceUnavailable as e:
            # A transient "model overloaded / high demand" 503 — not the
            # caller's fault, and not worth surfacing as a hard error when
            # another connected tool can just pick this up instead.
            raise ModelClientError("gemini", str(e), is_retryable=True) from e
        except Exception as e:  # google's SDK raises its own exception tree
            raise ModelClientError("gemini", str(e)) from e

    async def _complete_compat(self, api_key: str, model: str, messages: list[dict], system: str | None,
                               images: list[str], level: str) -> AsyncIterator[str]:
        """A screen turn with a thinking level (F49), through Gemini's
        OpenAI-compatible endpoint: the same messages and images, plus
        reasoning_effort."""
        from openai import APIError, AsyncOpenAI, RateLimitError

        client = AsyncOpenAI(api_key=api_key, base_url=GEMINI_COMPAT)
        full = ([{"role": "system", "content": system}] if system else []) + [dict(m) for m in messages]
        if full:
            last = full[-1]
            full[-1] = {**last, "content": [
                {"type": "text", "text": last.get("content", "")},
                *[{"type": "image_url", "image_url": {"url": f"data:{image_mime(i)};base64,{i}"}} for i in images]]}
        try:
            stream = await client.chat.completions.create(model=model, messages=full, stream=True,
                                                          reasoning_effort=level,
                                                          stream_options={"include_usage": True})
            self.usage = None
            async for chunk in stream:
                u = getattr(chunk, "usage", None)
                if u is not None:
                    self.usage = {"input": int(getattr(u, "prompt_tokens", 0) or 0),
                                  "output": int(getattr(u, "completion_tokens", 0) or 0)}
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        except RateLimitError as e:
            raise ModelClientError("gemini", str(e), is_quota_error=True, retry_after_seconds=60) from e
        except APIError as e:
            if getattr(e, "status_code", None) == 503:
                raise ModelClientError("gemini", str(e), is_retryable=True) from e
            raise ModelClientError("gemini", str(e)) from e
