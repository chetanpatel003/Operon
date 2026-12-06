"""API key storage. Keys live in the OS credential store (Windows Credential
Manager / macOS Keychain via `keyring`) and are never written to disk in
plain text or sent anywhere except the provider they belong to.

Reads are cached for the life of the process. The OS store is consulted at
most once per provider (and refreshed on set/clear), because every read is
potentially an interactive event: on macOS, reading an item created under a
different process identity pops an "oculiz-backend wants to access key"
dialog, and these reads sit on hot paths (/api/status, /api/capabilities,
every query) — uncached, one dialog became an endless stream, and a Deny
raised out of keyring and 500'd the API.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

import keyring
import keyring.errors

from .paths import data_dir

# Renamed from "operon" during the Oculiz rebrand — a fresh install reads
# under this new service name, so previously-saved keys (stored under the
# old "operon" service) won't show as connected until re-entered once.
SERVICE_NAME = "oculiz"

# provider -> keyring username
PROVIDERS = {
    "openrouter": "openrouter_api_key",
    "anthropic": "anthropic_api_key",
    "openai": "openai_api_key",
    "google": "google_api_key",
    "perplexity": "perplexity_api_key",
    "azure_openai": "azure_openai_api_key",
    "mistral": "mistral_api_key",
    "deepseek": "deepseek_api_key",
    "groq": "groq_api_key",
    "xai": "xai_api_key",
}

# provider -> key (None = absent or access denied). A provider is looked up in
# the OS store only while it has no entry here.
_cache: dict[str, str | None] = {}


def reset_cache() -> None:
    _cache.clear()


def set_key(provider: str, api_key: str) -> None:
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider: {provider}")
    from . import edition

    if not edition.own_keys():
        raise ValueError("This version of Oculiz uses Oculiz AI only; own AI keys aren't used.")
    keyring.set_password(SERVICE_NAME, PROVIDERS[provider], api_key)
    _cache[provider] = api_key
    meta = _load_meta()
    meta[provider] = {"added_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _save_meta(meta)


def get_key(provider: str) -> str | None:
    if provider not in PROVIDERS:
        return None
    from . import edition

    if not edition.own_keys():
        return None  # F51: v1 never reads (or uses) a provider key; saved ones stay untouched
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
    from . import edition

    if not edition.own_keys():
        return  # F51: keys saved before v1 are never deleted by it
    try:
        keyring.delete_password(SERVICE_NAME, PROVIDERS[provider])
    except keyring.errors.PasswordDeleteError:
        pass
    _cache[provider] = None
    meta = _load_meta()
    meta.pop(provider, None)
    _save_meta(meta)


def connected_providers() -> dict[str, bool]:
    return {p: bool(get_key(p)) for p in PROVIDERS}


# --- Key metadata -----------------------------------------------------
# Everything the Settings "keys" list shows about a key EXCEPT the key: when
# it was added, and its last four characters. Non-secret by construction, so
# it lives in a plain JSON file next to settings.json rather than the OS
# credential store (which has no room for it and would cost another
# interactive read to get at).


def _meta_path():
    return data_dir() / "keys.json"


def _load_meta() -> dict:
    try:
        return json.loads(_meta_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save_meta(meta: dict) -> None:
    path = _meta_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, indent=2), encoding="utf-8")


def mask_key(api_key: str) -> str:
    """Last four characters only — enough to tell two keys apart, useless
    to anyone who sees a screenshot of the Settings screen."""
    if not api_key:
        return ""
    return "\u2026" + api_key[-4:]


def key_metadata() -> dict[str, dict]:
    """Per-provider {connected, masked, added_at} for the Settings list.
    Never returns the key itself."""
    meta = _load_meta()
    out = {}
    for provider in PROVIDERS:
        key = get_key(provider)  # cached; no extra credential-store reads
        out[provider] = {
            "connected": bool(key),
            "masked": mask_key(key) if key else "",
            "added_at": meta.get(provider, {}).get("added_at") if key else None,
        }
    return out


def key_store_label() -> str:
    """Human name of the OS credential store, for Settings copy that used to
    say "Windows Credential Manager" on every platform."""
    if sys.platform == "darwin":
        return "macOS Keychain"
    if sys.platform == "win32":
        return "Windows Credential Manager"
    return "the system keyring"
