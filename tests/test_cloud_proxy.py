"""cloud/proxy.py — the auth/quota gate in front of the actual OpenRouter
call. These tests exercise every rejection path (not configured, inactive
subscription, quota exceeded, unknown model) without ever making a real
network call — _priced_models() is monkeypatched to a fixed fake catalogue,
and the tests assert ProxyError is raised before any network-touching code
would run.
"""

import time

import pytest

from cloud import config, db, proxy
from cloud.auth import ProIdentity

FAKE_MODELS = [
    {"id": "test/free-model", "name": "Free Test Model", "free": True, "vision": False,
     "context": 8000, "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "test/paid-model", "name": "Paid Test Model", "free": False, "vision": False,
     "context": 8000, "pricing": {"prompt": "0.000003", "completion": "0.000015"}},
]


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init()
    return db


@pytest.fixture(autouse=True)
def fake_catalogue(monkeypatch):
    async def _fake():
        return FAKE_MODELS

    monkeypatch.setattr(proxy, "_priced_models", _fake)
    proxy._model_cache = None  # don't let one test's cache leak into the next


async def _drain(gen):
    out = []
    async for line in gen:
        out.append(line)
    return out


async def test_proxy_not_configured_refuses_before_anything_else(monkeypatch, fresh_db):
    monkeypatch.setattr(config, "OCULIZ_MASTER_OPENROUTER_KEY", None)
    identity = ProIdentity("cus_x", subscription_active=True, period_start=time.time())

    with pytest.raises(proxy.ProxyError, match="isn't configured"):
        await _drain(proxy.stream_complete(identity, "test/free-model", [{"role": "user", "content": "hi"}], None, None))


async def test_inactive_subscription_is_refused(monkeypatch, fresh_db):
    monkeypatch.setattr(config, "OCULIZ_MASTER_OPENROUTER_KEY", "or-fake-master-key")
    identity = ProIdentity("cus_x", subscription_active=False, period_start=time.time())

    with pytest.raises(proxy.ProxyError) as exc_info:
        await _drain(proxy.stream_complete(identity, "test/free-model", [{"role": "user", "content": "hi"}], None, None))
    assert exc_info.value.status_code == 402


async def test_quota_exceeded_blocks_before_calling_the_model(monkeypatch, fresh_db):
    monkeypatch.setattr(config, "OCULIZ_MASTER_OPENROUTER_KEY", "or-fake-master-key")
    monkeypatch.setattr(config, "PRO_MONTHLY_USD_ALLOWANCE", 1.0)

    fresh_db.upsert_customer("cus_over", "over@example.com")
    period_start = time.time() - 100
    fresh_db.record_usage("cus_over", "test/paid-model", 100000, 100000, 1.5)  # already over the $1 cap

    identity = ProIdentity("cus_over", subscription_active=True, period_start=period_start)

    with pytest.raises(proxy.ProxyError) as exc_info:
        await _drain(proxy.stream_complete(identity, "test/paid-model", [{"role": "user", "content": "hi"}], None, None))
    assert exc_info.value.quota_exceeded is True
    assert exc_info.value.status_code == 429


async def test_under_quota_passes_the_gate(monkeypatch, fresh_db):
    monkeypatch.setattr(config, "OCULIZ_MASTER_OPENROUTER_KEY", "or-fake-master-key")
    monkeypatch.setattr(config, "PRO_MONTHLY_USD_ALLOWANCE", 10.0)

    fresh_db.upsert_customer("cus_ok", "ok@example.com")
    fresh_db.record_usage("cus_ok", "test/paid-model", 100, 100, 0.01)  # well under $10
    identity = ProIdentity("cus_ok", subscription_active=True, period_start=time.time() - 100)

    # Unknown model — passes quota, fails on model lookup instead. Proves
    # the quota gate didn't block it, without needing a real OpenRouter call.
    with pytest.raises(proxy.ProxyError, match="Unknown or unavailable model"):
        await _drain(proxy.stream_complete(identity, "test/does-not-exist", [{"role": "user", "content": "hi"}], None, None))


def test_cost_calculation_matches_per_token_pricing():
    pricing = {"prompt": "0.000003", "completion": "0.000015"}
    cost = proxy._cost_usd(pricing, tokens_in=1000, tokens_out=500)
    assert round(cost, 6) == round(0.000003 * 1000 + 0.000015 * 500, 6)


def test_cost_calculation_handles_missing_pricing_gracefully():
    assert proxy._cost_usd({}, 1000, 500) == 0.0
    assert proxy._cost_usd({"prompt": "bad", "completion": None}, 1000, 500) == 0.0
