"""Oculiz cloud service — the hosted Pro-tier backend.

This is a SEPARATE service from backend/main.py (the local desktop
sidecar). It runs on real infrastructure Oculiz controls (not a user's
machine), because it's the only thing allowed to hold two kinds of secret:
the master model-access key (billing.py/proxy.py) and Oculiz's own OAuth
client secrets for sign-in and app connections (oauth.py) — so a user
never has to register their own Google/Microsoft/Slack/etc. developer app
just to click "Sign in with Google" or "Connect Gmail". The desktop app
talks to it over HTTPS for: starting a Pro upgrade, checking Pro status,
proxying a completion request, and mediating any OAuth flow Oculiz has its
own registered app for (see oauth.py — providers without one fall back to
each user's own developer app, exchanged directly from their desktop,
unchanged from before this existed).

Run locally for development:
    uvicorn cloud.main:app --port 7900 --reload
(from the D:\\Oculiz repo root, so the `backend.clients.openrouter_client`
import in proxy.py resolves.)

See cloud/README.md for environment variables and real deployment notes.
"""

from __future__ import annotations

import os

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel

from . import ai, billing, config, db, oauth, proxy, waitlist
from .auth import ProIdentity, require_pro_token

app = FastAPI(title="Oculiz Cloud")

# The marketing site (oculiz.com) calls /waitlist/* straight from the browser.
# Only those origins get CORS; the desktop app talks to this service server-side
# and needs none. Comma-separated, e.g. OCULIZ_SITE_ORIGINS=https://oculiz.com,https://www.oculiz.com
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("OCULIZ_SITE_ORIGINS", "https://oculiz.com,https://www.oculiz.com").split(",") if o.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.include_router(waitlist.router)


@app.on_event("startup")
def _startup() -> None:
    db.init()
    ai.init()
    waitlist.init()


@app.get("/healthz")
def healthz() -> dict:
    return {
        "ok": True,
        "billing_configured": config.billing_configured(),
        "proxy_configured": config.proxy_configured(),
        "free_ai": {"daily_asks": ai.FREE_DAILY_ASKS, "models": ai.FREE_MODELS},
    }


# --- Checkout -----------------------------------------------------------------

class CheckoutStartRequest(BaseModel):
    success_url: str  # the desktop app's own loopback callback, e.g. http://127.0.0.1:7842/api/pro/callback
    cancel_url: str
    email: str | None = None


@app.post("/pro/checkout/start")
def checkout_start(body: CheckoutStartRequest) -> dict:
    try:
        url = billing.start_checkout(body.success_url, body.cancel_url, body.email)
    except billing.BillingNotConfigured as e:
        raise HTTPException(503, str(e))
    except billing.BillingError as e:
        raise HTTPException(400, str(e))
    return {"checkout_url": url}


@app.get("/pro/checkout/resolve")
def checkout_resolve(session_id: str) -> dict:
    """Called by the desktop app's own /api/pro/callback right after Stripe
    redirects the user's browser there — never called directly by the
    browser itself, so the resulting Pro token never touches a web page."""
    try:
        token = billing.resolve_checkout(session_id)
    except billing.BillingNotConfigured as e:
        raise HTTPException(503, str(e))
    except billing.BillingError as e:
        raise HTTPException(400, str(e))
    return {"pro_token": token}


# --- Status ---------------------------------------------------------------

@app.get("/pro/status")
def pro_status(identity: ProIdentity = Depends(require_pro_token)) -> dict:
    from .auth import period_start_fallback

    period_start = identity.period_start or period_start_fallback()
    usage = db.usage_this_period(identity.customer_id, period_start)
    sub = db.get_subscription(identity.customer_id)
    return {
        "active": identity.subscription_active,
        "status": sub["status"] if sub else "none",
        "current_period_end": sub["current_period_end"] if sub else None,
        "usage_this_period": usage,
        "monthly_allowance_usd": config.PRO_MONTHLY_USD_ALLOWANCE,
    }


