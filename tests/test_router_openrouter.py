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


async def test_screenshot_never_goes_to_a_text_only_model(openrouter_only, monkeypatch):
    """The tool-level vision correction only fires for tools outside
    VISION_CAPABLE_ORDER. OpenRouter is inside it, so a router that picks
    one of its text-only models for a screen question used to sail straight
    through and send the screenshot to a model that can't see."""
    # Two connected tools, so route() actually consults the LLM router
    # (with one it short-circuits to the rule-based tier, which picks a
    # vision model on its own and hides this).
    async def two_tools():
        return ["openrouter", "ollama"]
    monkeypatch.setattr(registry, "connected_tools", two_tools)

    from backend.models import RouteDecision
    async def picks_a_text_model(*args, **kwargs):
        return RouteDecision(tool="openrouter", model="free/text", reason="llm said so",
                             source="llm_router", connected_tools=["openrouter", "ollama"])
    monkeypatch.setattr(router, "llm_route", picks_a_text_model)

    from backend.models import QueryRequest
    decision = await router.route(QueryRequest(transcript="read my screen", attached_image_b64="x"))

    assert decision.needs_image is True
    assert decision.model == "free/vl", "a screenshot must go to a model that can actually see it"
