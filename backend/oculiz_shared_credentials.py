"""Oculiz's own OAuth client credentials for providers whose client TYPE
means the secret genuinely isn't confidential — a Google "Desktop app"
OAuth client, specifically. Google's installed-app OAuth guidance (a
"Desktop app" client, RFC 8252) has no pre-registered redirect URI at
all — any app can claim it owns a given loopback redirect
(http://127.0.0.1:<port>/...) simply by being the process listening on
that port on the user's own machine at that moment, which only the
genuine local user can be. Security here comes from PKCE + the OS owning
localhost, not from keeping this value out of source control — see
https://developers.google.com/identity/protocols/oauth2/native-app.

That said, the real values still don't belong in git-tracked source: they
live in backend/oculiz_credentials.json (gitignored), the exact same
gitignored-JSON-file pattern cloud/oauth.py already uses for its own
managed-provider credentials. Empty/missing by default: every call site
below degrades to "not configured" rather than crashing, same as every
other optional-credential path in this app.
"""

from __future__ import annotations

import json

from . import paths

_CREDENTIALS_PATH = paths.oculiz_credentials_path()
_cache: dict | None = None


def _load() -> dict:
    global _cache
    if _cache is not None:
        return _cache
    if _CREDENTIALS_PATH.exists():
        try:
            # utf-8-sig tolerates a BOM, which Notepad/PowerShell commonly
            # write and which plain utf-8 decoding chokes on — see the
            # identical fix in cloud/oauth.py::_load_credentials.
            _cache = json.loads(_CREDENTIALS_PATH.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, OSError):
            _cache = {}
    else:
        _cache = {}
    return _cache


def reload_credentials() -> None:
    global _cache
    _cache = None


def google_desktop_credentials() -> dict | None:
    creds = _load().get("google_desktop")
    if not creds or not creds.get("client_id"):
        return None
    return {"client_id": creds["client_id"], "client_secret": creds.get("client_secret") or None}
