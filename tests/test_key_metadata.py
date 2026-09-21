"""Key metadata for the Connect AI keys layout: never the secret itself."""

import keyring
import pytest

from backend import config
from tests.test_config_keys import CountingBackend


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_meta_path", lambda: tmp_path / "keys.json")
    previous = keyring.get_keyring()
    b = CountingBackend()
    keyring.set_keyring(b)
    config.reset_cache()
    yield b
    keyring.set_keyring(previous)
    config.reset_cache()


def test_mask_shows_only_the_last_four_characters():
    assert config.mask_key("sk-or-v1-abcdef1234f3a2") == "…f3a2"
    assert config.mask_key("abc") == "…abc"
    assert config.mask_key("") == ""


def test_metadata_reports_connected_masked_key_and_added_date(backend):
    config.set_key("openai", "sk-proj-000011112222f3a2")

    meta = config.key_metadata()["openai"]

    assert meta["connected"] is True
    assert meta["masked"] == "…f3a2"
    assert meta["added_at"]  # ISO timestamp, set on save
    assert "key" not in meta and "sk-proj-000011112222f3a2" not in str(meta)


def test_metadata_for_absent_provider_is_empty(backend):
    meta = config.key_metadata()["mistral"]

    assert meta == {"connected": False, "masked": "", "added_at": None}


def test_clearing_a_key_drops_its_metadata(backend):
    config.set_key("google", "g-123456789abc")
    config.clear_key("google")

    assert config.key_metadata()["google"] == {"connected": False, "masked": "", "added_at": None}


def test_key_store_label_matches_the_platform(monkeypatch):
    monkeypatch.setattr(config.sys, "platform", "darwin")
    assert config.key_store_label() == "macOS Keychain"
    monkeypatch.setattr(config.sys, "platform", "win32")
    assert config.key_store_label() == "Windows Credential Manager"
