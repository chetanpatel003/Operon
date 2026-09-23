"""Generic OAuth 2.0 Authorization Code (+ PKCE) engine shared by every app
connection and identity sign-in provider in oauth_registry.py — one real,
correct implementation instead of one-off code per provider.

The redirect URI is always a loopback address (http://127.0.0.1:7842/...) —
the standard, provider-supported pattern for installed desktop apps (Google,
Microsoft, Dropbox, Notion, Canva and Slack all support it). The browser step
itself always happens in the user's system browser, never an in-app webview.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from urllib.parse import urlencode

import httpx
import keyring

from . import app_credentials
from .oauth_registry import OAuthProvider

TOKEN_SERVICE_NAME = "oculiz_apps"
REDIRECT_BASE = "http://127.0.0.1:7842"

# In-memory PKCE verifier + context per pending `state` value. This is a
# single-user local desktop app with one backend process, so holding this in
# memory for the few minutes between "browser opened" and "callback arrives"
# is simpler than persisting it, and self-cleans on restart.
_pending: dict[str, dict] = {}


def _token_key(scope: str, provider_id: str) -> str:
    return f"{scope}:{provider_id}:tokens"


def save_tokens(scope: str, provider_id: str, tokens: dict) -> None:
    keyring.set_password(TOKEN_SERVICE_NAME, _token_key(scope, provider_id), json.dumps(tokens))


def load_tokens(scope: str, provider_id: str) -> dict | None:
    raw = keyring.get_password(TOKEN_SERVICE_NAME, _token_key(scope, provider_id))
    return json.loads(raw) if raw else None


def clear_tokens(scope: str, provider_id: str) -> None:
    try:
        keyring.delete_password(TOKEN_SERVICE_NAME, _token_key(scope, provider_id))
    except keyring.errors.PasswordDeleteError:
        pass


def is_connected(scope: str, provider_id: str) -> bool:
    return load_tokens(scope, provider_id) is not None


def _client_secret(provider: OAuthProvider, creds: dict) -> str | None:
    if provider.client_secret_kind == "none":
        return None
    if provider.client_secret_kind == "apple_jwt":
        return _apple_client_secret(provider, creds)
    return creds.get("client_secret")


def _apple_client_secret(provider: OAuthProvider, creds: dict) -> str:
    """Apple doesn't accept a static client secret — it requires a short-lived
    ES256-signed JWT generated fresh from the .p8 private key downloaded once
    from the Apple Developer portal. See Apple's "Generate and Validate
    Tokens" documentation for the exact claim shape this mirrors.
    """
    import jwt  # PyJWT[crypto] — only imported when Apple sign-in is actually used

    team_id = creds.get("apple_team_id")
    key_id = creds.get("apple_key_id")
    private_key = creds.get("apple_private_key")
    if not (team_id and key_id and private_key):
        raise ValueError(
            "Apple sign-in needs the Team ID, Key ID, and .p8 private key from your Apple Developer account"
        )
    now = int(time.time())
    return jwt.encode(
        {
            "iss": team_id,
            "iat": now,
            "exp": now + 3600,
            "aud": "https://appleid.apple.com",
            "sub": creds["client_id"],
        },
        private_key,
        algorithm="ES256",
        headers={"kid": key_id},
    )


def _redirect_uri(scope: str, provider_id: str) -> str:
    """Must exactly match the FastAPI route actually listening for each
    scope's callback — main.py registers the "auth" one under an extra
    /oauth/ segment (/api/auth/oauth/...) but "apps" without it
    (/api/apps/.../callback). Kept as one function so the two never drift
    apart again."""
    if scope == "auth":
        return f"{REDIRECT_BASE}/api/auth/oauth/{provider_id}/callback"
    return f"{REDIRECT_BASE}/api/{scope}/{provider_id}/callback"


def build_authorize_url(scope: str, provider_id: str, provider: OAuthProvider) -> str:
    """`scope` is "apps" or "auth" — which half of oauth_registry.py this
    provider came from — kept distinct so a sign-in connection and a
    same-named app connection never share a token slot.
    """
    creds = app_credentials.get_credentials(provider_id)
    if not creds or not creds.get("client_id"):
        raise ValueError(f"No client ID set for {provider.label} yet — add it in Settings first")

    state = secrets.token_urlsafe(24)
    redirect_uri = _redirect_uri(scope, provider_id)
    params = {
        "client_id": creds["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
        **({"scope": " ".join(provider.scopes)} if provider.scopes else {}),
        **provider.extra_authorize_params,
    }
    pending = {"provider_id": provider_id, "scope": scope, "redirect_uri": redirect_uri}
    if provider.pkce:
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params["code_challenge"] = challenge
        params["code_challenge_method"] = "S256"
        pending["code_verifier"] = verifier
    _pending[state] = pending
    return f"{provider.authorize_url}?{urlencode(params)}"


async def exchange_code(provider: OAuthProvider, code: str, state: str) -> dict:
    pending = _pending.pop(state, None)
    if pending is None:
        raise ValueError("This connection link already expired or was already used — try connecting again")

    creds = app_credentials.get_credentials(pending["provider_id"]) or {}
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": pending["redirect_uri"],
        "client_id": creds.get("client_id"),
    }
    secret = _client_secret(provider, creds)
    if secret:
        data["client_secret"] = secret
    if "code_verifier" in pending:
        data["code_verifier"] = pending["code_verifier"]

    async with httpx.AsyncClient(timeout=20) as http:
        resp = await http.post(provider.token_url, data=data, headers={"Accept": "application/json"})
        if resp.status_code >= 400:
            raise ValueError(f"{provider.label} rejected the connection: {resp.text[:300]}")
        payload = resp.json()

    tokens = {
        "access_token": payload["access_token"],
        "refresh_token": payload.get("refresh_token"),
        "expires_at": time.time() + payload.get("expires_in", 3600),
        "raw_scope": payload.get("scope"),
        "id_token": payload.get("id_token"),
        # Exchanged directly from this desktop using the user's own BYOK
        # developer app — refresh_if_needed() uses the same path back.
        # Contrast with save_managed_tokens() below, used for the
        # Oculiz-mediated path (cloud_oauth.py), where refreshing has to
        # go back through the cloud service instead (it holds the secret).
        "managed": False,
    }
    save_tokens(pending["scope"], pending["provider_id"], tokens)
    return tokens


def save_managed_tokens(scope: str, provider_id: str, cloud_tokens: dict) -> dict:
    """Stores tokens obtained via the Oculiz-mediated path (cloud/oauth.py)
    in the exact same local slot BYOK tokens use — everything downstream
    (is_connected, load_tokens, connector code once it exists) works
    identically either way. Only refresh_if_needed() branches on how they
    got here, since a managed token's refresh has to go back through the
    cloud service (it holds the secret this desktop never sees)."""
    tokens = {
        "access_token": cloud_tokens["access_token"],
        "refresh_token": cloud_tokens.get("refresh_token"),
        "expires_at": time.time() + cloud_tokens.get("expires_in", 3600),
        "raw_scope": None,
        "id_token": cloud_tokens.get("id_token"),
        "managed": True,
    }
    save_tokens(scope, provider_id, tokens)
    return tokens


async def refresh_if_needed(scope: str, provider_id: str, provider: OAuthProvider) -> dict | None:
    tokens = load_tokens(scope, provider_id)
    if not tokens:
        return None
    if tokens["expires_at"] - time.time() > 60:
        return tokens
    if not tokens.get("refresh_token"):
        return tokens  # expired with nothing to refresh — caller should prompt reconnect

    if tokens.get("managed"):
        from . import cloud_oauth

        try:
            refreshed = await cloud_oauth.refresh(provider_id, tokens["refresh_token"])
        except RuntimeError:
            return tokens  # stale — let the caller decide whether to prompt reconnect
        tokens["access_token"] = refreshed["access_token"]
        tokens["expires_at"] = time.time() + refreshed.get("expires_in", 3600)
        tokens["refresh_token"] = refreshed.get("refresh_token", tokens["refresh_token"])
        save_tokens(scope, provider_id, tokens)
        return tokens

    creds = app_credentials.get_credentials(provider_id) or {}
    data = {
        "grant_type": "refresh_token",
        "refresh_token": tokens["refresh_token"],
        "client_id": creds.get("client_id"),
    }
    secret = _client_secret(provider, creds)
    if secret:
        data["client_secret"] = secret

    async with httpx.AsyncClient(timeout=20) as http:
        resp = await http.post(provider.token_url, data=data)
        if resp.status_code >= 400:
            return tokens  # stale — let the caller decide whether to prompt reconnect
        payload = resp.json()

    tokens["access_token"] = payload["access_token"]
    tokens["expires_at"] = time.time() + payload.get("expires_in", 3600)
    if payload.get("refresh_token"):
        tokens["refresh_token"] = payload["refresh_token"]
    save_tokens(scope, provider_id, tokens)
    return tokens
