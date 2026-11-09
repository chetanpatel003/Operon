"""OpenRouter first, free only — the agent-chat approach.

Whenever OpenRouter is connected and the user hasn't picked a tool, every
request goes to OpenRouter's free router (`openrouter/free`), or to a free
image-capable model when a screenshot is attached. A reply is only accepted
if it actually came from a free model (`:free`) and has real text; anything
else is rejected as retryable, so Oculiz falls back to the user's other
connected tools only when OpenRouter can't serve the request.
"""

import types

import openai
import pytest

from backend import capability_registry as registry
from backend import router
from backend.clients import ModelClientError
from backend.clients import openrouter_client as orc
from backend.models import QueryRequest
from tests.test_router_openrouter import MODELS, openrouter_only  # noqa: F401  (fixture)


FREE_VL = {"id": "free/vl:free", "name": "free/vl:free", "free": True, "vision": True, "context": 900}


def _with_free_vl(monkeypatch):
    async def models():
        return [*MODELS, FREE_VL]
    monkeypatch.setattr(orc, "list_models", models)
    registry.reset_openrouter_cache()


def _connected(monkeypatch, tools):
    async def connected():
        return list(tools)
    monkeypatch.setattr(registry, "connected_tools", connected)


def _no_llm_router(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("OpenRouter-first must not spend a call on the LLM router")
    monkeypatch.setattr(router, "llm_route", boom)


# --- routing -----------------------------------------------------------------

async def test_text_request_goes_to_openrouter_free_router(openrouter_only, monkeypatch):  # noqa: F811
    _connected(monkeypatch, ["claude", "perplexity", "openrouter"])
    _no_llm_router(monkeypatch)

    decision = await router.route(QueryRequest(transcript="research the top 3 competitors of Notion"))

    assert decision.tool == "openrouter"
    assert decision.model == orc.FREE_ROUTER_MODEL == "openrouter/free"
    assert decision.needs_image is False


async def test_screenshot_goes_to_a_free_vision_model(openrouter_only, monkeypatch):  # noqa: F811
    _with_free_vl(monkeypatch)
    _connected(monkeypatch, ["claude", "openrouter"])
    _no_llm_router(monkeypatch)

    decision = await router.route(QueryRequest(transcript="what's this?", attached_images_b64=["aGk="]))

    assert decision.tool == "openrouter"
    assert decision.model == "free/vl:free"
    assert decision.needs_image is True


async def test_no_free_vision_model_means_normal_routing_not_a_paid_one(openrouter_only, monkeypatch):  # noqa: F811
    async def paid_only():
        return [m for m in MODELS if not m["free"]]
    monkeypatch.setattr(orc, "list_models", paid_only)
    registry.reset_openrouter_cache()
    _connected(monkeypatch, ["claude", "openrouter"])

    decision = await router.route(QueryRequest(transcript="what's this?", attached_images_b64=["aGk="]), fast=True)

    assert not (decision.tool == "openrouter" and decision.model == "paid/strong")


async def test_manual_choice_still_wins(openrouter_only, monkeypatch):  # noqa: F811
    _connected(monkeypatch, ["claude", "openrouter"])

    decision = await router.route(QueryRequest(transcript="hi", user_override_tool="claude"))

    assert decision.tool == "claude"
    assert decision.source == "manual_override"


async def test_without_openrouter_routing_is_unchanged(monkeypatch):
    _connected(monkeypatch, ["perplexity", "claude"])

    decision = await router.route(QueryRequest(transcript="research the top 3 competitors of Notion"), fast=True)

    assert decision.tool == "perplexity"


async def test_free_vision_picker_never_returns_a_paid_model():
    assert orc.pick_free_vision_model([m for m in MODELS if not m["free"]]) == ""
    assert orc.pick_free_vision_model([*MODELS, FREE_VL]) == "free/vl:free"


def test_free_vision_picker_only_picks_models_the_free_check_accepts():
    """Live catalogue, Nov 2026: the largest free image-input models were a
    stealth model and Google's Lyria music models — priced at 0 but not
    ':free' ids, so the client's free-route check rejected every reply and
    every screenshot fell back off OpenRouter."""
    catalogue = [
        {"id": "stealth/crouton-alpha", "free": True, "vision": True, "context": 1_048_576},
        {"id": "google/lyria-3-pro-preview", "free": True, "vision": True, "context": 1_048_576},
        {"id": "nvidia/nemotron-3.5-super-vl:free", "free": True, "vision": True, "context": 1_000_000},
        {"id": "google/gemma-4-31b-it:free", "free": True, "vision": True, "context": 262_144},
    ]

    assert orc.pick_free_vision_model(catalogue) == "nvidia/nemotron-3.5-super-vl:free"


# --- free-route verification in the client ----------------------------------

def _chunk(model, content=None, reasoning=None):
    delta = types.SimpleNamespace(content=content, reasoning=reasoning)
    return types.SimpleNamespace(model=model, choices=[types.SimpleNamespace(delta=delta)])


def _fake_openai(monkeypatch, chunks):
    sent = {}

    class Stream:
        def __aiter__(self):
            async def gen():
                for c in chunks:
                    yield c
            return gen()

    class Completions:
        async def create(self, **kwargs):
            sent.update(kwargs)
            return Stream()

    class FakeClient:
        def __init__(self, **kwargs):
            self.chat = types.SimpleNamespace(completions=Completions())

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeClient)
    monkeypatch.setattr(orc.config, "get_key", lambda provider: "sk-or-test")
    return sent


async def _collect(model, chunks, monkeypatch):
    sent = _fake_openai(monkeypatch, chunks)
    out = [t async for t in orc.OpenRouterClient().complete(model=model, messages=[{"role": "user", "content": "hi"}])]
    return out, sent


async def test_free_route_reply_is_streamed(monkeypatch):
    out, sent = await _collect("openrouter/free", [
        _chunk("nvidia/nemotron-3.5-lightning:free", "Hello"),
        _chunk("nvidia/nemotron-3.5-lightning:free", " there"),
    ], monkeypatch)

    assert out == ["Hello", " there"]
    assert sent["model"] == "openrouter/free"


async def test_reply_from_a_paid_model_is_rejected_before_any_text(monkeypatch):
    with pytest.raises(ModelClientError) as err:
        await _collect("openrouter/free", [_chunk("anthropic/claude-sonnet", "Hello")], monkeypatch)

    assert err.value.is_retryable  # Oculiz falls back to the next connected tool
    assert "non-free" in str(err.value)


async def test_reasoning_only_reply_counts_as_empty(monkeypatch):
    with pytest.raises(ModelClientError) as err:
        await _collect("openrouter/free", [_chunk("x/y:free", None, "thinking…")], monkeypatch)

    assert err.value.is_retryable
    assert "empty" in str(err.value)


async def test_a_paid_model_the_user_picked_is_not_blocked(monkeypatch):
    out, _ = await _collect("anthropic/claude-sonnet", [_chunk("anthropic/claude-sonnet", "ok")], monkeypatch)

    assert out == ["ok"]
