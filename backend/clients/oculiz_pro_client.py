"""Oculiz Pro — Oculiz's own hosted model access, billed to the user's
subscription instead of a personal API key. Same streaming .complete()
shape as every other client, so the router treats it as just another
connected tool; the only difference is where the request actually goes
(cloud/proxy.py, over HTTPS, not directly to a provider).
"""

from __future__ import annotations

import json
from typing import AsyncIterator

from .. import pro_account
from .base import ModelClient, ModelClientError, normalize_images


class OculizProClient(ModelClient):
    provider_name = "oculiz_pro"
    supports_vision = True  # depends on the chosen model; the registry only ever picks a vision-capable one for images

    async def complete(
        self, model: str, messages: list[dict], system: str | None = None,
        image_b64: str | None = None, images_b64: list[str] | None = None,
    ) -> AsyncIterator[str]:
        token = pro_account.get_token()
        if not token:
            raise ModelClientError("oculiz_pro", "Oculiz Pro isn't connected — add it in Settings")
        if not pro_account.CLOUD_URL:
            raise ModelClientError("oculiz_pro", "Oculiz Pro isn't available in this build yet")

        import httpx

        images = normalize_images(image_b64, images_b64)
        body = {"model": model, "messages": messages, "system": system, "images_b64": images or None}

        try:
            async with httpx.AsyncClient(timeout=90) as client:
                async with client.stream(
                    "POST", f"{pro_account.CLOUD_URL}/pro/proxy/complete",
                    json=body, headers={"Authorization": f"Bearer {token}"},
                ) as resp:
                    if resp.status_code == 401:
                        raise ModelClientError("oculiz_pro", "Oculiz Pro session expired — reconnect in Settings")
                    if resp.status_code >= 400:
                        detail = (await resp.aread()).decode("utf-8", "ignore")
                        raise ModelClientError("oculiz_pro", detail or f"HTTP {resp.status_code}",
                                               is_quota_error=(resp.status_code == 429))
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if "error" in event:
                            raise ModelClientError(
                                "oculiz_pro", event["error"],
                                is_quota_error=bool(event.get("quota_exceeded")),
                            )
                        if "delta" in event and event["delta"]:
                            yield event["delta"]
                        # {"done": true, "usage": {...}} carries no text — nothing to yield.
        except httpx.HTTPError as e:
            raise ModelClientError("oculiz_pro", f"Couldn't reach Oculiz Pro: {e}", is_retryable=True) from e
