"""Phase 4.1, step (a), F39: no GET route changes state (writes, deletes,
sends, starts a job or a turn, changes a setting, consumes a one-shot
value, opens the browser). An empty folder made on first use stores
nothing, so the check compares files (names and contents).

Every GET route the app has is listed here: in READS, with a sample URL,
called and checked to change nothing; or in EXEMPT, with the reason it
must stay a GET. A new GET route that is in neither fails the test."""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import webbrowser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

READS: dict[str, str] = {
    "/openapi.json": "/openapi.json",
    "/docs": "/docs",
    "/docs/oauth2-redirect": "/docs/oauth2-redirect",
    "/redoc": "/redoc",
    "/api/voice/status": "/api/voice/status",
    "/api/voice/voices": "/api/voice/voices",
    "/api/status": "/api/status",
    "/api/capabilities": "/api/capabilities",
    "/api/edition": "/api/edition",
    "/api/companion/profiles": "/api/companion/profiles",
    "/api/ai/catalog": "/api/ai/catalog",
    "/api/ai/models/{provider_id}": "/api/ai/models/openai",
    "/api/keys": "/api/keys",
    "/api/auth/me": "/api/auth/me",
    "/api/auth/providers": "/api/auth/providers",
    "/api/pro/status": "/api/pro/status",
    "/api/apps": "/api/apps",
    "/api/apps/search": "/api/apps/search?q=mail",
    "/api/oculiz/account": "/api/oculiz/account",
    "/api/oculiz/profile": "/api/oculiz/profile",
    "/apps/connected": "/apps/connected?app=gmail&status=success",
    "/api/conversations": "/api/conversations",
    "/api/conversations/search": "/api/conversations/search?q=x",
    "/api/conversations/{conversation_id}": "/api/conversations/nope",
    "/api/logs": "/api/logs?limit=5",
    "/api/library": "/api/library",
    "/api/library/{item_id}/file": "/api/library/nope/file",
    "/api/library/{item_id}/text": "/api/library/nope/text",
    "/api/activity": "/api/activity",
    "/api/projects": "/api/projects",
    "/api/projects/{pid}": "/api/projects/nope",
    "/api/experts": "/api/experts",
    "/api/skills": "/api/skills",
    "/api/skills/insights": "/api/skills/insights",
    "/api/skills/record": "/api/skills/record",
    "/api/automations": "/api/automations",
    "/api/memory": "/api/memory",
    "/api/time-saved": "/api/time-saved",
    "/api/skills/{sid}": "/api/skills/nope",
    "/api/home": "/api/home",
    "/api/studio/art": "/api/studio/art?w=64&h=64",
    "/api/studio/site-preview/{style_id}": "/api/studio/site-preview/nope",
    "/api/usage": "/api/usage",
    "/api/models/catalog": "/api/models/catalog",
    "/api/agents/jobs": "/api/agents/jobs",
    "/api/agents/jobs/{job_id}": "/api/agents/jobs/nope",
    "/api/companion/level": "/api/companion/level",
    "/api/companion/permissions": "/api/companion/permissions",
    "/api/companion/cursor-monitor": "/api/companion/cursor-monitor",
    "/api/companion/models": "/api/companion/models",
    "/api/companion/focus": "/api/companion/focus",
    "/api/companion/mics": "/api/companion/mics",
    "/api/companion/languages": "/api/companion/languages",
    "/api/companion/config": "/api/companion/config",
    "/api/companion/grants": "/api/companion/grants",
    "/api/companion/files/trash": "/api/companion/files/trash",
    "/api/companion/files/packs": "/api/companion/files/packs",
    "/api/companion/files/did": "/api/companion/files/did",
    "/api/companion/autopilot/settings": "/api/companion/autopilot/settings",  # UIX-A: read only, Settings window only
    "/api/companion/debug-trace/settings": "/api/companion/debug-trace/settings",  # PR I: read only, Settings only
    "/api/companion/engine/settings": "/api/companion/engine/settings",  # the engine: read only, Settings only
    "/api/companion/engine/apps": "/api/companion/engine/apps",  # Private mode's picker: open apps, read only
    "/api/companion/engine/doctor": "/api/companion/engine/doctor",  # the engine's doctor: read only, no model call
}

EXEMPT: dict[str, str] = {
    "/api/auth/oauth/{provider_id}/callback":
        "The system browser is redirected here by the identity provider: it must be a GET. "
        "It signs in only with a valid OAuth state and code.",
    "/api/pro/callback":
        "Stripe's checkout redirects the system browser here: it must be a GET. It only re-reads the plan.",
    "/auth/oculiz/callback":
        "The Oculiz sign-in page redirects the system browser here: it must be a GET. It signs in only "
        "with the one-time ref the sign-in issued.",
    "/api/agents/stream":
        "EventSource (a GET only): holds a subscription while the page listens; stores nothing.",
    "/api/companion/wake/stream":
        "EventSource (a GET only): holds a subscription while the page listens; stores nothing.",
}

# The one program a GET may run: macOS's list of installed voices (/api/voice/voices).
READ_ONLY_PROGRAM = ("say", "-v", "?")

MOVED_TO_POST = ("/api/float-mode/stop/take", "/api/auth/pending",
                 "/api/auth/oauth/google/start", "/api/pro/checkout/start")


