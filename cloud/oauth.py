"""Oculiz-mediated OAuth: the same OAuth 2.0 dance backend/oauth_engine.py
already does, except the confidential client secret is Oculiz's OWN
(configured here, never on a user's machine) instead of something each
user has to register and paste in themselves.

Reuses backend/oauth_registry.py's provider definitions directly (same
endpoints, scopes, PKCE flags) rather than redefining them — one source of
truth for "what Google Workspace's OAuth actually looks like" whether the
exchange happens on a user's desktop (BYOK) or here (Oculiz-managed).

Flow (two redirect hops, both through the system browser, never an in-app
webview):
  1. Desktop calls GET /oauth/{scope}/{provider_id}/start?redirect=<its own
     loopback callback> -> gets back the real provider's authorize URL,
     with THIS service's own callback as the redirect_uri (pre-registered
     with the provider, so it has to be static — a desktop's 127.0.0.1
     port can't be pre-registered with most providers, which is the other
     reason this needs a hop).
  2. Provider redirects here with a code. We exchange it using Oculiz's
     secret, resolve identity (auth scope) or just keep the tokens (apps
     scope), and redirect the browser a SECOND time to the desktop's own
     loopback, carrying a short-lived opaque `ref` — never raw tokens in a
     URL, which would land in browser history.
  3. Desktop's loopback handler calls GET /oauth/{scope}/{provider_id}/
     resolve?ref=... to fetch the actual result once, then acts on it
     locally exactly as it already does for the BYOK path (upsert the
     local account, or store the app connection).
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from pathlib import Path

import httpx

from . import config

# Reuses the exact same provider definitions the desktop's BYOK path uses —
# see backend/oauth_registry.py's own docstring for why each entry is a
# real, non-mocked provider.
from backend.oauth_registry import APP_REGISTRY, AUTH_PROVIDERS, OAuthProvider

ALL_PROVIDERS: dict[str, OAuthProvider] = {**AUTH_PROVIDERS, **APP_REGISTRY}

_CREDENTIALS_PATH = Path(
    config._env("OCULIZ_OAUTH_CREDENTIALS_FILE", str(Path(__file__).resolve().parent / "oauth_credentials.json"))
)

# {provider_id: {"client_id": ..., "client_secret": ..., "apple_team_id": ...,
#                "apple_key_id": ..., "apple_private_key": ...}}
_credentials_cache: dict | None = None


def _load_credentials() -> dict:
    global _credentials_cache
    if _credentials_cache is not None:
        return _credentials_cache
    if _CREDENTIALS_PATH.exists():
        try:
            # utf-8-sig, not utf-8: several common Windows editors (Notepad
            # among them) save "UTF-8" with a leading BOM by default, which
            # plain utf-8 decoding doesn't strip — silently breaking
            # json.loads on an otherwise-valid file. -sig tolerates both.
            _credentials_cache = json.loads(_CREDENTIALS_PATH.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, OSError):
            _credentials_cache = {}
    else:
        _credentials_cache = {}
    return _credentials_cache


def reload_credentials() -> None:
    global _credentials_cache
    _credentials_cache = None


def managed_providers() -> list[str]:
    """Provider ids Oculiz has its own registered app for — these are the
    ones the desktop app can offer as a plain one-click "Connect"/"Sign in"
    with zero setup. Anything not in this list still works, via each
    user's own developer app (the existing BYOK path, unchanged)."""
    creds = _load_credentials()
    return [pid for pid, c in creds.items() if c.get("client_id") and pid in ALL_PROVIDERS]


def _creds_for(provider_id: str) -> dict:
    creds = _load_credentials().get(provider_id)
    if not creds or not creds.get("client_id"):
        raise OAuthNotManaged(
            f"Oculiz doesn't have its own registered app for '{provider_id}' yet — "
            "this provider still needs a user-supplied developer app (Settings > Connect Apps)."
        )
    return creds


class OAuthNotManaged(RuntimeError):
    pass


class OAuthMediationError(RuntimeError):
    pass


def _client_secret(provider: OAuthProvider, creds: dict) -> str | None:
    if provider.client_secret_kind == "none":
        return None
    if provider.client_secret_kind == "apple_jwt":
        return _apple_client_secret(provider, creds)
    return creds.get("client_secret")


def _apple_client_secret(provider: OAuthProvider, creds: dict) -> str:
    import jwt  # PyJWT[crypto]

    team_id, key_id, private_key = creds.get("apple_team_id"), creds.get("apple_key_id"), creds.get("apple_private_key")
    if not (team_id and key_id and private_key):
        raise OAuthMediationError("Apple sign-in credentials are incomplete on this deployment.")
    now = int(time.time())
    return jwt.encode(
        {"iss": team_id, "iat": now, "exp": now + 3600, "aud": "https://appleid.apple.com", "sub": creds["client_id"]},
        private_key, algorithm="ES256", headers={"kid": key_id},
    )


# state -> {desktop_redirect, scope, provider_id, code_verifier?}. In-memory,
# same reasoning as backend/oauth_engine.py's own _pending: a single-process
# service, a few-minutes-long flow, self-cleans on restart.
_pending: dict[str, dict] = {}
# ref -> {"result": {...}, "created_at": ...}. One-shot: resolve() consumes it.
_results: dict[str, dict] = {}
_RESULT_TTL_S = 300


