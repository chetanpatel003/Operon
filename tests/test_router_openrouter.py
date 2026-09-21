"""Router integration: OpenRouter as a route target and as the router brain."""

import keyring
import pytest

from backend import capability_registry as registry
from backend import config, router
from backend.clients import openrouter_client as orc
from tests.test_config_keys import CountingBackend

MODELS = [
    {"id": "free/text", "name": "free/text", "free": True, "vision": False, "context": 100},
    {"id": "free/vl", "name": "free/vl", "free": True, "vision": True, "context": 900},
    {"id": "paid/strong", "name": "paid/strong", "free": False, "vision": True, "context": 500},
]


@pytest.fixture
def openrouter_only(monkeypatch, tmp_path):
    """An install whose only cloud key is OpenRouter."""
    async def fake_list_models():
        return list(MODELS)
    monkeypatch.setattr(orc, "list_models", fake_list_models)
    monkeypatch.setattr(config, "_meta_path", lambda: tmp_path / "keys.json")
    registry.reset_openrouter_cache()
    previous = keyring.get_keyring()
    keyring.set_keyring(CountingBackend())
    config.reset_cache()
    config.set_key("openrouter", "sk-or-test")
    yield
    keyring.set_keyring(previous)
    config.reset_cache()
    registry.reset_openrouter_cache()


async def test_vision_model_for_uses_each_tool_s_own_picker(openrouter_only):
    await registry.openrouter_catalogue()

    assert await registry.vision_model_for("openrouter") == "free/vl"
    assert await registry.vision_model_for("claude") == registry.TOOL_REGISTRY["claude"]["best_model"]


async def test_openrouter_is_the_router_brain_when_it_is_the_only_cloud_key(openrouter_only):
    await registry.openrouter_catalogue()

    tool, model = router._pick_router_backend(["openrouter", "ollama"])

    assert tool == "openrouter"
    assert model == "free/text"  # a free model classifies for nothing


async def test_named_providers_still_outrank_openrouter_as_router_brain(openrouter_only):
    config.set_key("anthropic", "sk-ant-test")

    tool, _ = router._pick_router_backend(["openrouter", "claude"])

    assert tool == "claude"


async def test_screen_question_routes_to_a_free_vision_model(openrouter_only, monkeypatch):
    async def only_openrouter():
        return ["openrouter"]
    monkeypatch.setattr(registry, "connected_tools", only_openrouter)

    from backend.models import QueryRequest
    decision = await router.route(QueryRequest(transcript="what's on my screen right now?"), fast=True)

    assert decision.tool == "openrouter"
    assert decision.model == "free/vl"
    assert decision.needs_image is True
