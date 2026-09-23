"""Local-side helper for Oculiz-mediated OAuth (sign-in + Connect Apps)
— calls the cloud service (cloud/oauth.py) for whichever providers Oculiz
has its own registered developer app for, so most users never see a
"paste your client ID" screen at all.

Every provider NOT in the cloud service's managed list keeps working
exactly as before: backend/oauth_engine.py's direct BYOK exchange, using
credentials the user pastes into Settings themselves. Nothing here removes
that path — it's the fallback for every provider Oculiz hasn't (yet, or
ever plans to) register its own app for.
"""

from __future__ import annotations

import os
import time

import httpx

CLOUD_URL = os.environ.get("OCULIZ_CLOUD_URL", "").rstrip("/")

_managed_cache: tuple[float, set[str]] | None = None
_MANAGED_CACHE_TTL_S = 300


async def managed_providers() -> set[str]:
    """Provider ids Oculiz has its own app for right now. Cached for a few
    minutes — this is checked on every Settings render, and it changes
    approximately never during a single run of the app."""
    global _managed_cache
    if not CLOUD_URL:
        return set()
    now = time.time()
    if _managed_cache is not None and now - _managed_cache[0] < _MANAGED_CACHE_TTL_S:
        return _managed_cache[1]
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{CLOUD_URL}/oauth/managed")
            resp.raise_for_status()
            ids = set(resp.json()["providers"])
    except Exception:
        # Cloud unreachable — fail to "nothing managed" rather than
        # throwing, so Settings still renders with the BYOK path for
        # everything, same as if no cloud service were configured at all.
        return _managed_cache[1] if _managed_cache is not None else set()
    _managed_cache = (now, ids)
    return ids


async def is_managed(provider_id: str) -> bool:
    return provider_id in await managed_providers()


async def start(scope: str, provider_id: str, desktop_redirect: str) -> str:
    if not CLOUD_URL:
        raise RuntimeError("Oculiz's hosted sign-in isn't configured in this build")
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(f"{CLOUD_URL}/oauth/{scope}/{provider_id}/start",
                                 params={"redirect": desktop_redirect})
        if resp.status_code >= 400:
            raise RuntimeError(resp.json().get("detail", "Couldn't start sign-in"))
        return resp.json()["authorize_url"]


async def resolve(scope: str, provider_id: str, ref: str) -> dict:
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(f"{CLOUD_URL}/oauth/{scope}/{provider_id}/resolve", params={"ref": ref})
        if resp.status_code >= 400:
            raise RuntimeError(resp.json().get("detail", "Couldn't complete sign-in"))
        return resp.json()


async def refresh(provider_id: str, refresh_token: str) -> dict:
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(f"{CLOUD_URL}/oauth/apps/{provider_id}/refresh",
                                  json={"refresh_token": refresh_token})
        if resp.status_code >= 400:
            raise RuntimeError(resp.json().get("detail", "Couldn't refresh this connection"))
        return resp.json()
