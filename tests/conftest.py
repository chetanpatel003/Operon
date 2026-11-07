"""Suite-wide isolation.

No test may touch the real OS credential store: on macOS a read from a
binary the Keychain item wasn't created by (the dev venv's Python) pops a
"wants to use your confidential information" password dialog — and blocks
the test on it until someone answers. Every test starts on an in-memory
keyring; tests that need a specific backend still install their own.
"""

import keyring
import keyring.backend
import pytest

from backend import config


class InMemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self):
        self.store = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.store:
            raise keyring.errors.PasswordDeleteError(username)
        del self.store[(service, username)]


@pytest.fixture(autouse=True)
def _isolated_credentials(tmp_path, monkeypatch):
    previous = keyring.get_keyring()
    keyring.set_keyring(InMemoryKeyring())
    monkeypatch.setattr(config, "_migration_marker_path", lambda: tmp_path / ".legacy-keys-migrated")
    config.reset_cache()
    yield
    keyring.set_keyring(previous)
    config.reset_cache()
