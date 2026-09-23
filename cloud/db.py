"""SQLite persistence for the Oculiz cloud service.

Four tables:
  customers        one row per paying Oculiz identity (keyed by Stripe customer id)
  subscriptions    current subscription status per customer, kept in sync by
                   Stripe webhooks — the source of truth is always Stripe;
                   this is a local cache so /pro/status and the proxy's quota
                   check don't need a live Stripe API call on every request.
  pro_tokens       opaque bearer tokens the desktop app presents on every
                   proxied request, one per device/install.
  usage_events     one row per proxied completion, for quota enforcement and
                   (later) a usage dashboard. Records cost and token counts
                   only — never prompt/response content (see PRO_TIER.md's
                   privacy section).

Plain sqlite3 + explicit SQL, matching the rest of this codebase's "no ORM"
convention (backend/conversations.py, backend/logs.py do the same with
JSON files instead of a real DB — this needed transactional correctness for
billing state, hence SQLite here specifically).
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import contextmanager

from . import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY,              -- our id, = Stripe customer id (cus_...)
    email TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    customer_id TEXT PRIMARY KEY REFERENCES customers(id),
    stripe_subscription_id TEXT,
    status TEXT NOT NULL,             -- active | past_due | canceled | incomplete
    current_period_start REAL,
    current_period_end REAL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS pro_tokens (
    token TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_events (
    id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    ts REAL NOT NULL,
    model TEXT NOT NULL,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0
);

-- One row per Stripe Checkout Session we started, so /pro/checkout/resolve
-- can find the customer it belongs to without trusting anything the client
-- sends beyond the session_id Stripe itself redirected with.
CREATE TABLE IF NOT EXISTS checkout_sessions (
    session_id TEXT PRIMARY KEY,
    created_at REAL NOT NULL
);
"""


@contextmanager
def _conn():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _conn() as conn:
        conn.executescript(_SCHEMA)


def upsert_customer(customer_id: str, email: str | None) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO customers (id, email, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET email = excluded.email",
            (customer_id, email, time.time()),
        )


def record_checkout_session(session_id: str) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO checkout_sessions (session_id, created_at) VALUES (?, ?)",
            (session_id, time.time()),
        )


def known_checkout_session(session_id: str) -> bool:
    with _conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM checkout_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return row is not None


def upsert_subscription(customer_id: str, stripe_subscription_id: str | None, status: str,
                         current_period_start: float | None, current_period_end: float | None) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO subscriptions (customer_id, stripe_subscription_id, status, "
            "current_period_start, current_period_end, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(customer_id) DO UPDATE SET "
            "stripe_subscription_id = excluded.stripe_subscription_id, "
            "status = excluded.status, current_period_start = excluded.current_period_start, "
            "current_period_end = excluded.current_period_end, "
            "updated_at = excluded.updated_at",
            (customer_id, stripe_subscription_id, status, current_period_start, current_period_end, time.time()),
        )


def get_subscription(customer_id: str) -> sqlite3.Row | None:
    with _conn() as conn:
        return conn.execute(
            "SELECT * FROM subscriptions WHERE customer_id = ?", (customer_id,)
        ).fetchone()


def issue_pro_token(customer_id: str) -> str:
    token = "prok_" + uuid.uuid4().hex + uuid.uuid4().hex
    with _conn() as conn:
        conn.execute(
            "INSERT INTO pro_tokens (token, customer_id, created_at) VALUES (?, ?, ?)",
            (token, customer_id, time.time()),
        )
    return token


def customer_for_token(token: str) -> str | None:
    with _conn() as conn:
        row = conn.execute(
            "SELECT customer_id FROM pro_tokens WHERE token = ?", (token,)
        ).fetchone()
        return row["customer_id"] if row else None


def revoke_token(token: str) -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM pro_tokens WHERE token = ?", (token,))


def record_usage(customer_id: str, model: str, tokens_in: int, tokens_out: int, cost_usd: float) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO usage_events (id, customer_id, ts, model, tokens_in, tokens_out, cost_usd) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, customer_id, time.time(), model, tokens_in, tokens_out, cost_usd),
        )


def usage_this_period(customer_id: str, period_start: float) -> dict:
    with _conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS requests, COALESCE(SUM(cost_usd), 0) AS cost_usd, "
            "COALESCE(SUM(tokens_in), 0) AS tokens_in, COALESCE(SUM(tokens_out), 0) AS tokens_out "
            "FROM usage_events WHERE customer_id = ? AND ts >= ?",
            (customer_id, period_start),
        ).fetchone()
        return dict(row)
