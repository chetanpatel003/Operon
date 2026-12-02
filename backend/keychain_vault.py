"""macOS: keep every Oculiz secret in ONE keychain item.

The macOS keychain asks permission per item and per app identity. Oculiz
builds aren't signed with an Apple Developer ID, so each rebuild is a new
identity, and with every API key, sign-in token and app login in its own
item that meant one "oculiz-backend wants to access key" dialog per secret
after every rebuild (~8). Here they all live in one JSON item, so it's one
dialog. (Windows Credential Manager never prompts, so Windows is untouched.)

Installed as a wrapper around the real keyring backend, so the code that
stores secrets (config, oculiz_account, pro_account, oauth_engine,
app_credentials, connected_apps, secure_store) keeps calling keyring as-is.

Secrets saved by earlier builds as separate items are moved in the first
time each one is asked for, then never read from the old place again.
"""

from __future__ import annotations

import json
import sys
import threading

import keyring
import keyring.backend
import keyring.errors

VAULT_SERVICE = "oculiz_vault"
VAULT_ITEM = "secrets"
# Inside the vault: "<service>\x1f<username>" -> secret, plus the list of
# names already looked up in the old separate items.
_SEP = "\x1f"
_CHECKED = "__checked_old_items__"


def _key(service: str, username: str) -> str:
    return f"{service}{_SEP}{username}"


class VaultKeyring(keyring.backend.KeyringBackend):
    priority = 1  # never auto-selected; only installed explicitly

    def __init__(self, inner: keyring.backend.KeyringBackend):
        super().__init__()
        self._inner = inner
        self._lock = threading.RLock()
        self._data: dict | None = None
        self._denied: keyring.errors.KeyringError | None = None

    # -- the one real keychain item -----------------------------------------

    def _load(self) -> dict:
        if self._data is not None:
            return self._data
        if self._denied is not None:
            # The user said no (or the keychain is locked): don't ask again
            # until next launch; one dialog per launch at most.
            raise self._denied
        try:
            raw = self._inner.get_password(VAULT_SERVICE, VAULT_ITEM)
        except keyring.errors.KeyringError as e:
            self._denied = e
            raise
        try:
            self._data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            self._data = {}
        return self._data

    def _save(self) -> None:
        self._inner.set_password(VAULT_SERVICE, VAULT_ITEM, json.dumps(self._data))

    # -- keyring API ---------------------------------------------------------

    def get_password(self, service: str, username: str) -> str | None:
        with self._lock:
            data = self._load()
            k = _key(service, username)
            if k in data:
                return data[k]
            checked = data.setdefault(_CHECKED, [])
            if k in checked:
                return None
            # Saved by an earlier build as its own item: move it in, once.
            # (This read may show its own dialog, but only ever once.)
            old = self._inner.get_password(service, username)
            checked.append(k)
            if old is not None:
                data[k] = old
            self._save()
            return old

    def set_password(self, service: str, username: str, password: str) -> None:
        with self._lock:
            data = self._load()
            data[_key(service, username)] = password
            k = _key(service, username)
            if k not in data.setdefault(_CHECKED, []):
                data[_CHECKED].append(k)  # the vault copy is now the real one
            self._save()

    def delete_password(self, service: str, username: str) -> None:
        with self._lock:
            data = self._load()
            k = _key(service, username)
            if k not in data:
                raise keyring.errors.PasswordDeleteError("not found")
            del data[k]
            if k not in data.setdefault(_CHECKED, []):
                data[_CHECKED].append(k)  # so an old separate item can't come back
            self._save()


def install() -> None:
    """Wrap the system keyring in the vault. macOS only, idempotent."""
    if sys.platform != "darwin":
        return
    current = keyring.get_keyring()
    if isinstance(current, VaultKeyring):
        return
    keyring.set_keyring(VaultKeyring(current))
