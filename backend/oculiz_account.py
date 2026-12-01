"""The user's Oculiz account, through the Oculiz server.

Install and go: on first launch this PC quietly gets a *guest pass* (a token
kept in Windows Credential Manager), so the built-in Oculiz AI works with no
sign-in and no key. Signing in with Google swaps the guest pass for a real
account (same allowance, kept across PCs); Pro unlocks more asks and
Connect Apps. Google sign-in flow:
  1. open  {server}/auth/google/start?return=<this app's callback> in the browser
  2. Google -> server -> browser lands on http://127.0.0.1:7842/auth/oculiz/callback?ref=...
  3. we swap the one-time ref for the token (POST {server}/auth/resolve)
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from urllib.parse import urlencode

import httpx
import keyring

from . import settings as app_settings

SERVICE = "oculiz"
TOKEN_NAME = "oculiz_account_token"
DEFAULT_SERVER = "https://oculiz-server.oculiz-server.workers.dev"
CALLBACK = "http://127.0.0.1:7842/auth/oculiz/callback"

_status_cache: tuple[float, dict] | None = None


class AccountError(RuntimeError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def server_url() -> str:
    return (os.environ.get("OCULIZ_SERVER_URL") or DEFAULT_SERVER).rstrip("/")


def get_token() -> str | None:
    try:
        return keyring.get_password(SERVICE, TOKEN_NAME)
    except Exception:
        return None


def has_token() -> bool:
    """True when the built-in Oculiz AI can be used (guest pass or account)."""
    return bool(get_token())


def _profile() -> dict:
    return app_settings.load_all().get("oculiz_account") or {}


def is_guest() -> bool:
    return _profile().get("plan") == "guest"


def signed_in() -> bool:
    """Signed in with Google (not just a guest pass)."""
    return has_token() and not is_guest()


def plan() -> str:
    return _profile().get("plan") or ("guest" if not has_token() else "free")


_guest_lock: asyncio.Lock | None = None
_guest_failed_at = 0.0
_guest_error = ""  # why the last guest pass couldn't be had (shown to the user)


def guest_error() -> str:
    return _guest_error


async def ensure_guest() -> bool:
    """Whether Oculiz's own AI can be used on this PC right now: only when
    someone is signed in. (Oculiz used to hand out anonymous guest passes;
    an account is required now, and an old guest pass counts as signed out.)"""
    return signed_in()


def signin_url() -> str:
    return f"{server_url()}/auth/google/start?" + urlencode({"return": CALLBACK})


async def resolve(ref: str) -> dict:
    """Swap the one-time ref from the browser for the sign-in token."""
    global _status_cache
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(f"{server_url()}/auth/resolve", json={"ref": ref})
    except httpx.HTTPError as e:
        raise AccountError(f"Couldn't reach Oculiz's server ({e.__class__.__name__}).", 503) from e
    body = r.json() if r.content else {}
    if r.status_code >= 400 or not body.get("token"):
        raise AccountError(body.get("detail") or "Sign-in didn't finish. Try again.", r.status_code)
    if is_guest():
        await _server_signout(get_token())
    keyring.set_password(SERVICE, TOKEN_NAME, body["token"])
    app_settings.save_raw({"oculiz_account": {"email": body.get("email", ""), "name": body.get("name", ""),
                                              "plan": body.get("plan", "free")}})
    _status_cache = None
    return {"email": body.get("email", ""), "name": body.get("name", "")}


async def status(force: bool = False) -> dict:
    """Account state (guest / signed in / Pro) plus today's Oculiz AI allowance."""
    global _status_cache
    if not force and _status_cache and time.time() - _status_cache[0] < 60:
        return _status_cache[1]
    token = get_token()
    if not token or is_guest():
        return {"signed_in": False, "guest": False, "ai_ready": False, "server": server_url(), "needs_sign_in": True}
    profile = _profile()
    out = {"email": profile.get("email", ""), "name": profile.get("name", ""),
           "plan": profile.get("plan", "free"), "server": server_url()}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"{server_url()}/ai/status", headers={"Authorization": f"Bearer {token}"})
        if r.status_code == 401:
            # Pass no longer valid (e.g. removed on the server): start over quietly.
            sign_out_local()
            return {"signed_in": False, "guest": False, "ai_ready": False, "server": server_url(), "expired": True,
                    "needs_sign_in": True}
        if r.status_code < 400:
            data = r.json()
            out.update({k: v for k, v in data.items() if k in (
                "daily_limit", "used_today", "left_today", "plan", "email", "name", "credits_limit", "credits_used",
                "credits_left", "period", "resets_at", "daily_cap", "daily_left", "daily_resets_at")})
            if out.get("plan") != profile.get("plan"):
                app_settings.save_raw({"oculiz_account": {**profile, "plan": out["plan"]}})
    except httpx.HTTPError:
        out["offline"] = True
    out["guest"] = out.get("plan") == "guest"
    out["signed_in"] = not out["guest"]
    out["pro"] = out.get("plan") == "pro"
    out["ai_ready"] = True
    _status_cache = (time.time(), out)
    return out


