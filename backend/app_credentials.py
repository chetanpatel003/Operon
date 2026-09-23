"""BYOK storage for OAuth app client credentials — the client_id/secret each
connected app or sign-in provider needs, supplied by the user after they
register their own developer app with that service. Same OS-keychain-backed
pattern as config.py's AI provider keys, kept in a separate keyring service
namespace so the two never collide.
"""

from __future__ import annotations

import json

import keyring

SERVICE_NAME = "oculiz_apps"


def _key(provider_id: str) -> str:
    return f"{provider_id}_credentials"


def set_credentials(
    provider_id: str,
    client_id: str,
    client_secret: str | None = None,
    apple_team_id: str | None = None,
    apple_key_id: str | None = None,
    apple_private_key: str | None = None,
) -> None:
    payload = {
        "client_id": client_id,
        "client_secret": client_secret,
        "apple_team_id": apple_team_id,
        "apple_key_id": apple_key_id,
        "apple_private_key": apple_private_key,
    }
    keyring.set_password(SERVICE_NAME, _key(provider_id), json.dumps(payload))


def get_credentials(provider_id: str) -> dict | None:
    raw = keyring.get_password(SERVICE_NAME, _key(provider_id))
    if raw:
        return json.loads(raw)
    return oculiz_default(provider_id)


def oculiz_default(provider_id: str) -> dict | None:
    """Oculiz's own bundled credentials for the few providers where that's
    actually safe to ship (currently: Google's Desktop-app client — see
    oculiz_shared_credentials.py for why that one specifically is fine).
    A user's own pasted credentials (checked first, above) always win."""
    if provider_id == "google":
        from .oculiz_shared_credentials import google_desktop_credentials

        return google_desktop_credentials()
    return None


def has_oculiz_default(provider_id: str) -> bool:
    return oculiz_default(provider_id) is not None


def has_credentials(provider_id: str) -> bool:
    creds = get_credentials(provider_id)
    return bool(creds and creds.get("client_id"))


def clear_credentials(provider_id: str) -> None:
    try:
        keyring.delete_password(SERVICE_NAME, _key(provider_id))
    except keyring.errors.PasswordDeleteError:
        pass
