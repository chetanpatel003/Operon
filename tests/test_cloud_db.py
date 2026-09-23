"""cloud/db.py — the billing/usage persistence layer. Each test gets its own
throwaway SQLite file (monkeypatched DB_PATH) so tests never share state or
touch the real cloud/oculiz_cloud.db used by a locally-running dev server.
"""

import time

import pytest

from cloud import config, db


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init()
    return db


def test_customer_upsert_is_idempotent(fresh_db):
    fresh_db.upsert_customer("cus_1", "a@example.com")
    fresh_db.upsert_customer("cus_1", "changed@example.com")
    with fresh_db._conn() as conn:
        rows = conn.execute("SELECT * FROM customers WHERE id = 'cus_1'").fetchall()
    assert len(rows) == 1
    assert rows[0]["email"] == "changed@example.com"


def test_checkout_session_tracked_once(fresh_db):
    assert fresh_db.known_checkout_session("cs_1") is False
    fresh_db.record_checkout_session("cs_1")
    assert fresh_db.known_checkout_session("cs_1") is True
    fresh_db.record_checkout_session("cs_1")  # duplicate insert must not raise
    assert fresh_db.known_checkout_session("cs_1") is True


def test_pro_token_lifecycle(fresh_db):
    fresh_db.upsert_customer("cus_2", "b@example.com")
    token = fresh_db.issue_pro_token("cus_2")
    assert token.startswith("prok_")
    assert fresh_db.customer_for_token(token) == "cus_2"

    fresh_db.revoke_token(token)
    assert fresh_db.customer_for_token(token) is None


def test_subscription_status_roundtrip(fresh_db):
    fresh_db.upsert_customer("cus_3", "c@example.com")
    fresh_db.upsert_subscription("cus_3", "sub_1", "active", time.time(), time.time() + 2592000)
    row = fresh_db.get_subscription("cus_3")
    assert row["status"] == "active"
    assert row["stripe_subscription_id"] == "sub_1"

    # A webhook re-delivery (or a later status change) must overwrite, not duplicate.
    fresh_db.upsert_subscription("cus_3", "sub_1", "past_due", None, None)
    row = fresh_db.get_subscription("cus_3")
    assert row["status"] == "past_due"
    with fresh_db._conn() as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM subscriptions WHERE customer_id = 'cus_3'"
        ).fetchone()["c"]
    assert count == 1


def test_usage_accumulates_within_period_only(fresh_db):
    fresh_db.upsert_customer("cus_4", "d@example.com")
    now = time.time()
    fresh_db.record_usage("cus_4", "anthropic/claude-3", 1000, 500, 0.02)
    fresh_db.record_usage("cus_4", "openai/gpt-4o", 2000, 1000, 0.05)

    usage = fresh_db.usage_this_period("cus_4", now - 10)
    assert usage["requests"] == 2
    assert usage["tokens_in"] == 3000
    assert usage["tokens_out"] == 1500
    assert round(usage["cost_usd"], 2) == 0.07

    # A period boundary in the future must exclude everything recorded so far.
    future_only = fresh_db.usage_this_period("cus_4", now + 3600)
    assert future_only["requests"] == 0
    assert future_only["cost_usd"] == 0


def test_usage_is_isolated_per_customer(fresh_db):
    fresh_db.upsert_customer("cus_5", "e@example.com")
    fresh_db.upsert_customer("cus_6", "f@example.com")
    fresh_db.record_usage("cus_5", "m", 100, 100, 0.01)
    fresh_db.record_usage("cus_6", "m", 999, 999, 9.99)

    usage_5 = fresh_db.usage_this_period("cus_5", 0)
    assert round(usage_5["cost_usd"], 2) == 0.01
