"""backend/config.py — API-key storage must not hammer the OS keychain.

On macOS every keychain read of an item created by another process identity
pops an "oculiz-backend wants to access key" dialog. Reads happen on every
/api/status, /api/capabilities and query, so without caching one dialog
became an endless stream; and keyring raises on Deny, which 500'd the API.
"""

import keyring
import keyring.backend
import keyring.errors
import pytest

from backend import config


class CountingBackend(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self, deny: bool = False):
        self.store: dict[tuple[str, str], str] = {}
        self.reads = 0
        self.deny = deny

    def get_password(self, service, username):
        self.reads += 1
        if self.deny:
            raise keyring.errors.KeyringLocked("Keychain Access Denied")
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


@pytest.fixture(autouse=True)
def own_data_dir(monkeypatch, tmp_path):
    """set_key / clear_key write <data dir>/keys.json: keep it out of the repo's data/."""
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))


@pytest.fixture
def backend():
    previous = keyring.get_keyring()
    b = CountingBackend()
    keyring.set_keyring(b)
    config.reset_cache()
    yield b
    keyring.set_keyring(previous)
    config.reset_cache()


def test_repeated_reads_hit_the_keychain_once(backend):
    backend.store[(config.SERVICE_NAME, "openai_api_key")] = "sk-test"

    assert config.get_key("openai") == "sk-test"
    assert config.get_key("openai") == "sk-test"
    config.connected_providers()

    assert backend.reads == len(config.PROVIDERS)  # each provider read exactly once, ever


def test_missing_keys_are_cached_too(backend):
    assert config.get_key("anthropic") is None
    assert config.get_key("anthropic") is None
    assert backend.reads == 1


def test_keys_json_goes_to_the_test_data_dir(backend, tmp_path):
    config.set_key("mistral", "m-1234")
    assert (tmp_path / "keys.json").exists()
    assert config.key_metadata()["mistral"]["masked"] == "\u20261234"


def test_set_key_updates_cache_without_rereading(backend):
    assert config.get_key("mistral") is None
    config.set_key("mistral", "m-1")
    assert config.get_key("mistral") == "m-1"
    assert backend.reads == 1


def test_clear_key_updates_cache(backend):
    config.set_key("google", "g-1")
    assert config.get_key("google") == "g-1"
    config.clear_key("google")
    assert config.get_key("google") is None
    assert config.connected_providers()["google"] is False


def test_denied_keychain_reads_as_not_connected_and_does_not_reprompt():
    previous = keyring.get_keyring()
    denied = CountingBackend(deny=True)
    keyring.set_keyring(denied)
    config.reset_cache()
    try:
        assert config.get_key("openai") is None        # no exception
        assert config.connected_providers()["openai"] is False
        assert denied.reads == len(config.PROVIDERS)   # one attempt per provider, then remembered
    finally:
        keyring.set_keyring(previous)
        config.reset_cache()
