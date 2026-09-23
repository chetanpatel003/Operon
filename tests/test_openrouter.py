"""OpenRouter provider: model-list parsing and request shape.

OpenRouter is one key for hundreds of models, including free ones that
accept images — which is the only zero-cost way Oculiz can read a screen.
"""

import json
from pathlib import Path

import pytest

from backend.clients import get_client, openrouter_client as orc

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "openrouter_models.json").read_text())


def test_parse_models_extracts_id_free_and_vision():
    models = orc.parse_models(FIXTURE)

    by_id = {m["id"]: m for m in models}
    assert by_id["inclusionai/ling-3.0-flash-vl:free"]["free"] is True
    assert by_id["inclusionai/ling-3.0-flash-vl:free"]["vision"] is True
    assert by_id["inclusionai/ling-3.0-flash-sante:free"]["vision"] is False
    assert by_id["x-ai/grok-4.7"]["free"] is False
    assert by_id["x-ai/grok-4.7"]["vision"] is True
    assert by_id["x-ai/grok-4.7"]["context"] > 0


def test_parse_models_ignores_malformed_entries():
    assert orc.parse_models({"data": [{"no_id": 1}, {"id": "a/b"}]}) == [
        {"id": "a/b", "name": "a/b", "free": True, "vision": False, "context": 0, "pricing": {}}
    ]


def test_pick_vision_model_prefers_a_free_one():
    assert orc.pick_vision_model(orc.parse_models(FIXTURE)) == "inclusionai/ling-3.0-flash-vl:free"


def test_pick_vision_model_falls_back_to_paid_then_none():
    paid = [{"id": "p/v", "name": "p/v", "free": False, "vision": True, "context": 1}]
    assert orc.pick_vision_model(paid) == "p/v"
    assert orc.pick_vision_model([{"id": "t/t", "name": "t/t", "free": True, "vision": False, "context": 1}]) == ""


def test_router_shortlist_is_small_and_covers_free_vision_and_paid():
    # The routing prompt must never carry hundreds of model names.
    shortlist = orc.router_shortlist(orc.parse_models(FIXTURE))

    assert 1 <= len(shortlist) <= 6
    picked = [m for m in orc.parse_models(FIXTURE) if m["id"] in shortlist]
    assert any(m["free"] and m["vision"] for m in picked)
    assert any(not m["free"] for m in picked)


def test_client_is_registered_and_declares_vision():
    client = get_client("openrouter")
    assert client.provider_name == "openrouter"
    assert client.supports_vision is True


def test_request_config_points_at_openrouter_with_attribution_headers():
    cfg = orc.request_config("sk-or-test")

    assert cfg["base_url"] == "https://openrouter.ai/api/v1"
    assert cfg["api_key"] == "sk-or-test"
    # Attribution headers OpenRouter asks integrations to send.
    assert cfg["default_headers"]["HTTP-Referer"]
    assert "Oculiz" in cfg["default_headers"]["X-OpenRouter-Title"]
