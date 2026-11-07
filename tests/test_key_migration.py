"""One-time key migration for the Operon -> Oculiz rebrand.

The rebrand changed the credential-store service name, which orphaned every
key already saved: they still exist, just filed under the old name, so the
app looked like it had lost them.
"""

import keyring
import pytest

from backend import config
from tests.test_config_keys import CountingBackend


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_meta_path", lambda: tmp_path / "keys.json")
    previous = keyring.get_keyring()
    b = CountingBackend()
    keyring.set_keyring(b)
    config.reset_cache()
    yield b
    keyring.set_keyring(previous)
    config.reset_cache()


def test_keys_saved_under_the_old_service_name_are_carried_over(store):
    store.store[(config.LEGACY_SERVICE_NAME, "openai_api_key")] = "sk-old-openai"
    store.store[(config.LEGACY_SERVICE_NAME, "google_api_key")] = "g-old-key"

    migrated = config.migrate_legacy_keys()

    assert sorted(migrated) == ["google", "openai"]
    assert config.get_key("openai") == "sk-old-openai"
    assert config.get_key("google") == "g-old-key"


def test_a_key_already_saved_under_the_new_name_is_never_overwritten(store):
    store.store[(config.SERVICE_NAME, "openai_api_key")] = "sk-current"
    store.store[(config.LEGACY_SERVICE_NAME, "openai_api_key")] = "sk-old"

    assert config.migrate_legacy_keys() == []
    assert config.get_key("openai") == "sk-current"


def test_migration_is_idempotent(store):
    store.store[(config.LEGACY_SERVICE_NAME, "mistral_api_key")] = "m-old"

    assert config.migrate_legacy_keys() == ["mistral"]
    assert config.migrate_legacy_keys() == []


def test_nothing_to_migrate_is_not_an_error(store):
    assert config.migrate_legacy_keys() == []


def test_a_denied_credential_store_does_not_raise():
    previous = keyring.get_keyring()
    keyring.set_keyring(CountingBackend(deny=True))
    config.reset_cache()
    try:
        assert config.migrate_legacy_keys() == []  # logged, not raised
    finally:
        keyring.set_keyring(previous)
        config.reset_cache()
