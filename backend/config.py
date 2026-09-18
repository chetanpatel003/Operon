"""API key storage. Keys live in the OS credential store (Windows Credential
Manager / macOS Keychain via `keyring`) and are never written to disk in
plain text or sent anywhere except the provider they belong to.

Reads are cached for the life of the process. The OS store is consulted at
most once per provider (and refreshed on set/clear), because every read is
potentially an interactive event: on macOS, reading an item created under a
different process identity pops an "operon-backend wants to access key"
dialog, and these reads sit on hot paths (/api/status, /api/capabilities,
every query) — uncached, one dialog became an endless stream, and a Deny
raised out of keyring and 500'd the API.
"""

from __future__ import annotations

import sys

import keyring
import keyring.errors

SERVICE_NAME = "operon"

# provider -> keyring username
PROVIDERS = {
    "anthropic": "anthropic_api_key",
    "openai": "openai_api_key",
    "google": "google_api_key",
    "perplexity": "perplexity_api_key",
    "azure_openai": "azure_openai_api_key",
    "mistral": "mistral_api_key",
    "deepseek": "deepseek_api_key",
}

# provider -> key (None = absent or access denied). A provider is looked up in
# the OS store only while it has no entry here.
_cache: dict[str, str | None] = {}


def reset_cache() -> None:
    _cache.clear()


def set_key(provider: str, api_key: str) -> None:
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider: {provider}")
    keyring.set_password(SERVICE_NAME, PROVIDERS[provider], api_key)
    _cache[provider] = api_key


def get_key(provider: str) -> str | None:
    if provider not in PROVIDERS:
        return None
    if provider in _cache:
        return _cache[provider]
    try:
        value = keyring.get_password(SERVICE_NAME, PROVIDERS[provider])
    except keyring.errors.KeyringError as e:
        # User denied the keychain prompt (or the store is locked). Treat as
        # "not connected" and remember that for this run rather than asking
        # again on the next request; re-entering the key in Settings goes
        # through set_key() and clears this.
        print(f"[config] keychain read for {provider!r} failed: {e}", file=sys.stderr)
        value = None
    _cache[provider] = value
    return value


def clear_key(provider: str) -> None:
    if provider not in PROVIDERS:
        return
    try:
        keyring.delete_password(SERVICE_NAME, PROVIDERS[provider])
    except keyring.errors.PasswordDeleteError:
        pass
    _cache[provider] = None


def connected_providers() -> dict[str, bool]:
    return {p: bool(get_key(p)) for p in PROVIDERS}
