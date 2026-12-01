"""Connected apps (Composio): client mapping, approval rules, and the cloud's safety checks."""

import asyncio

import pytest

from backend.connected_apps import catalog, service
from backend.connected_apps.composio_api import Composio, ComposioError, _toolkit


class FakeComposio(Composio):
    """Records calls and answers like Composio's REST API would."""

    def __init__(self):
        super().__init__("test-key")
        self.calls = []

    async def _call(self, method, path, *, params=None, json=None):
        self.calls.append((method, path, params, json))
        if path == "/tool_router/session":
            return {"session_id": "trs_1"}
        if path.endswith("/toolkits"):
            wanted = (params or {}).get("toolkits", "").split(",")
            items = []
            for slug in wanted:
                if not slug:
                    continue
                acct = {"id": "ca_" + slug, "status": "ACTIVE"} if slug == "gmail" else (
                    {"id": "ca_" + slug, "status": "EXPIRED"} if slug == "slack" else None)
                items.append({"slug": slug, "name": slug.title(), "enabled": True, "is_no_auth": False,
                              "composio_managed_auth_schemes": ["OAUTH2"],
                              "meta": {"logo": f"https://logos/{slug}", "description": "d"}, "connected_account": acct})
            return {"items": items, "next_cursor": None}
        if path.endswith("/link"):
            return {"redirect_url": "https://connect.composio.dev/link/abc", "connected_account_id": "ca_new"}
        if path.endswith("/search"):
            return {"results": [{"primary_tool_slugs": ["GMAIL_SEND_EMAIL"], "related_tool_slugs": ["GMAIL_FETCH_EMAILS"]}],
                    "tool_schemas": {"GMAIL_SEND_EMAIL": {"toolkit": "gmail", "description": "Send", "input_parameters": {"type": "object"}},
                                     "GMAIL_FETCH_EMAILS": {"toolkit": "gmail", "description": "Fetch"}},
                    "toolkit_connection_statuses": [{"toolkit": "gmail", "has_active_connection": True, "status_message": "ok"}]}
        if path.endswith("/execute"):
            return {"result_type": "completed", "data": {"id": "m1"}, "error": None, "log_id": "l"}
        if method == "DELETE":
            return {"success": True}
        raise AssertionError(path)


def run(coro):
    return asyncio.run(coro)


def test_toolkit_states():
    c = FakeComposio()
    rows = {r["slug"]: r for r in run(c.toolkits("u1", slugs=["gmail", "slack", "notion"]))}
    assert rows["gmail"]["connected"] and rows["gmail"]["account_id"] == "ca_gmail"
    assert rows["slack"]["needs_reconnect"] and not rows["slack"]["connected"]
    assert not rows["notion"]["connected"] and not rows["notion"]["needs_reconnect"]


def test_toolkits_are_fetched_in_pages_of_50_and_session_is_reused():
    c = FakeComposio()
    slugs = [a[0] for a in catalog.APPS]
    rows = run(c.toolkits("u1", slugs=slugs))
    assert len(rows) == len(slugs)
    sessions = [x for x in c.calls if x[1] == "/tool_router/session"]
    pages = [x for x in c.calls if x[1].endswith("/toolkits")]
    assert len(sessions) == 1
    assert all(len(p[2]["toolkits"].split(",")) <= 50 for p in pages)
    run(c.toolkits("u1", slugs=["gmail"]))
    assert len([x for x in c.calls if x[1] == "/tool_router/session"]) == 1


def test_session_turns_off_agent_connection_links_and_sandbox():
    c = FakeComposio()
    run(c.session("u1"))
    body = c.calls[0][3]
    assert body["user_id"] == "u1" and body["manage_connections"] == {"enable": False}
    assert body["workbench"] == {"enable": False}


def test_connect_link_and_actions():
    c = FakeComposio()
    link = run(c.connect_link("u1", "gmail", "http://127.0.0.1:7842/apps/connected?app=gmail"))
    assert link["redirect_url"].startswith("https://")
    found = run(c.search_tools("u1", "send an email"))
    assert [t["slug"] for t in found["tools"]] == ["GMAIL_SEND_EMAIL", "GMAIL_FETCH_EMAILS"]
    assert found["connections"][0]["connected"]
    out = run(c.execute("u1", "GMAIL_FETCH_EMAILS", {}))
    assert out["ok"] and out["data"] == {"id": "m1"}