def start(scope: str, provider_id: str, desktop_redirect: str) -> str:
    provider = ALL_PROVIDERS.get(provider_id)
    if not provider:
        raise ValueError(f"unknown provider: {provider_id}")
    creds = _creds_for(provider_id)

    state = secrets.token_urlsafe(24)
    redirect_uri = f"{config.PUBLIC_BASE_URL}/oauth/{scope}/{provider_id}/callback"
    params = {
        "client_id": creds["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
        **({"scope": " ".join(provider.scopes)} if provider.scopes else {}),
        **provider.extra_authorize_params,
    }
    pending = {"desktop_redirect": desktop_redirect, "scope": scope, "provider_id": provider_id,
               "redirect_uri": redirect_uri}
    if provider.pkce:
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params["code_challenge"] = challenge
        params["code_challenge_method"] = "S256"
        pending["code_verifier"] = verifier
    _pending[state] = pending

    from urllib.parse import urlencode

    return f"{provider.authorize_url}?{urlencode(params)}"


async def handle_callback(scope: str, provider_id: str, code: str, state: str, error: str) -> str:
    """Returns the desktop's own redirect URL (with ?ref=... or ?error=...
    appended) — the FastAPI route just 302s the browser there."""
    pending = _pending.pop(state, None)
    if pending is None or pending["provider_id"] != provider_id or pending["scope"] != scope:
        return _error_redirect(None, "This sign-in link already expired — please try again.")

    desktop_redirect = pending["desktop_redirect"]
    if error:
        return _error_redirect(desktop_redirect, f"{provider_id} sign-in was cancelled.")

    try:
        provider = ALL_PROVIDERS[provider_id]
        creds = _creds_for(provider_id)
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": pending["redirect_uri"],
            "client_id": creds["client_id"],
        }
        secret = _client_secret(provider, creds)
        if secret:
            data["client_secret"] = secret
        if "code_verifier" in pending:
            data["code_verifier"] = pending["code_verifier"]

        async with httpx.AsyncClient(timeout=20) as http:
            resp = await http.post(provider.token_url, data=data, headers={"Accept": "application/json"})
            if resp.status_code >= 400:
                raise OAuthMediationError(f"{provider.label} rejected the connection: {resp.text[:200]}")
            tokens = resp.json()

        result: dict = {"tokens": {
            "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token"),
            "expires_in": tokens.get("expires_in", 3600),
            "id_token": tokens.get("id_token"),
        }}
        if scope == "auth":
            result["identity"] = await _resolve_identity(provider_id, provider, result["tokens"])

    except Exception as e:  # noqa: BLE001 — message shown to the user via the resolve() error field
        return _error_redirect(desktop_redirect, str(e))

    ref = secrets.token_urlsafe(24)
    _results[ref] = {"result": result, "created_at": time.time()}
    return f"{desktop_redirect}?ref={ref}"


async def _resolve_identity(provider_id: str, provider: OAuthProvider, tokens: dict) -> dict:
    if provider_id == "google":
        async with httpx.AsyncClient(timeout=15) as http:
            resp = await http.get(provider.userinfo_url, headers={"Authorization": f"Bearer {tokens['access_token']}"})
            resp.raise_for_status()
            data = resp.json()
        return {"email": data["email"], "display_name": data.get("name") or data["email"].split("@")[0],
                "avatar_url": data.get("picture")}
    if provider_id == "apple":
        id_token = tokens.get("id_token")
        if not id_token:
            raise OAuthMediationError("Apple didn't return an id_token with this sign-in")
        import jwt
        from jwt import PyJWKClient

        jwk_client = PyJWKClient("https://appleid.apple.com/auth/keys")
        signing_key = jwk_client.get_signing_key_from_jwt(id_token)
        claims = jwt.decode(id_token, signing_key.key, algorithms=["RS256"], options={"verify_aud": False})
        email = claims.get("email")
        if not email:
            raise OAuthMediationError("Apple didn't return an email for this sign-in")
        return {"email": email, "display_name": email.split("@")[0], "avatar_url": None}
    raise OAuthMediationError(f"no identity resolver for {provider_id}")


def _error_redirect(desktop_redirect: str | None, message: str) -> str:
    if not desktop_redirect:
        return f"about:blank#error={message}"
    from urllib.parse import quote

    return f"{desktop_redirect}?error={quote(message)}"


def resolve(ref: str) -> dict:
    """One-shot: the result is gone after this call, so a refreshed/re-
    visited callback page can never replay a stale sign-in."""
    entry = _results.pop(ref, None)
    if entry is None:
        raise OAuthMediationError("This connection reference is unknown or already used.")
    if time.time() - entry["created_at"] > _RESULT_TTL_S:
        raise OAuthMediationError("This connection took too long to complete — please try again.")
    return entry["result"]


async def refresh_app_token(provider_id: str, refresh_token: str) -> dict:
    """Used later by the desktop app to refresh an app-connector's access
    token without needing Oculiz's secret itself — see PRO_TIER.md-style
    reasoning: the secret never leaves this service, only short-lived
    access tokens do."""
    provider = ALL_PROVIDERS.get(provider_id)
    if not provider:
        raise ValueError(f"unknown provider: {provider_id}")
    creds = _creds_for(provider_id)
    data = {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": creds["client_id"]}
    secret = _client_secret(provider, creds)
    if secret:
        data["client_secret"] = secret

    async with httpx.AsyncClient(timeout=20) as http:
        resp = await http.post(provider.token_url, data=data)
        if resp.status_code >= 400:
            raise OAuthMediationError(f"{provider.label} refresh failed: {resp.text[:200]}")
        payload = resp.json()
    return {
        "access_token": payload["access_token"],
        "refresh_token": payload.get("refresh_token", refresh_token),
        "expires_in": payload.get("expires_in", 3600),
    }
