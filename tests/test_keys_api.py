"""POST /api/keys must accept every provider Operon can store a key for.

Regression: `openrouter` was added to config.PROVIDERS, the registry, the
router and the UI, but not to KeySetRequest's hardcoded provider list — so
the Save button in Connect AI 422'd and the key was silently dropped. The
provider list is now driven by config.PROVIDERS, and this test walks every
one of them through the real endpoint so the two can't drift again.
"""

import keyring
import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.main import app
from tests.test_config_keys import CountingBackend


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_meta_path", lambda: tmp_path / "keys.json")
    previous = keyring.get_keyring()
    keyring.set_keyring(CountingBackend())
    config.reset_cache()
    yield TestClient(app)
    keyring.set_keyring(previous)
    config.reset_cache()


@pytest.mark.parametrize("provider", sorted(config.PROVIDERS))
def test_every_known_provider_can_be_saved_and_read_back(client, provider):
    res = client.post("/api/keys", json={"provider": provider, "api_key": "test-key-abcd"})

    assert res.status_code == 200, res.text
    meta = client.get("/api/keys").json()["keys"][provider]
    assert meta["connected"] is True
    assert meta["masked"] == "…abcd"


def test_unknown_provider_is_rejected(client):
    res = client.post("/api/keys", json={"provider": "not-a-provider", "api_key": "x"})

    assert res.status_code == 422