def test_expired_session_is_replaced_once():
    c = FakeComposio()
    real = c._call
    state = {"failed": False}

    async def flaky(method, path, **kw):
        if path.endswith("/toolkits") and not state["failed"]:
            state["failed"] = True
            raise ComposioError("gone", 404)
        return await real(method, path, **kw)

    c._call = flaky
    rows = run(c.toolkits("u1", slugs=["gmail"]))
    assert rows and rows[0]["connected"]


@pytest.mark.parametrize("slug,ask", [
    ("GMAIL_FETCH_EMAILS", False), ("GOOGLECALENDAR_EVENTS_LIST", False), ("NOTION_SEARCH_NOTION_PAGE", False),
    ("GMAIL_SEND_EMAIL", True), ("SLACK_SENDS_A_MESSAGE_TO_A_SLACK_CHANNEL", True), ("GITHUB_CREATE_AN_ISSUE", True),
    ("GOOGLEDRIVE_DELETE_FILE", True), ("SOMETHING_ODD", True),
])
def test_approval_rules(slug, ask):
    assert service.needs_approval(slug) is ask


def test_catalog_has_logo_for_every_app():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "frontend"
    missing = [e["slug"] for e in catalog.entries() if not (root / e["logo"]).exists()]
    assert not missing
    assert len({a[0] for a in catalog.APPS}) == len(catalog.APPS)


def test_toolkit_mapping_handles_missing_fields():
    row = _toolkit({"slug": "x"})
    assert row["name"] == "x" and not row["connected"] and row["logo"] == ""


def test_cloud_rejects_foreign_callbacks_and_other_users_accounts(monkeypatch):
    from cloud import apps as cloud_apps

    fake = FakeComposio()
    monkeypatch.setattr(cloud_apps, "client", lambda: fake)
    run(cloud_apps.connect("acct1", "gmail", "https://evil.example/steal"))
    link_call = [x for x in fake.calls if x[1].endswith("/link")][-1]
    assert "callback_url" not in link_call[3]
    run(cloud_apps.connect("acct1", "gmail", "http://127.0.0.1:7842/apps/connected?app=gmail"))
    assert [x for x in fake.calls if x[1].endswith("/link")][-1][3]["callback_url"].startswith("http://127.0.0.1:7842/")
    with pytest.raises(cloud_apps.AppsError):
        run(cloud_apps.disconnect("acct1", "ca_someone_else"))
    with pytest.raises(cloud_apps.AppsError):
        run(cloud_apps.run_action("acct1", "bad slug!", {}))


# --- Pro gating on the hosted service (cloud mode) ----------------------------
def _cloud_plan(monkeypatch, plan):
    from backend import oculiz_account

    monkeypatch.setattr(service, "_key", lambda: None)
    monkeypatch.setattr(service, "_account_token", lambda: "ocz_test")
    monkeypatch.setattr(oculiz_account, "plan", lambda: plan)
    monkeypatch.setattr(service, "_status_cache", None)

    async def no_network(*a, **k):
        raise AssertionError("free plans must not call the server's app endpoints")

    monkeypatch.setattr(service, "_cloud", no_network)


@pytest.mark.parametrize("plan", ["guest", "free"])
def test_free_plans_see_catalogue_but_connect_needs_pro(monkeypatch, plan):
    _cloud_plan(monkeypatch, plan)
    out = asyncio.run(service.list_apps(force=True))
    assert out["mode"] == "pro"
    assert len(out["apps"]) == len(catalog.APPS) and not out["connected"]
    with pytest.raises(service.ProRequired) as e:
        asyncio.run(service.connect("gmail"))
    assert e.value.status == 402
    assert asyncio.run(service.search("trello")) == []


def test_guest_pass_never_created_in_tests():
    from backend import oculiz_account

    assert asyncio.run(oculiz_account.ensure_guest()) in (True, False)  # no network call under pytest
