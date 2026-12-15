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
    return {"input": int(inp or 0), "output": int(out or 0)}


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
