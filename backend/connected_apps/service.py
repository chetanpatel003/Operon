"""Connected apps for the desktop: list, connect, disconnect, and use them.

How it reaches Composio (the service that holds the app sign-ins):
  * "cloud"  — through the Oculiz cloud service (OCULIZ_CLOUD_URL) with the
               user's Oculiz sign-in. The production setup: the Composio key
               lives on Oculiz's server and users just click Connect.
  * "direct" — straight to Composio with a key kept in Windows Credential
               Manager. Developer setup, used until the cloud is deployed.
  * "none"   — neither is available; the screen explains it.

Connecting opens Composio's hosted sign-in page in the user's browser; the
app's tokens stay with Composio and never touch this PC.
"""

from __future__ import annotations

import os
import time
import uuid

import httpx
import keyring

from .. import settings as app_settings
from . import catalog
from .composio_api import Composio, ComposioError

KEY_SERVICE = "oculiz"
KEY_NAME = "composio_api_key"
CALLBACK_URL = "http://127.0.0.1:7842/apps/connected"
STATUS_TTL_S = 20

_client: Composio | None = None
_status_cache: tuple[float, list[dict]] | None = None
_connected_names: list[str] = []


class NotSetUp(ComposioError):
    def __init__(self) -> None:
        super().__init__("App connections aren't set up on this copy of Oculiz yet.", 503, "not_set_up")


class ProRequired(ComposioError):
    def __init__(self, message: str = "") -> None:
        super().__init__(message or "Connect Apps is part of Oculiz Pro. Upgrade to let Oculiz work in Gmail, Calendar, Slack, Notion and more.", 402, "pro_required")


def _is_pro() -> bool:
    from .. import oculiz_account

    return oculiz_account.plan() == "pro"


# ---------------------------------------------------------------------------- setup
def _key() -> str | None:
    try:
        return keyring.get_password(KEY_SERVICE, KEY_NAME)
    except Exception:
        return None


def _account_token() -> str | None:
    from .. import oculiz_account

    return oculiz_account.get_token()


def _server() -> str:
    from .. import oculiz_account

    return oculiz_account.server_url()


def mode() -> str:
    if _key():
        return "direct"
    if _account_token():
        return "cloud"
    return "none"


def user_id() -> str:
    """A stable id for this install's connections (direct mode)."""
    s = app_settings.load_all()
    uid = s.get("apps_user_id")
    if not uid:
        uid = "oculiz-" + uuid.uuid4().hex
        app_settings.save_raw({"apps_user_id": uid})
    return uid


async def set_key(api_key: str) -> None:
    """Developer setup: check the Composio key works, then keep it in Credential Manager."""
    global _client, _status_cache
    api_key = (api_key or "").strip()
    if len(api_key) < 10:
        raise ComposioError("That doesn't look like a Composio API key.", 400, "bad_key")
    probe = Composio(api_key)
    await probe.toolkits(user_id(), slugs=["gmail"])  # raises with a clear message if the key is wrong
    keyring.set_password(KEY_SERVICE, KEY_NAME, api_key)
    _client = probe
    _status_cache = None


def clear_key() -> None:
    global _client, _status_cache
    try:
        keyring.delete_password(KEY_SERVICE, KEY_NAME)
    except Exception:
        pass
    _client = None
    _status_cache = None


def _composio() -> Composio:
    global _client
    key = _key()
    if not key:
        raise NotSetUp()
    if _client is None or _client.api_key != key:
        _client = Composio(key)
    return _client


# ---------------------------------------------------------------------------- cloud transport
async def _cloud(method: str, path: str, **kw) -> dict:
    token = _account_token()
    if not token:
        raise NotSetUp()
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            r = await client.request(method, f"{_server()}/apps/v1{path}",
                                     headers={"Authorization": f"Bearer {token}"}, **kw)
    except httpx.HTTPError as e:
        raise ComposioError(f"Couldn't reach Oculiz's servers ({e.__class__.__name__}).", 503, "unreachable") from e
    body = r.json() if r.content else {}
    if r.status_code >= 400:
        detail = body.get("detail") if isinstance(body, dict) else None
        if r.status_code == 402:
            raise ProRequired(detail if isinstance(detail, str) else "")
        raise ComposioError(detail if isinstance(detail, str) else f"Oculiz's servers said HTTP {r.status_code}.", r.status_code)
    return body


# ---------------------------------------------------------------------------- the app list
def _merge(statuses: list[dict]) -> list[dict]:
    by = {s["slug"]: s for s in statuses}
    out = []
    for e in catalog.entries():
        s = by.get(e["slug"], {})
        out.append({**e, "connected": bool(s.get("connected")), "needs_reconnect": bool(s.get("needs_reconnect")),
                    "available": bool(s) or not statuses, "account_id": s.get("account_id", "")})
    return out


