"""F51: v1 runs on Oculiz AI only (backend/edition.py, OWN_AI_KEYS off).

With it off: no provider key is read, saved or deleted; only Oculiz AI is
connected (not a saved key, not a running Ollama, not Pro); the pickers list
only Oculiz AI; nothing falls back to another AI; "switch to Claude" and
"route to the best model" say v1 uses Oculiz AI; background jobs run on
Oculiz AI; a failure says "busy" (or the server's daily-limit words).
Keys saved before stay untouched. Offline."""

from __future__ import annotations

import asyncio
from pathlib import Path

import keyring
import keyring.backend
import pytest
from fastapi.testclient import TestClient

from backend import capability_registry as registry
from backend import config, edition, oculiz_account
from backend.agents import jobs
from backend.companion import brain, session

ROOT = Path(__file__).resolve().parents[1]
SAVED = {"openrouter": "sk-or-saved", "openai": "sk-saved", "anthropic": "sk-ant-saved", "google": "AIza-saved"}


class Recording(keyring.backend.KeyringBackend):
    """The OS keychain, as seen by Oculiz: which names were read or changed."""

    priority = 1

    def __init__(self, items):
        super().__init__()
        self.items, self.reads, self.writes = dict(items), [], []

    def get_password(self, service, username):
        self.reads.append(username)
        return self.items.get((service, username))

    def set_password(self, service, username, password):
        self.writes.append(username)
        self.items[(service, username)] = password

    def delete_password(self, service, username):
        self.writes.append(username)
        self.items.pop((service, username), None)


@pytest.fixture
def v1(monkeypatch):
    """v1 settings, with keys saved by an earlier build, a running Ollama
    with a model, and a signed-in Oculiz account."""
    monkeypatch.setattr(edition, "OWN_AI_KEYS", False)
    before = keyring.get_keyring()
    ring = Recording({(config.SERVICE_NAME, config.PROVIDERS[p]): k for p, k in SAVED.items()})
    keyring.set_keyring(ring)
    config.reset_cache()
    registry.invalidate_connected()

    async def guest():
        return True

    async def ollama():
        return True, ["llama3.2"]

    monkeypatch.setattr(oculiz_account, "ensure_guest", guest)
    monkeypatch.setattr(registry, "ollama_status", ollama)
    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    yield ring
    keyring.set_keyring(before)
    config.reset_cache()
    registry.invalidate_connected()


def provider_reads(ring) -> list[str]:
    names = set(config.PROVIDERS.values())
    return [r for r in ring.reads if r in names]


def test_the_jarvis_build_ships_with_own_keys_on():
    """The user's decision (17 December): bring-your-own key is not switched off. These tests keep the flag-off
    behaviour (Oculiz AI only) working for a build that turns it off again."""
    src = (ROOT / "backend" / "edition.py").read_text(encoding="utf-8")
    assert "\nOWN_AI_KEYS = True\n" in src


def test_only_oculiz_ai_is_connected_and_no_provider_key_is_read(v1):
    assert asyncio.run(registry.connected_tools()) == ["oculiz_ai"]
    assert all(config.get_key(p) is None for p in config.PROVIDERS)
    assert provider_reads(v1) == []


def test_nothing_falls_back_to_another_ai(v1, monkeypatch):
    monkeypatch.setattr(brain, "_model_for", lambda tool: _async(f"{tool}-model"))
    tool, _ = asyncio.run(brain.pick())
    assert tool == "oculiz_ai"
    assert asyncio.run(brain.alternatives("oculiz_ai", "oculiz-ai")) == []


async def _async(v):
    return v


def test_a_failed_turn_says_busy_or_the_daily_limit(v1):
    assert session._friendly_error("Connection reset by peer") == edition.BUSY
    assert session._friendly_error("Error code: 503 - upstream unavailable") == edition.BUSY
    daily = "Error code: 429 - You've used today's Oculiz AI allowance. It resets tomorrow."
    assert session._friendly_error(daily) == "You've used today's Oculiz AI allowance. It resets tomorrow."
    assert "Connect AI" not in brain.no_model_message()


@pytest.mark.parametrize("choice", ["claude", "gpt4o", "gemini", "openrouter", "ollama", "best"])
def test_switching_or_routing_to_the_best_model_says_v1_uses_oculiz_ai(v1, choice):
    said, rest = asyncio.run(session._switch_model(None, "companion", choice, ""))
    assert (said, rest) == (edition.V1_SWITCH, "")
    assert session.STATE.choice.get("companion", "auto") != choice


def test_the_pickers_list_only_oculiz_ai(v1):
    ids = [c["id"] for c in asyncio.run(brain.choices())]
    assert ids[0] == "auto" and all(i == "auto" or i.startswith("oculiz_ai:") for i in ids)
    from backend.main import app

    c = TestClient(app)
    assert list(c.get("/api/capabilities").json()) == ["oculiz_ai"]
    assert c.get("/api/ai/catalog").json()["providers"] == []
    assert c.get("/api/edition").json() == {"own_keys": False}


def test_keys_saved_before_stay_untouched_and_none_can_be_added(v1):
    from backend.main import app

    c = TestClient(app)
    assert c.post("/api/keys", json={"provider": "openai", "api_key": "sk-new"}).status_code == 403
    assert c.delete("/api/keys/openai").status_code == 403
    assert c.post("/api/ai/connect", json={"provider": "openai", "api_key": "sk-new"}).status_code == 403
    config.clear_key("anthropic")
    with pytest.raises(ValueError):
        config.set_key("openai", "sk-new")
    assert v1.writes == []
    assert v1.items[(config.SERVICE_NAME, config.PROVIDERS["openai"])] == SAVED["openai"]


def test_startup_reads_no_provider_key(v1):
    from backend.main import app

    with TestClient(app) as c:  # runs the startup hooks
        c.get("/api/status")
        c.get("/api/capabilities")
        c.get("/api/keys")
    assert provider_reads(v1) == []


def test_background_jobs_run_on_oculiz_ai(v1, monkeypatch):
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "t")
    monkeypatch.setattr(oculiz_account, "server_url", lambda: "https://example.invalid")
    assert asyncio.run(jobs.pick_model()) == ("oculiz_ai", "oculiz-ai")  # an OpenRouter key is saved, unused
    client = jobs._client("oculiz_ai")
    assert str(client.base_url).rstrip("/").endswith("/ai/v1")
    assert client.default_headers.get("x-oculiz-kind") == "job"
    assert jobs._friendly("Connection reset") == edition.BUSY
    assert provider_reads(v1) == []


def test_the_frontend_hides_connect_ai_without_own_keys():
    js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    assert 'fetch("/api/edition")' in js
    assert '.settings-nav-item[data-panel="ai"], .settings-panel[data-panel="ai"]' in js