def sign_out_local() -> None:
    global _status_cache
    try:
        keyring.delete_password(SERVICE, TOKEN_NAME)
    except Exception:
        pass
    app_settings.save_raw({"oculiz_account": None})
    _status_cache = None


async def _server_signout(token: str | None) -> None:
    if not token:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            await c.post(f"{server_url()}/auth/signout", headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError:
        pass


async def sign_out() -> None:
    """Sign out of Oculiz on this PC. Nothing that needs the account works
    until someone signs in again (the app shows the sign-in screen)."""
    await _server_signout(get_token())
    sign_out_local()


# ---------------------------------------------------------------------------- email + password
def _secret(email: str, password: str) -> str:
    """The password, stretched on this PC (scrypt, salted with the email) before
    it's sent anywhere. The server hashes it again with its own salt."""
    import hashlib

    return hashlib.scrypt(password.encode("utf-8"), salt=b"oculiz-v1:" + email.strip().lower().encode("utf-8"),
                          n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32).hex()


async def _post(path: str, body: dict, *, auth: bool = True, method: str = "POST") -> dict:
    headers = {}
    token = get_token()
    if auth and token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.request(method, f"{server_url()}{path}", json=body if method != "GET" else None, headers=headers)
    except httpx.HTTPError as e:
        raise AccountError(f"Couldn't reach Oculiz's server ({e.__class__.__name__}).", 503) from e
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise AccountError(data.get("detail") or f"Oculiz's server said {r.status_code}.", r.status_code)
    return data


def _keep(data: dict) -> dict:
    """Store a new sign-in from the server and cache the profile on this PC."""
    global _status_cache
    if data.get("token"):
        keyring.set_password(SERVICE, TOKEN_NAME, data["token"])
    cached = {"email": data.get("email", ""), "name": data.get("name", ""), "plan": data.get("plan", "free"),
              "profile": data.get("profile") or {}, "auth": data.get("auth") or {}}
    app_settings.save_raw({"oculiz_account": cached})
    _status_cache = None
    return {k: v for k, v in data.items() if k != "token"}


async def email_signup(email: str, password: str, name: str = "") -> dict:
    if len(password) < 8:
        raise AccountError("Choose a password of at least 8 characters.", 400)
    await ensure_guest()  # sign-up upgrades this PC's guest pass, keeping today's usage
    secret = await asyncio.to_thread(_secret, email, password)
    return _keep(await _post("/auth/email/signup", {"email": email, "name": name, "secret": secret}))


async def email_signin(email: str, password: str) -> dict:
    secret = await asyncio.to_thread(_secret, email, password)
    return _keep(await _post("/auth/email/signin", {"email": email, "secret": secret}))


async def email_recover(email: str, recovery_code: str, new_password: str) -> dict:
    if len(new_password) < 8:
        raise AccountError("Choose a password of at least 8 characters.", 400)
    secret = await asyncio.to_thread(_secret, email, new_password)
    return _keep(await _post("/auth/email/recover", {"email": email, "recovery_code": recovery_code, "secret": secret},
                             auth=False))


# ---------------------------------------------------------------------------- profile
def cached_profile() -> dict:
    return _profile().get("profile") or {}


async def get_profile(refresh: bool = True) -> dict:
    """The account's profile (from the server, cached on this PC)."""
    await ensure_guest()
    if refresh and get_token():
        try:
            data = await _post("/account/profile", {}, method="GET")
            cur = _profile()
            app_settings.save_raw({"oculiz_account": {**cur, "email": data.get("email", ""), "name": data.get("name", ""),
                                                      "plan": data.get("plan", cur.get("plan", "free")),
                                                      "profile": data.get("profile") or {}, "auth": data.get("auth") or {}}})
            return data
        except AccountError:
            pass
    cur = _profile()
    return {"email": cur.get("email", ""), "name": cur.get("name", ""), "plan": cur.get("plan", ""),
            "profile": cur.get("profile") or {}, "auth": cur.get("auth") or {}, "offline": True}


async def save_profile(changes: dict) -> dict:
    await ensure_guest()
    cur = _profile()
    local = {**(cur.get("profile") or {}), **{k: v for k, v in changes.items() if k != "onboarded"}}
    if changes.get("onboarded"):
        local.setdefault("onboarded_at", time.strftime("%Y-%m-%dT%H:%M:%S"))
    try:
        data = await _post("/account/profile", changes, method="PUT")
        local = data.get("profile") or local
    except AccountError as e:
        if e.status in (400, 403):
            raise  # a real answer from the server (e.g. under 13)
    app_settings.save_raw({"oculiz_account": {**cur, "profile": local}})
    return {"profile": local}


async def delete_account() -> None:
    """Delete the Oculiz account on the server (and its app connections), then
    start over as a guest on this PC."""
    await _post("/account", {}, method="DELETE")
    sign_out_local()
    await ensure_guest()
