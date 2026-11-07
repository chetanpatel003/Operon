"""Keychain prompts: the suite never reaches the real Keychain, and the
pre-rebrand key migration runs once ever, not on every launch."""

import keyring

from backend import config
from tests.test_config_keys import CountingBackend


def test_suite_never_uses_the_real_os_keychain():
    # pytest loads conftest under its own module name, so compare by name
    # rather than importing the class (that import would be a second copy).
    assert type(keyring.get_keyring()).__name__ == "InMemoryKeyring"


def test_legacy_migration_runs_once_then_never_reads_the_keychain_again(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_meta_path", lambda: tmp_path / "keys.json")
    backend = CountingBackend()
    keyring.set_keyring(backend)
    backend.store[(config.LEGACY_SERVICE_NAME, "openai_api_key")] = "sk-old"

    assert config.migrate_legacy_keys() == ["openai"]
    reads_after_first_launch = backend.reads

    assert config.migrate_legacy_keys() == []
    assert backend.reads == reads_after_first_launch  # no keychain access at all on later launches


def test_a_denied_prompt_is_not_asked_again_next_launch(tmp_path, monkeypatch):
    """Denying the macOS dialog for an old key must not bring it back on
    every launch; the user can re-enter that key in Settings instead."""
    monkeypatch.setattr(config, "_meta_path", lambda: tmp_path / "keys.json")
    backend = CountingBackend(deny=True)
    keyring.set_keyring(backend)

    config.migrate_legacy_keys()
    reads_after_first_launch = backend.reads

    config.migrate_legacy_keys()
    assert backend.reads == reads_after_first_launch
