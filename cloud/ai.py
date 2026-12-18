"""Oculiz AI — the assistant model built into Oculiz, free with a daily
allowance, so the app works the moment it's installed and signed in.

Identity is a Google sign-in (the managed OAuth flow in oauth.py): one
allowance per Google account, so fresh installs can't mint endless free
usage. The endpoint speaks the OpenAI chat-completions format (streaming,
images, tool calls), so the desktop companion and background jobs use it
with the same client code they use for OpenRouter — the master OpenRouter
key never leaves this service.

Limits (all overridable by environment):
  OCULIZ_FREE_DAILY_ASKS         30     asks per account per UTC day
  OCULIZ_FREE_DAILY_USD_CAP      0.15   spend per account per day, a backstop
  OCULIZ_FREE_GLOBAL_DAILY_USD   25     all free usage per day — the owner's
                                        circuit breaker
  OCULIZ_FREE_MODELS             fast, cheap vision models, first available wins

Weights: a companion/chat ask counts 1; a dictation clean-up 0.25; one step
of a background job 0.2 (a job is many small model calls).
Oculiz Pro tokens are accepted too and draw on the Pro allowance instead.
"""

from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import AsyncIterator

from . import config, db

OPENROUTER_CHAT = "https://openrouter.ai/api/v1/chat/completions"
FREE_DAILY_ASKS = config._env_float("OCULIZ_FREE_DAILY_ASKS", 30.0)
FREE_DAILY_USD_CAP = config._env_float("OCULIZ_FREE_DAILY_USD_CAP", 0.15)
FREE_GLOBAL_DAILY_USD = config._env_float("OCULIZ_FREE_GLOBAL_DAILY_USD", 25.0)
FREE_MODELS = [m.strip() for m in (config._env("OCULIZ_FREE_MODELS") or
                                    "anthropic/claude-haiku-5.5,openai/gpt-6-luna,google/gemini-3.8-flash").split(",")
               if m.strip()]
FREE_MAX_TOKENS = 2000
WEIGHTS = {"ask": 1.0, "dictation": 0.25, "agent": 0.2, "intent": 1.0,  # Part C: the intent call counts as one ask
           "engine": 1.0, "engine_quick": 0.2, "engine_hard": 1.0}  # the engine's planner and its fast decisions (the worker's prices)