def _get_routes() -> set[str]:
    from backend import hub, main
    from backend.agents.routes import router as agents
    from backend.companion.routes import dictation, router as companion

    out = set()
    for rs in (main.app.router.routes, hub.router.routes, agents.routes, companion.routes, dictation.routes):
        for r in rs:
            if "GET" in (getattr(r, "methods", None) or ()):
                out.add(r.path)
    return out


def _snapshot(root: Path) -> dict[str, str]:
    if not root.is_dir():
        return {}
    out = {}
    for f in sorted(root.rglob("*")):
        rel = str(f.relative_to(root))
        if f.is_file():
            out[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def test_every_get_route_is_listed_as_a_read_or_exempt():
    routes = _get_routes()
    unlisted = sorted(routes - set(READS) - set(EXEMPT))
    assert not unlisted, f"New GET routes: add each to READS (it changes nothing) or EXEMPT (with a reason): {unlisted}"
    assert not (set(READS) & set(EXEMPT))
    assert all(len(why) > 40 for why in EXEMPT.values())
    assert not sorted((set(READS) | set(EXEMPT)) - routes), "listed routes that no longer exist"


@pytest.fixture
def quiet(monkeypatch):
    """No browser, no programs, no network, no screen: each is recorded if tried."""
    from backend.companion import platform
    from backend.companion.platform.base import NoPlatform

    tried: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: tried.append("browser") or True)
    for name in ("Popen", "run", "call", "check_call", "check_output"):
        real = getattr(subprocess, name)

        def fake(*a, _n=name, _real=real, **k):
            cmd = a[0] if a else k.get("args")
            if list(cmd or []) == list(READ_ONLY_PROGRAM):  # lists the installed voices
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            tried.append(f"subprocess.{_n}: {cmd}")
            raise OSError("no programs in this test")
        monkeypatch.setattr(subprocess, name, fake)

    # No stored credentials either: on a PC that is signed in to Oculiz the keyring holds a real token, and
    # a GET route would then reach the real server with it (Windows' event loop connects without
    # socket.socket.connect, so the guard below alone does not stop that).
    from backend import oculiz_account
    monkeypatch.setattr(oculiz_account.keyring, "get_password", lambda *a, **k: None)

    real_connect = socket.socket.connect

    def no_net(self, address, *a, **k):
        # Windows' asyncio builds its own self-pipe with a loopback socketpair (a connect to 127.0.0.1):
        # that is the event loop, not the network, so only loopback is let through.
        if isinstance(address, tuple) and address and address[0] in ("127.0.0.1", "::1"):
            return real_connect(self, address, *a, **k)
        raise OSError("no network in this test")
    monkeypatch.setattr(socket.socket, "connect", no_net)
    import asyncio
    import sys
    if sys.platform == "win32":  # the Proactor loop connects through its own sock_connect
        real_sock_connect = asyncio.ProactorEventLoop.sock_connect

        async def no_net_async(self, sock, address):
            if isinstance(address, tuple) and address and address[0] in ("127.0.0.1", "::1"):
                return await real_sock_connect(self, sock, address)
            raise OSError("no network in this test")
        monkeypatch.setattr(asyncio.ProactorEventLoop, "sock_connect", no_net_async)
    prev = platform.install(NoPlatform())
    yield tried
    platform.install(prev)


@pytest.mark.parametrize("route", sorted(READS))
def test_every_get_route_changes_nothing(route, quiet):
    from backend import auth_flow, main

    data = Path(os.environ["OCULIZ_DATA_DIR"])
    data.mkdir(parents=True, exist_ok=True)
    # One-shot values a GET must not consume.
    main._float_stop_pending = True
    auth_flow._pending_result, auth_flow._pending_error = {"marker": 1}, "marker"
    TestClient(main.app).get("/api/status")  # startup writes, if any, happen before the snapshot
    before = _snapshot(data)
    try:
        r = TestClient(main.app).get(READS[route])
        assert r.status_code < 500 or r.status_code == 503, (route, r.status_code, r.text[:200])
        assert _snapshot(data) == before, f"{route} changed the data folder"
        assert main._float_stop_pending is True, f"{route} consumed the float-stop flag"
        assert (auth_flow._pending_result, auth_flow._pending_error) == ({"marker": 1}, "marker")
        assert not [t for t in quiet if t == "browser"], f"{route} opened the browser"
        assert not [t for t in quiet if t.startswith("subprocess")], f"{route} ran a program: {quiet}"
    finally:
        main._float_stop_pending = False
        auth_flow._pending_result = auth_flow._pending_error = None


@pytest.mark.parametrize("path", MOVED_TO_POST)
def test_the_four_moved_routes_are_post_only(path, quiet):
    from backend.main import app

    assert TestClient(app).get(path).status_code in (404, 405)  # the static mount answers a GET it has no file for
    assert path.split("?")[0] not in _get_routes()


def test_float_stop_take_is_a_post_that_consumes_once(quiet):
    from backend import main

    c = TestClient(main.app)
    assert c.post("/api/float-mode/stop").status_code == 200
    assert c.post("/api/float-mode/stop/take").json() == {"stop_requested": True}
    assert c.post("/api/float-mode/stop/take").json() == {"stop_requested": False}
    js = (Path(main.__file__).resolve().parent.parent / "frontend" / "app.js").read_text(encoding="utf-8")
    for p in ("/api/float-mode/stop/take", "/api/auth/pending", "/api/auth/oauth/google/start",
              "/api/auth/oauth/apple/start", "/api/pro/checkout/start"):
        assert f'fetch("{p}", {{ method: "POST" }})' in js, p
