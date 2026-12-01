"""Connected apps, hosted: the production path for the desktop's Connect Apps.

The desktop never sees the Composio key. It calls these endpoints with the
user's Oculiz sign-in; every Composio call is made as that user's own
Composio user id, so one person's connections are never visible to another.
"""

from __future__ import annotations

import os
import re

from backend.connected_apps.composio_api import Composio, ComposioError

COMPOSIO_API_KEY = os.environ.get("COMPOSIO_API_KEY", "")
_client: Composio | None = None

# Where Composio may send the browser after sign-in: only the desktop app's
# own local page (never an arbitrary site).
_CALLBACK_RE = re.compile(r"^http://127\.0\.0\.1:7842/apps/connected(\?[A-Za-z0-9_=&.-]*)?$")


class AppsError(RuntimeError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def client() -> Composio:
    global _client
    if not COMPOSIO_API_KEY:
        raise AppsError("Connected apps aren't configured on this server.", 503)
    if _client is None:
        _client = Composio(COMPOSIO_API_KEY)
    return _client


def composio_user(account_id: str) -> str:
    return "oculiz-acct-" + account_id


async def list_apps(account_id: str, slugs: str = "", search: str = "") -> list[dict]:
    wanted = [s for s in slugs.split(",") if re.fullmatch(r"[a-z0-9_]{1,40}", s)][:120]
    if search:
        return await client().toolkits(composio_user(account_id), search=search[:60], limit=24)
    return await client().toolkits(composio_user(account_id), slugs=wanted or None)


async def connect(account_id: str, toolkit: str, callback_url: str | None) -> dict:
    if not re.fullmatch(r"[a-z0-9_]{1,40}", toolkit or ""):
        raise AppsError("Unknown app.")
    if callback_url and not _CALLBACK_RE.match(callback_url):
        callback_url = None
    return await client().connect_link(composio_user(account_id), toolkit, callback_url)


async def disconnect(account_id: str, connected_account_id: str) -> None:
    # Only ever delete an account that belongs to this user.
    rows = await client().toolkits(composio_user(account_id), connected_only=True, limit=200)
    if connected_account_id not in {r.get("account_id") for r in rows}:
        raise AppsError("That connection doesn't belong to you.", 404)
    await client().disconnect(connected_account_id)


async def search_actions(account_id: str, use_case: str) -> dict:
    return await client().search_tools(composio_user(account_id), use_case or "")


async def run_action(account_id: str, tool_slug: str, arguments: dict) -> dict:
    if not re.fullmatch(r"[A-Z0-9_]{3,120}", tool_slug or ""):
        raise AppsError("Unknown action.")
    return await client().execute(composio_user(account_id), tool_slug, arguments or {})


__all__ = ["AppsError", "ComposioError", "list_apps", "connect", "disconnect", "search_actions", "run_action"]
