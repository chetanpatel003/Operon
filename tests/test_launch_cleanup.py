"""Launch cleanup: two kinds of AI only (Oculiz AI and the user's own keys), no Skills, no Memory.

- The model pickers (app and orb) offer Oculiz AI plus each connected own-key AI; no single Oculiz model
  (the old Cloudflare line-up) is offered, and an older saved pick of one counts as Oculiz AI.
- "Switch to Llama" is no longer a model switch.
- Skills and Memory are switched off: their API answers 404, nothing is learned, nothing goes into a prompt.
"""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from backend import memory, skills
from backend.companion import brain
from backend.companion.engine import model_switch


def _connected(monkeypatch, tools):
    async def fake():
        return list(tools)

    monkeypatch.setattr(brain.registry, "connected_tools", fake)


def test_the_picker_offers_oculiz_ai_and_own_keys_only(monkeypatch):
    _connected(monkeypatch, ["oculiz_ai", "claude"])
    out = asyncio.run(brain.choices())
    assert [c["id"] for c in out] == ["auto", "claude"]
    assert out[0]["label"] == "Oculiz AI"
    assert not any(c["id"].startswith("oculiz_ai:") for c in out)


def test_the_catalog_lists_no_single_oculiz_models():
    from backend.main import app

    d = TestClient(app).get("/api/models/catalog").json()
    assert d["models"] == []
    assert d["auto"]["name"] == "Oculiz AI"


def test_an_older_saved_pick_of_one_oculiz_model_means_oculiz_ai(monkeypatch):
    _connected(monkeypatch, ["oculiz_ai"])

    async def pick(skip=()):
        return "oculiz_ai", "oculiz-ai"

    monkeypatch.setattr(brain, "pick", pick)
    assert asyncio.run(brain.resolve("oculiz_ai:llama-3.3-70b")) == ("oculiz_ai", "oculiz-ai")


def test_switch_to_llama_is_not_a_model_switch(monkeypatch):
    _connected(monkeypatch, ["oculiz_ai"])
    assert model_switch.asked("switch to llama") is None and model_switch.asked("switch to oculiz ai") == "auto"
    assert asyncio.run(model_switch.resolve("auto")) == ("auto", "Oculiz AI")


def test_skills_and_memory_are_off_and_their_api_is_gone():
    from backend.main import app

    assert skills.ENABLED is False and memory.ENABLED is False
    c = TestClient(app)
    for path in ("/api/skills", "/api/skills/insights", "/api/memory"):
        assert c.get(path).status_code == 404, path
    assert c.post("/api/skills/record/start", json={}).status_code == 404


def test_memory_off_learns_nothing_and_adds_nothing_to_prompts():
    assert memory.learn_from("Remember that I bill clients in GBP") == []
    assert memory.prompt_block() == ""
    assert memory.style_block("draft an email to Sam") == ""


def test_skills_off_find_and_journal_do_nothing():
    assert skills.find("my invoice skill") is None
    assert skills.list_all() == []
    assert skills.journal_enabled() is False
