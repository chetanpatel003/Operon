"""cloud/billing.py — Stripe webhook verification and checkout resolution.

Webhook signatures are constructed by hand using Stripe's documented scheme
(https://stripe.com/docs/webhooks#verify-manually — HMAC-SHA256 over
"{timestamp}.{payload}") rather than a stripe SDK test helper, so this test
doesn't depend on any particular stripe-python version's internal test
utilities still existing.
"""

import hashlib
import hmac
import json
import time

import pytest

from cloud import billing, config, db


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init()
    return db


def _sign(payload: bytes, secret: str, timestamp: int | None = None) -> str:
    timestamp = timestamp or int(time.time())
    signed = f"{timestamp}.{payload.decode()}".encode()
    sig = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={sig}"


def test_billing_not_configured_without_stripe_keys(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", None)
    monkeypatch.setattr(config, "STRIPE_PRICE_ID", None)
    with pytest.raises(billing.BillingNotConfigured):
        billing.start_checkout("http://127.0.0.1:7842/api/pro/callback", "http://127.0.0.1:7842/")


def test_resolve_unknown_session_is_rejected(fresh_db, monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(config, "STRIPE_PRICE_ID", "price_fake")
    with pytest.raises(billing.BillingError, match="Unrecognized checkout session"):
        billing.resolve_checkout("cs_never_started")


def test_webhook_rejects_bad_signature(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", "whsec_real_secret")
    payload = json.dumps({"type": "customer.subscription.updated", "data": {"object": {}}}).encode()
    bad_header = _sign(payload, "whsec_WRONG_secret")
    with pytest.raises(billing.BillingError, match="Invalid webhook signature"):
        billing.handle_webhook(payload, bad_header)


def test_webhook_without_secret_configured_refuses(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", None)
    payload = json.dumps({"type": "x", "data": {"object": {}}}).encode()
    with pytest.raises(billing.BillingError, match="STRIPE_WEBHOOK_SECRET"):
        billing.handle_webhook(payload, "t=1,v1=whatever")


def test_webhook_updates_subscription_on_valid_signature(fresh_db, monkeypatch):
    secret = "whsec_test_secret"
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", secret)

    now = time.time()
    fresh_db.upsert_customer("cus_evt", "evt@example.com")
    event = {
        "type": "customer.subscription.updated",
        "data": {"object": {
            "id": "sub_evt", "customer": "cus_evt", "status": "active",
            "current_period_start": now, "current_period_end": now + 2592000,
        }},
    }
    payload = json.dumps(event).encode()
    header = _sign(payload, secret)

    result = billing.handle_webhook(payload, header)
    assert result == {"type": "customer.subscription.updated", "handled": True}

    row = fresh_db.get_subscription("cus_evt")
    assert row["status"] == "active"
    assert row["stripe_subscription_id"] == "sub_evt"


def test_webhook_cancellation_clears_active_status(fresh_db, monkeypatch):
    secret = "whsec_test_secret"
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", secret)

    fresh_db.upsert_customer("cus_cancel", "cancel@example.com")
    fresh_db.upsert_subscription("cus_cancel", "sub_c", "active", time.time(), time.time() + 1000)

    event = {
        "type": "customer.subscription.deleted",
        "data": {"object": {"id": "sub_c", "customer": "cus_cancel", "status": "canceled"}},
    }
    payload = json.dumps(event).encode()
    header = _sign(payload, secret)

    billing.handle_webhook(payload, header)
    row = fresh_db.get_subscription("cus_cancel")
    assert row["status"] == "canceled"


def test_unhandled_event_type_is_reported_but_does_not_raise(monkeypatch):
    secret = "whsec_test_secret"
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", secret)

    event = {"type": "payment_intent.created", "data": {"object": {}}}
    payload = json.dumps(event).encode()
    header = _sign(payload, secret)

    result = billing.handle_webhook(payload, header)
    assert result == {"type": "payment_intent.created", "handled": False}
