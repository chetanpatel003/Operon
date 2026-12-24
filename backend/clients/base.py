"""Unified model client interface. The router never needs to know which
provider's API it is actually calling — every client implements the same
async streaming .complete() generator.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncIterator


class ModelClient(ABC):
    provider_name: str = "unknown"

    def __init_subclass__(cls, **kw):
        """PR I: every client's complete() is recorded in the debug trace (companion/debug_trace.py) when it is on."""
        super().__init_subclass__(**kw)
        fn = cls.__dict__.get("complete")
        if fn is not None and not getattr(fn, "_debug_wrapped", False):
            from ..companion.debug_trace import wrap_complete

            cls.complete = wrap_complete(fn)

    supports_vision: bool = False

    # Token counts the provider reported for the last complete() call:
    # {"input": int, "output": int}, or None when it reported none (the
    # companion's trace then estimates them). Set per instance, per call.
    usage: dict | None = None

    # How the last complete() call's stream ended: "" by itself (or a client that doesn't say), "length" (the reply's
    # token limit), "closed" (it stopped with no word that it was finished). Early means its last line may be half.
    ended: str = ""

    @abstractmethod
    async def complete(
        self,
        model: str,
        messages: list[dict],
        system: str | None = None,
        image_b64: str | None = None,
        images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        """Yield response text incrementally (token/chunk at a time).
        `image_b64` (a single JPEG, base64-encoded) or `images_b64` (several,
        for live screen-share where more than one frame is relevant — Excel
        then PowerPoint, etc.) are only ever passed by callers to clients
        where `supports_vision` is True. `images_b64` takes precedence; a
        client should treat them together as `images_b64 or [image_b64]`.
        """
        if False:
            yield ""  # pragma: no cover - abstract generator marker


def normalize_images(image_b64: str | None, images_b64: list[str] | None) -> list[str]:
    """Collapse the single- and multi-image params into one ordered list."""
    if images_b64:
        return [img for img in images_b64 if img]
    return [image_b64] if image_b64 else []


def usage_from(u) -> dict | None:
    """{"input", "output"} from an OpenAI-style usage object (or dict), or None."""
    if u is None:
        return None
    get = (lambda k: u.get(k)) if isinstance(u, dict) else (lambda k: getattr(u, k, None))
    inp, out = get("prompt_tokens"), get("completion_tokens")
    if inp is None and out is None:
        return None
    got = {"input": int(inp or 0), "output": int(out or 0)}
    # 22 Dec: whether the provider's prompt cache was hit (OpenRouter and OpenAI report it here). Only numbers; added
    # only when the provider says, so a usage without them keeps its two keys.
    d = get("prompt_tokens_details")
    if d is not None:
        dget = (lambda k: d.get(k)) if isinstance(d, dict) else (lambda k: getattr(d, k, None))
        for key, name in (("cached", "cached_tokens"), ("cache_write", "cache_write_tokens")):
            v = dget(name)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                got[key] = int(v)
    return got


def ended_from(finish: str | None, usage: dict | None) -> str:
    """ModelClient.ended from an OpenAI-style stream: its finish_reason, else whether the closing usage chunk came."""
    if finish == "length":
        return "length"
    return "closed" if finish in ("error", "content_filter") or (not finish and usage is None) else ""


def provider_of(chunk) -> str:
    """The provider OpenRouter routed a call to ("Anthropic", "Amazon Bedrock", "Google"), from a stream chunk's extra
    field; "" when the chunk doesn't say. Each provider keeps its own prompt cache, so this explains a miss."""
    extra = getattr(chunk, "model_extra", None) or {}
    v = extra.get("provider") if isinstance(extra, dict) else None
    if v is None and isinstance(chunk, dict):
        v = chunk.get("provider")
    return " ".join(str(v).split())[:60] if isinstance(v, str) else ""


class ModelClientError(RuntimeError):
    def __init__(
        self,
        provider: str,
        detail: str,
        is_quota_error: bool = False,
        retry_after_seconds: float | None = None,
        is_vision_unsupported: bool = False,
        is_retryable: bool = False,
    ):
        super().__init__(f"{provider} error: {detail}")
        self.provider = provider
        self.detail = detail
        self.is_quota_error = is_quota_error
        self.retry_after_seconds = retry_after_seconds
        self.is_vision_unsupported = is_vision_unsupported
        # Broader than is_quota_error: a transient provider-side outage
        # (503 "overloaded"/"high demand") rather than the caller being rate
        # limited — worth the same "reroute to the next connected tool"
        # treatment rather than surfacing a hard error, since it usually has
        # nothing to do with anything the user did.
        self.is_retryable = is_retryable or is_quota_error


def image_mime(b64: str) -> str:
    """An image's real type from its first bytes (every client said "image/jpeg", and a PNG or WebP upload could be
    refused). JPEG when it can't be told."""
    head = (b64 or "")[:16]
    if head.startswith("iVBORw0KGgo"):
        return "image/png"
    if head.startswith("R0lGOD"):
        return "image/gif"
    if head.startswith("UklGR"):
        return "image/webp"
    return "image/jpeg"