# Tests swap this for an httpx.MockTransport.
upstream_transport = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_accounts (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_tokens (
    token TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES ai_accounts(id),
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_requests (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    weight REAL NOT NULL,
    model TEXT,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ai_requests_by_account ON ai_requests(account_id, ts);
"""


class AIError(RuntimeError):
    def __init__(self, message: str, status_code: int = 400, code: str = "error"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


@contextmanager
def _conn():
    with db._conn() as conn:  # same database, same transaction rules
        yield conn


def init() -> None:
    db.init()
    with _conn() as conn:
        conn.executescript(_SCHEMA)


# ---------------------------------------------------------------------------- accounts
def sign_in(email: str) -> dict:
    """A verified email (from Google sign-in) -> an account and a fresh
    device token. Signing in again on another device shares the allowance."""
    email = (email or "").strip().lower()
    if "@" not in email:
        raise AIError("Sign-in didn't return an email address.", 400)
    now = time.time()
    with _conn() as conn:
        row = conn.execute("SELECT id FROM ai_accounts WHERE email = ?", (email,)).fetchone()
        account_id = row["id"] if row else "acct_" + uuid.uuid4().hex[:20]
        if not row:
            conn.execute("INSERT INTO ai_accounts (id, email, created_at) VALUES (?, ?, ?)",
                         (account_id, email, now))
        token = "ocai_" + uuid.uuid4().hex + uuid.uuid4().hex
        conn.execute("INSERT INTO ai_tokens (token, account_id, created_at) VALUES (?, ?, ?)",
                     (token, account_id, now))
    return {"token": token, "email": email, "plan": "free"}


class Identity:
    def __init__(self, account_id: str, email: str | None, plan: str, pro=None):
        self.account_id = account_id
        self.email = email
        self.plan = plan  # "free" | "pro"
        self.pro = pro    # auth.ProIdentity for Pro tokens


def identify(authorization: str | None) -> Identity:
    if not authorization or not authorization.startswith("Bearer "):
        raise AIError("Sign in to Oculiz to use Oculiz AI.", 401, "signed_out")
    token = authorization.removeprefix("Bearer ").strip()
    if token.startswith("prok_"):
        from .auth import require_pro_token

        pro = require_pro_token(authorization)  # raises HTTPException on a bad token
        return Identity("pro:" + pro.customer_id, None, "pro", pro)
    with _conn() as conn:
        row = conn.execute(
            "SELECT a.id, a.email FROM ai_tokens t JOIN ai_accounts a ON a.id = t.account_id WHERE t.token = ?",
            (token,),
        ).fetchone()
    if not row:
        raise AIError("Your Oculiz sign-in expired. Sign in again in Settings.", 401, "signed_out")
    return Identity(row["id"], row["email"], "free")


# ---------------------------------------------------------------------------- allowance
def _day_start(now: float | None = None) -> float:
    d = datetime.fromtimestamp(now or time.time(), tz=timezone.utc)
    return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def usage_today(account_id: str) -> dict:
    with _conn() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(weight), 0) AS asks, COALESCE(SUM(cost_usd), 0) AS cost "
            "FROM ai_requests WHERE account_id = ? AND ts >= ?",
            (account_id, _day_start()),
        ).fetchone()
    return {"asks": float(row["asks"]), "cost_usd": float(row["cost"])}


def global_free_spend_today() -> float:
    with _conn() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) AS cost FROM ai_requests WHERE ts >= ? AND account_id NOT LIKE 'pro:%'",
            (_day_start(),),
        ).fetchone()
    return float(row["cost"])


def status(identity: Identity) -> dict:
    if identity.plan == "pro":
        return {"plan": "pro", "available": bool(identity.pro and identity.pro.subscription_active)}
    used = usage_today(identity.account_id)
    resets = _day_start() + 86400
    return {
        "plan": "free", "email": identity.email,
        "used_today": round(used["asks"], 2), "daily_limit": FREE_DAILY_ASKS,
        "remaining": max(0.0, round(FREE_DAILY_ASKS - used["asks"], 2)),
        "resets_at": resets, "available": used["asks"] < FREE_DAILY_ASKS,
    }


def check_allowance(identity: Identity, kind: str) -> None:
    if identity.plan == "pro":
        pro = identity.pro
        if not pro.subscription_active:
            raise AIError("Your Oculiz Pro subscription isn't active.", 402, "pro_inactive")
        from .auth import period_start_fallback

        spent = db.usage_this_period(pro.customer_id, pro.period_start or period_start_fallback())
        if spent["cost_usd"] >= config.PRO_MONTHLY_USD_ALLOWANCE:
            raise AIError("You've used this period's Oculiz Pro allowance.", 429, "quota_exceeded")
        return
    used = usage_today(identity.account_id)
    weight = WEIGHTS.get(kind, 1.0)
    if used["asks"] + weight > FREE_DAILY_ASKS + 1e-9:
        raise AIError(
            f"You've used today's {int(FREE_DAILY_ASKS)} free Oculiz AI asks. They come back at midnight UTC.",
            429, "quota_exceeded")
    if used["cost_usd"] >= FREE_DAILY_USD_CAP:
        raise AIError("You've reached today's free Oculiz AI limit. It resets at midnight UTC.", 429, "quota_exceeded")
    if global_free_spend_today() >= FREE_GLOBAL_DAILY_USD:
        raise AIError("Oculiz AI's free tier is resting for the rest of today. It's back at midnight UTC.",
                      503, "free_tier_paused")


def record(identity: Identity, kind: str, model: str, tokens_in: int, tokens_out: int, cost: float) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO ai_requests (id, account_id, ts, kind, weight, model, tokens_in, tokens_out, cost_usd) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, identity.account_id, time.time(), kind, WEIGHTS.get(kind, 1.0) if identity.plan == "free" else 0.0,
             model, tokens_in, tokens_out, cost),
        )
    if identity.plan == "pro":
        db.record_usage(identity.pro.customer_id, model, tokens_in, tokens_out, cost)


# ---------------------------------------------------------------------------- the model call
async def _choose_model(identity: Identity, requested: str | None) -> tuple[str, dict]:
    from .proxy import _priced_models

    models = {m["id"]: m for m in await _priced_models()}
    if identity.plan == "pro" and requested and requested in models:
        return requested, models[requested]
    for m in FREE_MODELS:
        if m in models:
            return m, models[m]
    raise AIError("Oculiz AI's model is unavailable right now. Try again shortly.", 503, "model_unavailable")


def _cost(pricing: dict, tokens_in: int, tokens_out: int) -> float:
    try:
        return float(pricing.get("prompt") or 0) * tokens_in + float(pricing.get("completion") or 0) * tokens_out
    except (TypeError, ValueError):
        return 0.0


async def chat_completions(identity: Identity, body: dict, kind: str):
    """Returns ("stream", async-iterator-of-bytes) or ("json", dict)."""
    if not config.proxy_configured():
        raise AIError("Oculiz AI isn't configured on this server yet (OCULIZ_MASTER_OPENROUTER_KEY).", 503,
                      "not_configured")
    kind = kind if kind in WEIGHTS else "ask"
    check_allowance(identity, kind)
    model, info = await _choose_model(identity, body.get("model"))
    payload = {k: v for k, v in body.items() if k not in ("model", "user")}
    payload["model"] = model
    if identity.plan == "free":
        payload["max_tokens"] = min(int(payload.get("max_tokens") or FREE_MAX_TOKENS), FREE_MAX_TOKENS)
    stream = bool(payload.get("stream"))
    if stream:
        payload["stream_options"] = {"include_usage": True}

    import httpx

    headers = {"Authorization": f"Bearer {config.OCULIZ_MASTER_OPENROUTER_KEY}",
               "HTTP-Referer": "https://oculiz.com", "X-OpenRouter-Title": "Oculiz"}
    client = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0), transport=upstream_transport)

    if not stream:
        try:
            r = await client.post(OPENROUTER_CHAT, json=payload, headers=headers)
        finally:
            await client.aclose()
        if r.status_code >= 400:
            raise AIError(f"Oculiz AI's provider returned an error ({r.status_code}).", 502, "upstream_error")
        data = r.json()
        usage = data.get("usage") or {}
        record(identity, kind, model, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0),
               _cost(info.get("pricing") or {}, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)))
        data["model"] = "oculiz-ai"
        return "json", data

    req = client.build_request("POST", OPENROUTER_CHAT, json=payload, headers=headers)
    resp = await client.send(req, stream=True)
    if resp.status_code >= 400:
        await resp.aread()
        await resp.aclose()
        await client.aclose()
        raise AIError(f"Oculiz AI's provider returned an error ({resp.status_code}).", 502, "upstream_error")

    async def relay() -> AsyncIterator[bytes]:
        usage = {}
        try:
            async for line in resp.aiter_lines():
                if line.startswith("data: ") and line[6:].strip() not in ("", "[DONE]"):
                    try:
                        chunk = json.loads(line[6:])
                        if chunk.get("usage"):
                            usage = chunk["usage"]
                        chunk["model"] = "oculiz-ai"
                        line = "data: " + json.dumps(chunk)
                    except json.JSONDecodeError:
                        pass
                yield (line + "\n").encode("utf-8")
        finally:
            await resp.aclose()
            await client.aclose()
            tin, tout = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
            record(identity, kind, model, tin, tout, _cost(info.get("pricing") or {}, tin, tout))

    return "stream", relay()
