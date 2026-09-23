"""Bearer-token auth for the desktop app <-> cloud service calls. Separate
from Oculiz's local (fully offline) account system in backend/account.py —
this token means "this device is entitled to Oculiz Pro," nothing more, and
is never involved in local sign-in/chat-history identification.
"""

from __future__ import annotations

import time

from fastapi import Header, HTTPException

from . import db

ACTIVE_STATUSES = {"active", "trialing"}


class ProIdentity:
    def __init__(self, customer_id: str, subscription_active: bool, period_start: float | None):
        self.customer_id = customer_id
        self.subscription_active = subscription_active
        self.period_start = period_start


def require_pro_token(authorization: str | None = Header(None)) -> ProIdentity:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing Pro bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    customer_id = db.customer_for_token(token)
    if not customer_id:
        raise HTTPException(401, "Unknown or revoked Pro token — reconnect Oculiz Pro in Settings")

    sub = db.get_subscription(customer_id)
    active = bool(sub and sub["status"] in ACTIVE_STATUSES)
    period_start = sub["current_period_start"] if sub else None
    # A canceled/expired subscription still resolves an identity (so
    # /pro/status can say *why* access is off) but callers that require an
    # active plan check `.subscription_active` themselves.
    return ProIdentity(customer_id, active, period_start)


def period_start_fallback() -> float:
    """When we have no Stripe period boundary yet (e.g. webhook hasn't
    landed), fall back to a rolling 30-day window so quota enforcement
    still means something rather than being unbounded."""
    return time.time() - 30 * 24 * 3600