async def statuses(force: bool = False) -> list[dict]:
    """Connection state for every app in the catalogue (cached briefly)."""
    global _status_cache, _connected_names
    if not force and _status_cache and time.time() - _status_cache[0] < STATUS_TTL_S:
        return _status_cache[1]
    m = mode()
    if m == "direct":
        rows = await _composio().toolkits(user_id(), slugs=[a[0] for a in catalog.APPS])
    elif m == "cloud" and _is_pro():
        try:
            rows = (await _cloud("GET", "/apps", params={"slugs": ",".join(a[0] for a in catalog.APPS)})).get("apps", [])
        except ProRequired:
            rows = []
    else:
        rows = []  # not set up, or not Pro: nothing can be connected
    _status_cache = (time.time(), rows)
    _connected_names = [catalog.BY_SLUG[r["slug"]][1] if r["slug"] in catalog.BY_SLUG else r["name"]
                        for r in rows if r.get("connected")]
    return rows


async def list_apps(force: bool = False) -> dict:
    m = mode()
    if m == "cloud" and not _is_pro():
        m = "pro"  # catalogue visible, connecting needs Oculiz Pro
    error = ""
    rows: list[dict] = []
    if m in ("direct", "cloud"):
        try:
            rows = await statuses(force)
        except ComposioError as e:
            error = str(e)
    return {"mode": m, "apps": _merge(rows), "categories": catalog.CATEGORIES, "error": error,
            "connected": [r["slug"] for r in rows if r.get("connected")]}


async def search(query: str) -> list[dict]:
    """Apps beyond the built-in list (Composio has ~1,000)."""
    q = (query or "").strip()
    if len(q) < 2 or mode() == "none" or (mode() == "cloud" and not _is_pro()):
        return []
    if mode() == "direct":
        rows = await _composio().toolkits(user_id(), search=q, limit=24)
    else:
        rows = (await _cloud("GET", "/apps", params={"search": q})).get("apps", [])
    known = set(catalog.BY_SLUG)
    return [{**r, "category": "More apps"} for r in rows if r["slug"] not in known]


async def connect(slug: str) -> str:
    """Returns the sign-in URL to open in the browser."""
    global _status_cache
    _status_cache = None
    if mode() == "direct":
        link = await _composio().connect_link(user_id(), slug, CALLBACK_URL + f"?app={slug}")
    elif mode() == "cloud":
        if not _is_pro():
            raise ProRequired()
        link = await _cloud("POST", "/connect", json={"toolkit": slug, "callback_url": CALLBACK_URL + f"?app={slug}"})
    else:
        raise NotSetUp()
    return link["redirect_url"]


async def disconnect(slug: str) -> None:
    global _status_cache
    rows = await statuses(force=True)
    acct = next((r.get("account_id") for r in rows if r["slug"] == slug and r.get("account_id")), "")
    if not acct:
        return
    if mode() == "direct":
        await _composio().disconnect(acct)
    else:
        await _cloud("DELETE", f"/connections/{acct}")
    _status_cache = None


def connected_names() -> list[str]:
    """Last known connected apps (no network) — for prompts."""
    return list(_connected_names)


# ---------------------------------------------------------------------------- actions (for jobs)
async def find_actions(task: str) -> dict:
    if mode() == "direct":
        return await _composio().search_tools(user_id(), task)
    return await _cloud("POST", "/actions/search", json={"use_case": task})


async def run_action(tool_slug: str, arguments: dict) -> dict:
    if mode() == "direct":
        return await _composio().execute(user_id(), tool_slug, arguments)
    return await _cloud("POST", "/actions/run", json={"tool_slug": tool_slug, "arguments": arguments})


# Words in an action's name that mean it changes something or reaches other
# people. Those need the user's yes first; reading/searching doesn't.
_WRITE_WORDS = ("SEND", "CREATE", "DELETE", "REMOVE", "UPDATE", "EDIT", "MODIFY", "PATCH", "POST", "REPLY",
                "FORWARD", "MOVE", "ADD", "INSERT", "APPEND", "WRITE", "UPLOAD", "SHARE", "INVITE", "ARCHIVE",
                "TRASH", "CANCEL", "PUBLISH", "SCHEDULE", "PAY", "REFUND", "TRANSFER", "CHARGE", "MERGE",
                "CLOSE", "RENAME", "SET", "MARK", "LABEL", "ASSIGN", "COMMENT", "REACT", "STAR", "PIN",
                "UNSUBSCRIBE", "BLOCK", "BAN", "KICK", "LEAVE", "JOIN", "FOLLOW", "LIKE", "RUN", "EXECUTE",
                "TRIGGER", "DEPLOY", "RESTORE", "DUPLICATE", "COPY", "IMPORT", "EXPORT", "SUBMIT", "APPROVE")
_READ_WORDS = ("GET", "LIST", "FETCH", "SEARCH", "FIND", "READ", "RETRIEVE", "QUERY", "DESCRIBE", "LOOKUP", "VIEW",
               "DOWNLOAD", "CHECK", "COUNT")


def needs_approval(tool_slug: str) -> bool:
    words = set(tool_slug.upper().replace("-", "_").split("_"))
    if words & set(_WRITE_WORDS):
        return True
    return not (words & set(_READ_WORDS))  # unknown kind of action: ask
