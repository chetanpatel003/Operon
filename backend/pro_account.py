"""Local-side Oculiz Pro account state: the bearer token issued by the
cloud service (cloud/), stored the same way every other secret in this app
is stored (OS keychain, never a plaintext file — see config.py for the
identical pattern with AI provider keys).

This is deliberately separate from backend/account.py (the fully local,
no-server sign-in system used for chat history / settings identity).
Oculiz Pro is opt-in and additive: a user who never touches it gets the
exact same 100%-local experience as before.
"""

from __future__ import annotations

import os
import time

import httpx
import keyring

SERVICE_NAME = "oculiz_pro"
TOKEN_KEY = "pro_token"

# Overridable for local development against `uvicorn cloud.main:app --port
# 7900`; defaults to nothing so a stock build with no cloud deployment
# configured fails closed (Oculiz Pro simply won't connect) rather than
# silently pointing at localhost in a real install.
CLOUD_URL = os.environ.get("OCULIZ_CLOUD_URL", "").rstrip("/")


class ProNotConfigured(RuntimeError):
    """No cloud service URL is configured in this build — Oculiz Pro is
    unavailable, not broken. Distinguished from a network/API failure so
    the UI can say the right thing."""


def _require_cloud_url() -> str:
    if not CLOUD_URL:
        raise ProNotConfigured(
            "Oculiz Pro isn't available in this build yet (no cloud service configured)."
        )
    return CLOUD_URL


def save_token(token: str) -> None:
    keyring.set_password(SERVICE_NAME, TOKEN_KEY, token)


def get_token() -> str | None:
    try:
        return keyring.get_password(SERVICE_NAME, TOKEN_KEY)
    except Exception:
        return None


def clear_token() -> None:
    try:
        keyring.delete_password(SERVICE_NAME, TOKEN_KEY)
    except keyring.errors.PasswordDeleteError:
        pass


def is_connected() -> bool:
    return bool(get_token())


async def start_checkout(success_url: str, cancel_url: str, email: str | None = None) -> str:
    base = _require_cloud_url()
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(f"{base}/pro/checkout/start", json={
            "success_url": success_url, "cancel_url": cancel_url, "email": email,
        })
        if resp.status_code >= 400:
            raise RuntimeError(resp.json().get("detail", "Couldn't start Oculiz Pro checkout."))
        return resp.json()["checkout_url"]


async def resolve_checkout(session_id: str) -> str:
    """Exchanges a completed Stripe Checkout session for a Pro token and
    saves it locally. Returns the token (caller doesn't need it beyond
    confirming success, but it's useful for tests)."""
    base = _require_cloud_url()
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(f"{base}/pro/checkout/resolve", params={"session_id": session_id})
        if resp.status_code >= 400:
            raise RuntimeError(resp.json().get("detail", "Couldn't finish activating Oculiz Pro."))
        token = resp.json()["pro_token"]
    save_token(token)
    return token


async def fetch_status() -> dict | None:
    """None means "not connected" (no local token) — distinct from a
    connected-but-inactive subscription, which fetch_status still returns
    (with active: false) so Settings can explain why."""
    token = get_token()
    if not token:
        return None
    base = _require_cloud_url()
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(f"{base}/pro/status", headers={"Authorization": f"Bearer {token}"})
        if resp.status_code == 401:
            # Token was revoked/invalid server-side — stop presenting it as connected locally.
            clear_token()
            return None
        resp.raise_for_status()
        return resp.json()


def disconnect() -> None:
    clear_token()


_active_cache: tuple[float, bool] | None = None  # (checked_at, active)
_ACTIVE_CACHE_TTL_S = 60


async def is_pro_active() -> bool:
    """Whether Oculiz Pro can actually be routed to right now — cached
    briefly so the router's "is this tool connected" check (run on every
    single query) doesn't cost a network round trip each time. A stale
    "active" reading for up to a minute after a subscription lapses just
    means the very next Pro-routed request fails with a clear message from
    the proxy itself (see cloud/proxy.py) and falls back — never a silent
    wrong answer, just a slightly late "no" in the rare cancel-mid-minute case."""
    global _active_cache
    if not get_token():
        return False
    now = time.time()
    if _active_cache is not None and now - _active_cache[0] < _ACTIVE_CACHE_TTL_S:
        return _active_cache[1]
    try:
        status = await fetch_status()
    except Exception:
        # Network hiccup / cloud service unreachable — don't flip a
        # previously-connected user to "disconnected" over a transient
        # error; just skip caching so the next check retries soon.
        return _active_cache[1] if _active_cache is not None else False
    active = bool(status and status.get("active"))
    _active_cache = (now, active)
    return active
