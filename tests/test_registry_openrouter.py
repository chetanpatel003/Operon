"""OpenRouter's place in the capability registry and fallback orders."""

import pytest

from backend import capability_registry as registry
from backend.clients import openrouter_client as orc

MODELS = [
    {"id": "free/text", "name": "free/text", "free": True, "vision": False, "context": 100},
    {"id": "free/vl", "name": "free/vl", "free": True, "vision": True, "context": 900},
    {"id": "paid/strong", "name": "paid/strong", "free": False, "vision": True, "context": 500},
]


@pytest.fixture
def stub_models(monkeypatch):
    async def fake_list_models():
        return list(MODELS)
    monkeypatch.setattr(orc, "list_models", fake_list_models)
    registry.reset_openrouter_cache()
    yield
    registry.reset_openrouter_cache()


def test_openrouter_is_registered_and_needs_a_key():
    profile = registry.TOOL_REGISTRY["openrouter"]
    assert profile["provider_key"] == "openrouter"
    assert profile["requires_key"] is True


def test_openrouter_is_in_the_fallback_and_vision_orders():
    assert "openrouter" in registry.FALLBACK_ORDER
    assert "openrouter" in registry.VISION_CAPABLE_ORDER


@pytest.mark.asyncio
async def test_refresh_populates_only_the_router_shortlist_into_the_profile(stub_models):
    models = await registry.openrouter_models()

    assert models == [m["id"] for m in MODELS]
    # The profile's `models` feeds the routing prompt — it must stay short.
    assert set(registry.TOOL_REGISTRY["openrouter"]["models"]) <= set(models)
    assert len(registry.TOOL_REGISTRY["openrouter"]["models"]) <= 6
    assert registry.TOOL_REGISTRY["openrouter"]["cheapest_model"] == "free/text"


@pytest.mark.asyncio
async def test_vision_model_prefers_free_and_image_capable(stub_models):
    assert await registry.openrouter_vision_model() == "free/vl"


@pytest.mark.asyncio
async def test_models_are_fetched_once_and_cached(stub_models, monkeypatch):
    calls = {"n": 0}

    async def counting():
        calls["n"] += 1
        return list(MODELS)

    monkeypatch.setattr(orc, "list_models", counting)
    registry.reset_openrouter_cache()
    await registry.openrouter_models()
    await registry.openrouter_models()

    assert calls["n"] == 1
