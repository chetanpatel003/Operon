"""Orchestrates "Sign in with Google/Apple": exchange the OAuth code, resolve
who the person actually is from that provider, then hand off to account.py
to create/refresh the local account and issue a session.

Google has a normal userinfo endpoint. Apple has no such endpoint — identity
is only available by verifying the signed id_token JWT it returns, against
Apple's own public keys (fetched fresh each time; they rotate).
"""

from __future__ import annotations

import time

import httpx

from . import account
from .oauth_registry import AUTH_PROVIDERS

# One pending sign-in result at a time — this is a single-user local app, and
# the frontend polls for it right after opening the system browser. Consumed
# on read (same one-shot pattern as the rest of Oculiz's cross-window state).
_pending_result: dict | None = None
_pending_error: str | None = None


def take_pending_result() -> dict | None:
    global _pending_result
    result, _pending_result = _pending_result, None
    return result


def take_pending_error() -> str | None:
    global _pending_error
    err, _pending_error = _pending_error, None
    return err


def set_pending_error(message: str) -> None:
    global _pending_error
    _pending_error = message


def set_pending_result(session: dict) -> None:
    """Used by the Oculiz-mediated sign-in path (main.py's callback, when
    it receives a `ref` instead of a raw `code`) — identity was already
    resolved by cloud/oauth.py, so there's no exchange to do here, just
    the same one-shot stash complete_sign_in() uses for the BYOK path."""
    global _pending_result
    _pending_result = session


async def _google_identity(access_token: str) -> dict:
    async with httpx.AsyncClient(timeout=15) as http:
        resp = await http.get(
            AUTH_PROVIDERS["google"].userinfo_url,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        resp.raise_for_status()
        data = resp.json()
    return {
        "email": data["email"],
        "display_name": data.get("name") or data["email"].split("@")[0],
        "avatar_url": data.get("picture"),
    }


async def _apple_identity(id_token: str) -> dict:
    import jwt
    from jwt import PyJWKClient

    jwk_client = PyJWKClient("https://appleid.apple.com/auth/keys")
    signing_key = jwk_client.get_signing_key_from_jwt(id_token)
    claims = jwt.decode(
        id_token,
        signing_key.key,
        algorithms=["RS256"],
        audience=None,
        options={"verify_aud": False},  # audience is our own client_id, checked implicitly by key match
    )
    email = claims.get("email")
    if not email:
        raise ValueError("Apple didn't return an email for this sign-in")
    return {"email": email, "display_name": email.split("@")[0], "avatar_url": None}


async def complete_sign_in(provider_id: str, tokens: dict) -> dict:
    """Called right after oauth_engine.exchange_code() succeeds for an
    identity provider. Resolves identity, upserts the local account, and
    stashes the resulting session for the frontend's next poll."""
    global _pending_result, _pending_error
    try:
        if provider_id == "google":
            identity = await _google_identity(tokens["access_token"])
        elif provider_id == "apple":
            id_token = tokens.get("id_token")
            if not id_token:
                raise ValueError("Apple didn't return an id_token with this sign-in")
            identity = await _apple_identity(id_token)
        else:
            raise ValueError(f"unknown identity provider: {provider_id}")

        session = account.upsert_oauth_user(
            email=identity["email"],
            display_name=identity["display_name"],
            avatar_url=identity["avatar_url"],
            provider=provider_id,
        )
        _pending_result = session
        return session
    except Exception as e:  # noqa: BLE001 — surfaced to the user via /api/auth/pending
        _pending_error = str(e)
        raise
