"""Sign in with ChatGPT — use your own ChatGPT plan (Go, Plus, Pro, Business)
inside Oculiz, through OpenAI's official "Sign in with ChatGPT" (SIWC).

OAuth 2.0 authorization code + PKCE in the system browser, with a loopback
redirect to this backend (http://127.0.0.1:7842/auth/callback). First
sign-in registers Oculiz as an app on the user's account
(client_id=dynamic_agent_client); the client id OpenAI issues is kept and
reused afterwards. Plan usage needs the extra scopes
`offline_access resource.invoke chatgpt.tokens.use.direct` with
resource=https://api.openai.com/v1; if the user doesn't grant them, Oculiz
keeps the sign-in but can't use the plan.

Tokens (access ~1 h, refresh 30 days, rotating) are stored DPAPI-encrypted
(see secure_store.py). Inference goes to the Responses API
(see clients/chatgpt_client.py).

Distribution note: OpenAI offers plan usage to open-source and personal
local projects and to selected apps; a commercial app needs OpenAI's
approval (https://openai.com/form/sign-in-with-chatgpt-interest/).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
import time
import uuid
from urllib.parse import urlencode

import httpx

from . import secure_store
from . import settings as app_settings

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
DISCOVERY_URL = f"{ISSUER}/.well-known/openid-configuration"
API_BASE = "https://api.openai.com/v1"
RESOURCE = API_BASE
REDIRECT_URI = "http://127.0.0.1:7842/auth/callback"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
USAGE_URL = "https://chatgpt.com/settings/usage"
APP_NAME = "Oculiz"
STORE_KEY = "chatgpt"

_pending: dict[str, dict] = {}  # state -> {verifier, nonce, created}
_refresh_lock = asyncio.Lock()
_models_cache: tuple[float, list[str]] | None = None


class ChatGPTAuthError(RuntimeError):
    pass


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _host_id() -> str:
    """Unique per install, persisted before the first sign-in."""
    s = app_settings.load_all()
    hid = s.get("chatgpt_host_id")
    if not hid:
        hid = f"urn:uuid:{uuid.uuid4()}"
        app_settings.save_raw({"chatgpt_host_id": hid})
    return hid


def start_signin() -> str:
    """The URL to open in the user's browser."""
    verifier = _b64url(secrets.token_bytes(48))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    now = time.time()
    for k in [k for k, v in _pending.items() if now - v["created"] > 900]:
        _pending.pop(k, None)
    _pending[state] = {"verifier": verifier, "nonce": nonce, "created": now}
    stored = secure_store.load(STORE_KEY) or {}
    client_id = app_settings.load_all().get("chatgpt_client_id") or stored.get("client_id")
    params = {
        "response_type": "code",
        "client_id": client_id or "dynamic_agent_client",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "ext_agent_host_id": _host_id(),
    }
    if not client_id:
        params["agent_name_hint"] = APP_NAME
    if stored.get("id_token"):
        params["id_token_hint"] = stored["id_token"]
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def _verify_id_token(id_token: str, client_id: str, nonce: str) -> dict:
    import jwt

    try:
        key = jwt.PyJWKClient(JWKS_URL).get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(id_token, key=key, algorithms=["RS256", "ES256"], audience=client_id, issuer=ISSUER)
    except Exception as e:
        raise ChatGPTAuthError(f"ChatGPT sign-in couldn't be verified ({e}).") from e
    if claims.get("nonce") != nonce:
        raise ChatGPTAuthError("ChatGPT sign-in couldn't be verified (nonce mismatch).")
    return claims


