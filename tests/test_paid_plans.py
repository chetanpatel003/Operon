"""Bug 184: Connect Apps refused a paid plan. The app has one check of a paid plan, the server's rule (requirePro)."""
import re
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from backend import oculiz_account
from backend.companion import connected
from backend.connected_apps import service

ROOT = Path(__file__).resolve().parents[1]
PLANS = [("free", False), ("guest", False), ("", False), ("pro", True), ("max", True)]


@pytest.fixture
def account(monkeypatch):
    """An account on `plan`, and a server that records what reaches it."""
    sent, me = [], {"plan": "free", "refuse": None}

    async def cloud(method, path, **kw):
        sent.append(path)
        if me["refuse"]:
            raise me["refuse"]
        if path == "/connect":
            return {"redirect_url": "https://sign-in.example/x"}
        return {"apps": [{"slug": "gmail", "name": "Gmail", "connected": True}, {"slug": "quarkle", "name": "Quarkle"}]}

    monkeypatch.setattr(service, "_key", lambda: None)
    monkeypatch.setattr(service, "_account_token", lambda: "t")
    monkeypatch.setattr(service, "_cloud", cloud)
    monkeypatch.setattr(service, "_status_cache", None)
    monkeypatch.setattr(service, "_connected_names", [])
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "t")
    monkeypatch.setattr(oculiz_account, "_profile", lambda: {"plan": me["plan"]})
    return NS(sent=sent, me=me)


@pytest.mark.parametrize("plan,paid", PLANS)
async def test_connect_list_and_search(account, plan, paid):
    account.me["plan"] = plan
    if paid:
        assert (await service.connect("gmail")).startswith("https://")
    else:
        with pytest.raises(service.ProRequired):
            await service.connect("gmail")
    got = await service.list_apps(force=True)
    assert got["mode"] == ("cloud" if paid else "pro") and got["connected"] == (["gmail"] if paid else [])
    assert [r["slug"] for r in await service.search("quarkle")] == (["quarkle"] if paid else [])
    assert bool(account.sent) is paid  # a plan that isn't paid never reaches the server


@pytest.mark.parametrize("plan,paid", PLANS)
async def test_the_companions_reads(account, plan, paid):
    account.me["plan"] = plan
    assert await connected.ready("gmail") is paid
    assert connected.ready_cached("gmail") is paid


async def test_the_servers_own_refusal_is_shown(account):
    account.me.update(plan="max", refuse=service.ProRequired("Your plan ended on Monday."))
    with pytest.raises(service.ProRequired, match="Your plan ended on Monday"):
        await service.connect("gmail")


@pytest.mark.parametrize("plan,paid", PLANS)
async def test_the_account_page_agrees(account, monkeypatch, plan, paid):
    account.me["plan"] = plan

    class Client:
        def __init__(self, **kw): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, *a, **kw):
            return NS(status_code=200, json=lambda: {"plan": plan or "free"})

    monkeypatch.setattr(oculiz_account.httpx, "AsyncClient", Client)
    monkeypatch.setattr(oculiz_account, "_status_cache", None)
    monkeypatch.setattr(oculiz_account.app_settings, "save_raw", lambda d: None)
    out = await oculiz_account.status()
    assert bool(out.get("pro")) is paid


def test_the_rule_is_the_servers():
    js = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    body = js.split("function requirePro(", 1)[1].split("throw", 1)[0]
    assert set(re.findall(r'"(\w+)"', body)) == oculiz_account.PAID_PLANS


def test_nothing_else_compares_the_plan_by_hand():
    by_hand = re.compile(r"""plan\w*(?:\(\)|["']\]|["']\))?\s*(?:==|!=|===|!==)\s*["'](?:pro|max)["']""")
    files = [*(ROOT / "backend").rglob("*.py"), *(ROOT / "frontend").glob("*.js")]
    found = [f"{p.name}: {m.group(0)}" for p in files for m in by_hand.finditer(p.read_text(encoding="utf-8"))]
    assert [f for f in found if not f.startswith("hub.js")] == [] and len(found) == 2, found  # hub.js paidPlan()