@app.post("/pro/disconnect")
def pro_disconnect(authorization: str | None = None) -> dict:
    # Local-only convenience: the desktop app just forgets its stored
    # token; the underlying Stripe subscription is managed at
    # billing.stripe.com/p/login (a real customer portal link — see
    # cloud/README.md — not implemented as a first-class endpoint here
    # since it needs no server-side logic beyond that portal URL).
    return {"ok": True}


# --- Proxy -------------------------------------------------------------------

class ProxyCompleteRequest(BaseModel):
    model: str
    messages: list[dict]
    system: str | None = None
    images_b64: list[str] | None = None


@app.post("/pro/proxy/complete")
async def proxy_complete(body: ProxyCompleteRequest, identity: ProIdentity = Depends(require_pro_token)):
    async def gen():
        try:
            async for line in proxy.stream_complete(
                identity, body.model, body.messages, body.system, body.images_b64
            ):
                yield line
        except proxy.ProxyError as e:
            import json as _json
            yield _json.dumps({"error": e.message, "quota_exceeded": e.quota_exceeded}) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.get("/pro/models")
async def pro_models(_identity: ProIdentity = Depends(require_pro_token)) -> dict:
    models = await proxy.available_models()
    return {"models": [
        {"id": m["id"], "name": m["name"], "free": m["free"], "vision": m["vision"], "context": m["context"]}
        for m in models
    ]}


# --- Webhook -----------------------------------------------------------------

@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request) -> dict:
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    try:
        result = billing.handle_webhook(payload, sig)
    except billing.BillingError as e:
        raise HTTPException(400, str(e))
    return result


# --- OAuth mediation (sign-in + app connections) ------------------------------
# scope is "auth" (Sign in with Google/Apple) or "apps" (Connect Apps — Gmail,
# Excel, Slack, ...) — same split backend/oauth_registry.py already uses.

@app.get("/oauth/managed")
def oauth_managed() -> dict:
    """Which provider ids Oculiz has its own registered app for right now —
    the desktop app uses this to decide, per provider, whether to offer a
    plain one-click connect or fall back to its existing BYOK credential
    paste-in UI."""
    return {"providers": oauth.managed_providers()}


@app.get("/oauth/{scope}/{provider_id}/start")
def oauth_start(scope: str, provider_id: str, redirect: str) -> dict:
    if scope not in ("auth", "apps"):
        raise HTTPException(404, "unknown scope")
    try:
        url = oauth.start(scope, provider_id, redirect)
    except oauth.OAuthNotManaged as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"authorize_url": url}


