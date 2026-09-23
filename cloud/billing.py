"""Stripe integration: start a Checkout session, resolve it into a Pro
bearer token, and keep subscription status in sync via webhooks.

Every function here degrades to a clear, explicit error (never a fake
success) when STRIPE_SECRET_KEY/STRIPE_PRICE_ID aren't set — see
config.billing_configured(). This is what lets the rest of the service run
and be tested (proxy quota logic, token issuance, DB layer) before real
Stripe credentials exist.
"""

from __future__ import annotations

from . import config, db


class BillingNotConfigured(RuntimeError):
    pass


class BillingError(RuntimeError):
    pass


def _stripe():
    if not config.billing_configured():
        raise BillingNotConfigured(
            "Stripe isn't configured on this deployment yet (STRIPE_SECRET_KEY / "
            "STRIPE_PRICE_ID missing) — see cloud/README.md."
        )
    import stripe

    stripe.api_key = config.STRIPE_SECRET_KEY
    return stripe


def start_checkout(success_path: str, cancel_path: str, email: str | None = None) -> str:
    """Creates a subscription-mode Checkout Session for the Oculiz Pro
    price. Returns the URL to open in the user's browser. `success_path` /
    `cancel_path` are full URLs (the desktop app's own loopback callback,
    e.g. http://127.0.0.1:7842/api/pro/callback) — Stripe appends
    `?session_id={CHECKOUT_SESSION_ID}` to the success URL itself.
    """
    stripe = _stripe()
    try:
        session = stripe.checkout.Session.create(
            mode="subscription",
            line_items=[{"price": config.STRIPE_PRICE_ID, "quantity": 1}],
            success_url=success_path + "?session_id={CHECKOUT_SESSION_ID}",
            cancel_url=cancel_path,
            customer_email=email,
            allow_promotion_codes=True,
        )
    except Exception as e:  # stripe.error.StripeError and friends
        raise BillingError(f"Couldn't start checkout: {e}") from e
    db.record_checkout_session(session.id)
    return session.url


def resolve_checkout(session_id: str) -> str:
    """Called after Stripe redirects back to the desktop app's loopback
    callback. Verifies the session is genuinely one we started and was
    actually paid, upserts the customer + subscription rows, and returns a
    fresh Pro bearer token. Raises BillingError on anything else (unpaid,
    unknown session, Stripe error) — the caller surfaces that as a plain
    "upgrade didn't complete" message rather than silently granting access.
    """
    if not db.known_checkout_session(session_id):
        raise BillingError("Unrecognized checkout session — please try upgrading again.")

    stripe = _stripe()
    try:
        session = stripe.checkout.Session.retrieve(session_id, expand=["subscription"])
    except Exception as e:
        raise BillingError(f"Couldn't verify checkout: {e}") from e

    if session.payment_status != "paid" and session.status != "complete":
        raise BillingError("Payment wasn't completed — nothing was charged, and Pro wasn't activated.")

    customer_id = session.customer
    email = session.customer_details.email if session.customer_details else None
    db.upsert_customer(customer_id, email)

    sub = session.subscription
    if sub:
        db.upsert_subscription(
            customer_id, sub.id, sub.status,
            float(sub.current_period_start), float(sub.current_period_end),
        )

    return db.issue_pro_token(customer_id)


def handle_webhook(payload: bytes, sig_header: str) -> dict:
    """Verifies the Stripe webhook signature and applies the event to our
    local subscription cache. Returns {"type": ..., "handled": bool} for
    logging. Raises BillingError on a bad signature (the route should
    respond 400, per Stripe's own recommendation, not 200 — a 200 on a
    forged/invalid request would make Stripe stop bothering to tell us
    about the real one).
    """
    # Deliberately NOT gated on config.billing_configured() (which also
    # requires STRIPE_PRICE_ID) — signature verification is a pure local
    # HMAC check against STRIPE_WEBHOOK_SECRET alone, no API key or price
    # needed. Requiring the full billing config here was a real bug caught
    # by this module's own tests: it made webhook verification depend on
    # config that has nothing to do with verifying a webhook.
    if not config.STRIPE_WEBHOOK_SECRET:
        raise BillingError("STRIPE_WEBHOOK_SECRET isn't set — can't verify webhook authenticity.")
    import stripe

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, config.STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.error.SignatureVerificationError) as e:
        raise BillingError(f"Invalid webhook signature: {e}") from e

    obj = event["data"]["object"]
    event_type = event["type"]

    if event_type in ("customer.subscription.created", "customer.subscription.updated"):
        db.upsert_subscription(
            obj["customer"], obj["id"], obj["status"],
            float(obj["current_period_start"]), float(obj["current_period_end"]),
        )
        return {"type": event_type, "handled": True}

    if event_type == "customer.subscription.deleted":
        db.upsert_subscription(obj["customer"], obj["id"], "canceled", None, None)
        return {"type": event_type, "handled": True}

    if event_type == "invoice.payment_failed":
        sub_id = obj.get("subscription")
        customer_id = obj.get("customer")
        if customer_id:
            db.upsert_subscription(customer_id, sub_id, "past_due", None, None)
        return {"type": event_type, "handled": True}

    return {"type": event_type, "handled": False}
