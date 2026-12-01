"""Composio REST client (API v3.1): the app-connection layer.

Composio stores each user's app sign-ins (Gmail, Slack, Notion, ...) and runs
actions against those apps on their behalf; tokens never reach Oculiz. This is
the same service HeyClicky uses for its connected apps.

Used in two places with the same code:
  * cloud/apps.py — the hosted Oculiz service, which holds Oculiz's Composio
    key (the production setup: users never see a key);
  * backend/connected_apps/service.py "direct" mode — the desktop talks to
    Composio itself with a key kept in Windows Credential Manager (developer
    setup, until the cloud service is deployed).

Everything is per *user*: a stable id (Oculiz account id, or a per-install id
in direct mode). A *session* scopes one user's connected accounts and tools.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import httpx

BASE = "https://backend.composio.dev/api/v3.1"
SESSION_TTL_S = 50 * 60  # reuse a user's session for a while; it's cheap to make another


class ComposioError(RuntimeError):
    def __init__(self, message: str, status: int = 502, slug: str = ""):
        super().__init__(message)
        self.status = status
        self.slug = slug


def _friendly(status: int, body: dict | str) -> ComposioError:
    err = body.get("error") if isinstance(body, dict) else None
    msg = (err or {}).get("message") if isinstance(err, dict) else None
    slug = (err or {}).get("slug", "") if isinstance(err, dict) else ""
    if status in (401, 403):
        return ComposioError("The app-connection service rejected Oculiz's key. Check the Composio API key.", status, slug or "unauthorized")
    if status == 429:
        return ComposioError("Too many requests to the app-connection service. Try again in a moment.", status, slug or "rate_limited")
    return ComposioError(msg or f"App-connection service error (HTTP {status}).", status, slug)


@dataclass
class _Session:
    id: str
    made_at: float = field(default_factory=time.time)


class Composio:
    """One instance per API key. Thread/async-safe enough for our use (dict ops)."""

    def __init__(self, api_key: str, timeout: float = 30.0):
        self.api_key = api_key
        self.timeout = timeout
        self._sessions: dict[str, _Session] = {}

    # -- plumbing ----------------------------------------------------------------
    async def _call(self, method: str, path: str, *, params: dict | None = None, json: dict | None = None) -> dict:
        headers = {"x-api-key": self.api_key, "Content-Type": "application/json", "User-Agent": "oculiz"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                r = await client.request(method, BASE + path, params=params, json=json, headers=headers)
        except httpx.HTTPError as e:
            raise ComposioError(f"Couldn't reach the app-connection service ({e.__class__.__name__}).", 503, "unreachable") from e
        try:
            body = r.json() if r.content else {}
        except ValueError:
            body = r.text[:300]
        if r.status_code >= 400:
            raise _friendly(r.status_code, body)
        return body if isinstance(body, dict) else {"data": body}

    async def session(self, user_id: str, fresh: bool = False) -> str:
        s = self._sessions.get(user_id)
        if s and not fresh and time.time() - s.made_at < SESSION_TTL_S:
            return s.id
        body = await self._call("POST", "/tool_router/session", json={
            "user_id": user_id,
            # Oculiz shows its own Connect cards; the agent doesn't hand out links itself.
            "manage_connections": {"enable": False},
            # No remote code sandbox: Oculiz runs its own tools on the user's PC.
            "workbench": {"enable": False},
        })
        sid = body.get("session_id")
        if not sid:
            raise ComposioError("The app-connection service didn't start a session.")
        self._sessions[user_id] = _Session(sid)
        return sid

    async def _with_session(self, user_id: str, fn):
        """Run fn(session_id); if the session has expired server-side, make a new one once."""
        sid = await self.session(user_id)
        try:
            return await fn(sid)
        except ComposioError as e:
            if e.status in (404, 410):
                sid = await self.session(user_id, fresh=True)
                return await fn(sid)
            raise

    # -- apps (toolkits) ------------------------------------------------------------
    async def toolkits(self, user_id: str, *, slugs: list[str] | None = None, search: str = "",
                       connected_only: bool = False, limit: int = 50) -> list[dict]:
        """Apps with this user's connection state. `slugs` asks for specific apps
        (fetched in pages of 50)."""

        async def run(sid: str) -> list[dict]:
            out: list[dict] = []
            groups = [slugs[i:i + 50] for i in range(0, len(slugs), 50)] if slugs else [None]
            for group in groups:
                cursor = None
                while True:
                    params: dict = {"limit": min(50, limit)}
                    if group:
                        params["toolkits"] = ",".join(group)
                    if search:
                        params["search"] = search
                    if connected_only:
                        params["is_connected"] = "true"
                    if cursor:
                        params["cursor"] = cursor
                    body = await self._call("GET", f"/tool_router/session/{sid}/toolkits", params=params)
                    out.extend(_toolkit(item) for item in body.get("items") or [])
                    cursor = body.get("next_cursor")
                    if not cursor or (not group and len(out) >= limit):
                        break
            return out

        return await self._with_session(user_id, run)

    async def connect_link(self, user_id: str, toolkit: str, callback_url: str | None = None) -> dict:
        """A hosted sign-in page for this app. Returns {redirect_url, connected_account_id}."""

        async def run(sid: str) -> dict:
            payload: dict = {"toolkit": toolkit}
            if callback_url:
                payload["callback_url"] = callback_url
            body = await self._call("POST", f"/tool_router/session/{sid}/link", json=payload)
            if not body.get("redirect_url"):
                raise ComposioError("Couldn't get a sign-in link for that app.")
            return {"redirect_url": body["redirect_url"], "connected_account_id": body.get("connected_account_id", "")}

        return await self._with_session(user_id, run)

    async def disconnect(self, connected_account_id: str) -> None:
        await self._call("DELETE", f"/connected_accounts/{connected_account_id}", params={"revoke_on_delete": "true"})

    # -- actions ---------------------------------------------------------------------
    async def search_tools(self, user_id: str, use_case: str) -> dict:
        """Find the actions for a task, e.g. "send an email with Gmail".
        Returns {tools: [{slug, toolkit, description, parameters}], connections: [...]}"""

        async def run(sid: str) -> dict:
            body = await self._call("POST", f"/tool_router/session/{sid}/search",
                                    json={"queries": [{"use_case": use_case[:1000]}]})
            schemas = body.get("tool_schemas") or {}
            results = (body.get("results") or [{}])[0]
            order = list(results.get("primary_tool_slugs") or []) + list(results.get("related_tool_slugs") or [])
            tools = []
            for slug in order:
                s = schemas.get(slug) or {}
                tools.append({
                    "slug": slug,
                    "toolkit": s.get("toolkit", ""),
                    "description": (s.get("description") or "")[:600],
                    "parameters": s.get("input_parameters") or s.get("input_schema") or {},
                })
            conns = [{
                "toolkit": c.get("toolkit", ""),
                "connected": bool(c.get("has_active_connection")),
                "message": c.get("status_message", ""),
            } for c in body.get("toolkit_connection_statuses") or []]
            return {"tools": tools[:8], "connections": conns, "guidance": results.get("execution_guidance") or ""}

        return await self._with_session(user_id, run)

    async def execute(self, user_id: str, tool_slug: str, arguments: dict) -> dict:
        async def run(sid: str) -> dict:
            body = await self._call("POST", f"/tool_router/session/{sid}/execute",
                                    json={"tool_slug": tool_slug, "arguments": arguments or {}})
            kind = body.get("result_type") or ("failed" if body.get("error") else "completed")
            return {"ok": kind == "completed" and not body.get("error"), "result_type": kind,
                    "data": body.get("data"), "error": body.get("error")}

        return await self._with_session(user_id, run)


def _toolkit(item: dict) -> dict:
    meta = item.get("meta") or {}
    acct = item.get("connected_account") or None
    status = ""
    if isinstance(acct, dict):
        status = str(acct.get("status") or "").upper()
    return {
        "slug": item.get("slug", ""),
        "name": item.get("name", "") or item.get("slug", ""),
        "description": (meta.get("description") or "")[:240],
        "logo": meta.get("logo") or "",
        "no_auth": bool(item.get("is_no_auth")),
        "managed": bool(item.get("composio_managed_auth_schemes")),
        "connected": status == "ACTIVE" or (bool(acct) and not status),
        "needs_reconnect": status in ("EXPIRED", "FAILED", "INACTIVE"),
        "pending": status in ("INITIATED", "INITIALIZING"),
        "account_id": (acct or {}).get("id", "") if isinstance(acct, dict) else "",
    }
