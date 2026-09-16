"""API key storage. Keys live in the OS credential store (Windows Credential
Manager / macOS Keychain via `keyring`) and are never written to disk in
plain text or sent anywhere except the provider they belong to.
"""

from __future__ import annotations

import keyring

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


def set_key(provider: str, api_key: str) -> None:
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider: {provider}")
    keyring.set_password(SERVICE_NAME, PROVIDERS[provider], api_key)


def get_key(provider: str) -> str | None:
    if provider not in PROVIDERS:
        return None
    return keyring.get_password(SERVICE_NAME, PROVIDERS[provider])


def clear_key(provider: str) -> None:
    if provider not in PROVIDERS:
        return
    try:
        keyring.delete_password(SERVICE_NAME, PROVIDERS[provider])
    except keyring.errors.PasswordDeleteError:
        pass


def connected_providers() -> dict[str, bool]:
    return {p: bool(get_key(p)) for p in PROVIDERS}
