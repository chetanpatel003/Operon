"""macOS: every secret lives in ONE keychain item.

The macOS keychain asks the user's permission per item, per app identity,
and each unnotarised rebuild is a new identity. With ~8 separate items
(API keys, sign-in tokens, app logins) that was ~8 password dialogs after
every rebuild. The vault folds them into one item: one dialog.
"""

import keyring.errors
import pytest

from backend import keychain_vault
from tests.test_config_keys import CountingBackend

VAULT = (keychain_vault.VAULT_SERVICE, keychain_vault.VAULT_ITEM)


@pytest.fixture
def inner():
    return CountingBackend()


def test_many_secrets_cost_one_keychain_read(inner):
    v = keychain_vault.VaultKeyring(inner)
    v.set_password("oculiz", "openai_api_key", "sk-1")
    v.set_password("oculiz", "google_api_key", "g-1")
    v.set_password("oculiz_account", "token", "t-1")

    fresh = keychain_vault.VaultKeyring(inner)  # next launch
    inner.reads = 0
    assert fresh.get_password("oculiz", "openai_api_key") == "sk-1"
    assert fresh.get_password("oculiz", "google_api_key") == "g-1"
    assert fresh.get_password("oculiz_account", "token") == "t-1"
    assert inner.reads == 1  # just the vault item

    # Only the vault item exists in the real keychain.
    assert set(inner.store) == {VAULT}


def test_existing_separate_items_are_moved_in_once(inner):
    inner.store[("oculiz", "openrouter_api_key")] = "sk-or-old"
    v = keychain_vault.VaultKeyring(inner)

    assert v.get_password("oculiz", "openrouter_api_key") == "sk-or-old"

    fresh = keychain_vault.VaultKeyring(inner)
    inner.reads = 0
    assert fresh.get_password("oculiz", "openrouter_api_key") == "sk-or-old"
    assert inner.reads == 1  # from the vault, not the old item


def test_a_missing_secret_is_looked_up_in_the_old_place_only_once(inner):
    v = keychain_vault.VaultKeyring(inner)
    assert v.get_password("oculiz", "mistral_api_key") is None

    fresh = keychain_vault.VaultKeyring(inner)
    inner.reads = 0
    assert fresh.get_password("oculiz", "mistral_api_key") is None
    assert inner.reads == 1  # vault only; the old item isn't asked about again


def test_deleting_a_secret_does_not_bring_back_its_old_item(inner):
    inner.store[("oculiz", "openai_api_key")] = "sk-old"
    v = keychain_vault.VaultKeyring(inner)
    assert v.get_password("oculiz", "openai_api_key") == "sk-old"

    v.delete_password("oculiz", "openai_api_key")

    assert keychain_vault.VaultKeyring(inner).get_password("oculiz", "openai_api_key") is None


def test_deleting_an_unknown_secret_raises_like_keyring_does(inner):
    with pytest.raises(keyring.errors.PasswordDeleteError):
        keychain_vault.VaultKeyring(inner).delete_password("oculiz", "nope")


def test_a_denied_vault_is_asked_for_once_per_launch():
    inner = CountingBackend(deny=True)
    v = keychain_vault.VaultKeyring(inner)

    for _ in range(3):
        with pytest.raises(keyring.errors.KeyringError):
            v.get_password("oculiz", "openai_api_key")
    assert inner.reads == 1


def test_install_wraps_only_on_macos(monkeypatch):
    seen = {}
    monkeypatch.setattr(keychain_vault.keyring, "get_keyring", lambda: CountingBackend())
    monkeypatch.setattr(keychain_vault.keyring, "set_keyring", lambda k: seen.setdefault("k", k))

    monkeypatch.setattr(keychain_vault.sys, "platform", "win32")
    keychain_vault.install()
    assert "k" not in seen

    monkeypatch.setattr(keychain_vault.sys, "platform", "darwin")
    keychain_vault.install()
    assert isinstance(seen["k"], keychain_vault.VaultKeyring)