@app.get("/oauth/{scope}/{provider_id}/callback")
async def oauth_callback(scope: str, provider_id: str, code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    if scope not in ("auth", "apps"):
        raise HTTPException(404, "unknown scope")
    target = await oauth.handle_callback(scope, provider_id, code, state, error)
    return RedirectResponse(target)


@app.get("/oauth/{scope}/{provider_id}/resolve")
def oauth_resolve(scope: str, provider_id: str, ref: str) -> dict:
    try:
        return oauth.resolve(ref)
    except oauth.OAuthMediationError as e:
        raise HTTPException(400, str(e))


@app.post("/oauth/apps/{provider_id}/refresh")
async def oauth_refresh(provider_id: str, body: dict) -> dict:
    refresh_token = body.get("refresh_token")
    if not refresh_token:
        raise HTTPException(400, "missing refresh_token")
    try:
        return await oauth.refresh_app_token(provider_id, refresh_token)
    except (oauth.OAuthNotManaged, oauth.OAuthMediationError) as e:
        raise HTTPException(400, str(e))


# --- Oculiz AI (built-in model; free daily allowance, or Pro) -------------------

from fastapi import Header  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402


def _ai_error(e: "ai.AIError") -> JSONResponse:
    # OpenAI-style error body, so OpenAI-compatible clients surface the message.
    return JSONResponse({"error": {"message": e.message, "code": e.code, "type": e.code}}, status_code=e.status_code)


class AISignInResolve(BaseModel):
    ref: str


@app.post("/ai/signin/resolve")
def ai_signin_resolve(body: AISignInResolve) -> dict:
    """After the managed Google sign-in (/oauth/auth/google/start ... callback),
    the desktop hands over the one-time ref; we read the verified email
    server-side and issue this device's Oculiz AI token."""
    try:
        result = oauth.resolve(body.ref)
    except oauth.OAuthMediationError as e:
        raise HTTPException(400, str(e))
    identity = (result or {}).get("identity") or {}
    try:
        return ai.sign_in(identity.get("email") or "")
    except ai.AIError as e:
        raise HTTPException(e.status_code, e.message)


@app.get("/ai/status")
def ai_status(authorization: str | None = Header(None)):
    try:
        return ai.status(ai.identify(authorization))
    except ai.AIError as e:
        return _ai_error(e)


@app.get("/ai/v1/models")
def ai_models() -> dict:
    return {"object": "list", "data": [{"id": "oculiz-ai", "object": "model", "owned_by": "oculiz"}]}


@app.post("/ai/v1/chat/completions")
async def ai_chat(request: Request, authorization: str | None = Header(None),
                  x_oculiz_kind: str | None = Header(None)):
    try:
        identity = ai.identify(authorization)
        body = await request.json()
        mode, result = await ai.chat_completions(identity, body, x_oculiz_kind or "ask")
    except ai.AIError as e:
        return _ai_error(e)
    if mode == "json":
        return result
    return StreamingResponse(result, media_type="text/event-stream", headers={"Cache-Control": "no-store"})


# --- Connected apps (Composio, through Oculiz's key) ------------------------------
# The desktop's "Connect Apps" in production: each signed-in user connects their
# own Gmail/Slack/Notion/...; the Composio key never leaves this server.

from . import apps  # noqa: E402


def _apps_identity(authorization: str | None) -> str:
    try:
        return ai.identify(authorization).account_id
    except ai.AIError as e:
        raise HTTPException(e.status_code, e.message)


def _apps_fail(e: Exception) -> HTTPException:
    status = getattr(e, "status", 502) or 502
    return HTTPException(status if 400 <= status < 600 else 502, str(e))


class AppsConnectRequest(BaseModel):
    toolkit: str
    callback_url: str | None = None


class AppsSearchRequest(BaseModel):
    use_case: str


class AppsRunRequest(BaseModel):
    tool_slug: str
    arguments: dict = {}


@app.get("/apps/v1/apps")
async def apps_list(slugs: str = "", search: str = "", authorization: str | None = Header(None)) -> dict:
    account = _apps_identity(authorization)
    try:
        return {"apps": await apps.list_apps(account, slugs, search)}
    except (apps.AppsError, apps.ComposioError) as e:
        raise _apps_fail(e)


@app.post("/apps/v1/connect")
async def apps_connect(body: AppsConnectRequest, authorization: str | None = Header(None)) -> dict:
    account = _apps_identity(authorization)
    try:
        return await apps.connect(account, body.toolkit, body.callback_url)
    except (apps.AppsError, apps.ComposioError) as e:
        raise _apps_fail(e)


@app.delete("/apps/v1/connections/{connected_account_id}")
async def apps_disconnect(connected_account_id: str, authorization: str | None = Header(None)) -> dict:
    account = _apps_identity(authorization)
    try:
        await apps.disconnect(account, connected_account_id)
    except (apps.AppsError, apps.ComposioError) as e:
        raise _apps_fail(e)
    return {"ok": True}


@app.post("/apps/v1/actions/search")
async def apps_search_actions(body: AppsSearchRequest, authorization: str | None = Header(None)) -> dict:
    account = _apps_identity(authorization)
    try:
        return await apps.search_actions(account, body.use_case)
    except (apps.AppsError, apps.ComposioError) as e:
        raise _apps_fail(e)


@app.post("/apps/v1/actions/run")
async def apps_run_action(body: AppsRunRequest, authorization: str | None = Header(None)) -> dict:
    account = _apps_identity(authorization)
    try:
        return await apps.run_action(account, body.tool_slug, body.arguments)
    except (apps.AppsError, apps.ComposioError) as e:
        raise _apps_fail(e)