async def finish_signin(code: str, state: str, client_id: str, scope: str) -> dict:
    pending = _pending.pop(state, None)
    if not pending:
        raise ChatGPTAuthError("This sign-in link expired. Start again from Oculiz.")
    if not client_id:
        raise ChatGPTAuthError("OpenAI didn't return an app id for Oculiz.")
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(TOKEN_URL, data={
            "grant_type": "authorization_code", "client_id": client_id, "code": code,
            "code_verifier": pending["verifier"], "redirect_uri": REDIRECT_URI, "resource": RESOURCE,
        })
    if r.status_code >= 400:
        raise ChatGPTAuthError(f"ChatGPT sign-in failed ({r.status_code}): {r.text[:200]}")
    tokens = r.json()
    claims = await asyncio.to_thread(_verify_id_token, tokens.get("id_token", ""), client_id, pending["nonce"])
    granted = (tokens.get("scope") or scope or "").replace("+", " ").split()
    record = {
        "client_id": client_id,
        "access_token": tokens["access_token"],
        "refresh_token": tokens.get("refresh_token"),
        "expires_at": time.time() + int(tokens.get("expires_in") or 3600),
        "id_token": tokens.get("id_token"),
        "email": claims.get("email"),
        "name": claims.get("name"),
        "plan_usage": PLAN_SCOPE in granted,
    }
    secure_store.save(STORE_KEY, record)
    app_settings.save_raw({"chatgpt_client_id": client_id})
    global _models_cache
    _models_cache = None
    return public(record)


def public(record: dict | None) -> dict:
    if not record:
        return {"connected": False}
    return {"connected": True, "email": record.get("email"), "name": record.get("name"),
            "plan_usage": bool(record.get("plan_usage")), "usage_url": USAGE_URL}


def status() -> dict:
    return public(secure_store.load(STORE_KEY))


def is_connected() -> bool:
    rec = secure_store.load(STORE_KEY)
    return bool(rec and rec.get("plan_usage") and rec.get("refresh_token"))


async def access_token() -> str:
    """A valid access token, refreshed when it's about to expire."""
    async with _refresh_lock:
        rec = secure_store.load(STORE_KEY)
        if not rec:
            raise ChatGPTAuthError("Sign in with ChatGPT in Settings → Connect AI.")
        if rec.get("expires_at", 0) - time.time() > 120:
            return rec["access_token"]
        if not rec.get("refresh_token"):
            raise ChatGPTAuthError("Your ChatGPT sign-in expired. Sign in again in Settings → Connect AI.")
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(TOKEN_URL, data={
                "grant_type": "refresh_token", "client_id": rec["client_id"],
                "refresh_token": rec["refresh_token"], "resource": RESOURCE,
            })
        if r.status_code >= 400:
            err = ""
            try:
                err = r.json().get("error", "")
            except ValueError:
                pass
            if err in ("invalid_grant", "refresh_token_expired", "refresh_token_reused", "invalid_client"):
                secure_store.delete(STORE_KEY)
            raise ChatGPTAuthError("Your ChatGPT sign-in expired. Sign in again in Settings → Connect AI.")
        t = r.json()
        rec["access_token"] = t["access_token"]
        rec["refresh_token"] = t.get("refresh_token") or rec["refresh_token"]
        rec["expires_at"] = time.time() + int(t.get("expires_in") or 3600)
        secure_store.save(STORE_KEY, rec)
        return rec["access_token"]


async def models() -> list[str]:
    """Models this plan can use, from OpenAI (ids change; never hardcoded)."""
    global _models_cache
    if _models_cache and time.time() - _models_cache[0] < 600:
        return _models_cache[1]
    token = await access_token()
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(f"{API_BASE}/models", headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        return _models_cache[1] if _models_cache else []
    data = r.json().get("data") or []
    ids = [m["id"] for m in data if m.get("id") and m.get("visibility", "list") == "list"]
    _models_cache = (time.time(), ids)
    return ids


def pick_fast(ids: list[str]) -> str:
    """A quick model for the companion (it talks back in real time)."""
    for hint in ("luna", "mini", "flash", "nano"):
        for m in ids:
            if hint in m:
                return m
    return ids[0] if ids else ""


def pick_best(ids: list[str]) -> str:
    for hint in ("sol", "astra"):
        for m in ids:
            if hint in m and "pro" not in m:
                return m
    return ids[0] if ids else ""


async def sign_out() -> None:
    rec = secure_store.load(STORE_KEY)
    secure_store.delete(STORE_KEY)
    if not rec or not rec.get("refresh_token"):
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            disc = (await client.get(DISCOVERY_URL)).json()
            url = disc.get("revocation_endpoint")
            if url:
                await client.post(url, data={"token": rec["refresh_token"], "client_id": rec["client_id"],
                                             "token_type_hint": "refresh_token"})
    except Exception:
        pass
