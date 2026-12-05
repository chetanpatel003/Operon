"""Phase 4.1, step (a), F39: the launch token never goes into a page's URL.
Frames (a saved Library page, a site preview) open with a one-time ticket;
?token= counts only on the two EventSource streams; studio/art is open but
limited. Offline; every test has its own data folder (conftest)."""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import hub, security
from conftest import TEST_TOKEN

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
PAGE = b"<!doctype html><html><body><h1>Saved page</h1><script>parent.postMessage(1,'*')</script></body></html>"


@pytest.fixture
def client():
    from backend.main import app

    security._reset_tickets_for_tests()
    hub._reset_art_for_tests()
    return TestClient(app)


@pytest.fixture
def bare(client):
    """No token header at all: what a frame or <img> would send."""
    from backend.main import app

    return TestClient(app, headers={"X-Oculiz-Token": ""})


def _saved(name="page.html", data=PAGE) -> dict:
    return hub.lib_save(name, data, source="generated", origin="website")


def _ticket(client, path) -> str:
    r = client.post("/api/tickets", json={"path": path})
    assert r.status_code == 200, r.text
    return r.json()["url"]


def test_a_saved_html_pages_url_and_frame_never_hold_the_launch_token(client, bare):
    e = _saved()
    path = f"/api/library/{e['id']}/file"
    url = _ticket(client, path)
    assert TEST_TOKEN not in url and "token=" not in url and "ticket=" in url
    r = bare.get(url)  # the frame's own request: no header
    assert r.status_code == 200 and r.content == PAGE
    assert TEST_TOKEN not in r.text and all(TEST_TOKEN not in v for v in r.headers.values())
    assert "sandbox" in r.headers["content-security-policy"]  # still sandboxed (T7)
    # The frontend asks for a ticket for every frame and never puts the token in a URL.
    hub_js = (FRONTEND / "hub.js").read_text(encoding="utf-8")
    token_js = (FRONTEND / "token.js").read_text(encoding="utf-8")
    assert "oculizUrl" not in hub_js and "oculizTicketUrl(path)" in hub_js
    assert not re.search(r"<iframe[^>]*\bsrc=", hub_js)  # frames get their src from a ticket only
    for js in FRONTEND.glob("*.js"):
        assert "oculizUrl(" not in js.read_text(encoding="utf-8"), js.name
    assert 'var STREAMS = ["/api/agents/stream", "/api/companion/wake/stream"];' in token_js


def test_a_ticket_works_once_then_fails(client, bare):
    e = _saved()
    url = _ticket(client, f"/api/library/{e['id']}/file")
    assert bare.get(url).status_code == 200
    assert bare.get(url).status_code == 401


def test_a_ticket_expires_after_60_s(client, bare, monkeypatch):
    e = _saved()
    url = _ticket(client, f"/api/library/{e['id']}/file")
    later = time.monotonic() + security.TICKET_TTL_S + 1
    monkeypatch.setattr(time, "monotonic", lambda: later)
    assert bare.get(url).status_code == 401


def test_a_ticket_for_file_a_doesnt_open_file_b(client, bare):
    a, b = _saved("a.html"), _saved("b.html", b"<p>secret B</p>")
    url = _ticket(client, f"/api/library/{a['id']}/file")
    ticket = url.split("ticket=", 1)[1]
    r = bare.get(f"/api/library/{b['id']}/file?ticket={ticket}")
    assert r.status_code == 401 and b"secret B" not in r.content
    assert bare.get(url).status_code == 401  # and it was used up by the try


def test_a_ticket_is_never_the_launch_token_and_opens_nothing_else(client, bare):
    e = _saved()
    tickets = [_ticket(client, f"/api/library/{e['id']}/file").split("ticket=", 1)[1] for _ in range(20)]
    assert TEST_TOKEN not in tickets and len(set(tickets)) == 20
    assert bare.get(f"/api/logs?ticket={tickets[0]}").status_code == 401  # not a ticket path
    assert bare.post(f"/api/library/{e['id']}/file?ticket={tickets[1]}").status_code in (401, 405)
    with pytest.raises(ValueError):
        security.issue("/api/logs")
    assert client.post("/api/tickets", json={"path": "/api/logs"}).status_code == 400
    assert client.post("/api/tickets", json={"path": "/api/library/nope/file"}).status_code == 404
    assert bare.post("/api/tickets", json={"path": f"/api/library/{e['id']}/file"}).status_code == 401


def test_a_site_preview_opens_with_a_ticket(client, bare):
    from backend import site_render

    style = next(iter(site_render.STYLES))
    url = _ticket(client, f"/api/studio/site-preview/{style}")
    r = bare.get(url)
    assert r.status_code == 200 and "sandbox" in r.headers["content-security-policy"]
    assert bare.get(f"/api/studio/site-preview/{style}").status_code == 401


@pytest.mark.parametrize("path", ["/api/logs?limit=1", "/api/library", "/api/agents/jobs", "/api/status",
                                  "/api/companion/config", "LIB"])
def test_token_in_the_query_on_a_non_stream_path_gets_401(bare, path):
    if path == "LIB":
        path = f"/api/library/{_saved()['id']}/file"
    sep = "&" if "?" in path else "?"
    assert bare.get(f"{path}{sep}token={TEST_TOKEN}").status_code == 401


def test_token_in_the_query_still_works_on_the_two_streams():
    """Only these two take ?token= (EventSource can't send a header)."""
    import asyncio

    assert security.STREAM_PATHS == {"/api/agents/stream", "/api/companion/wake/stream"}
    for path in sorted(security.STREAM_PATHS) + ["/api/logs"]:
        seen = {}

        async def app(scope, receive, send):
            seen["ok"] = True
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        sent = []

        async def send(m):
            sent.append(m)

        scope = {"type": "http", "method": "GET", "path": path, "query_string": f"token={TEST_TOKEN}".encode(),
                 "headers": [(b"host", b"127.0.0.1:7842")]}
        asyncio.run(security.ApiGuard(app)(scope, None, send))
        assert sent[0]["status"] == (401 if path == "/api/logs" else 200), path


def test_tickets_are_scrubbed_from_logs():
    assert security.scrub("GET /api/library/x/file?ticket=abc123&y=1") == "GET /api/library/x/file?ticket=<redacted>&y=1"


# -- studio/art: open, GET only, limited ----------------------------------------------------
def test_studio_art_needs_no_token_but_is_get_only(bare):
    r = bare.get("/api/studio/art?style=mesh&w=64&h=64&seed=1")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert bare.post("/api/studio/art").status_code == 405


def test_studio_art_caps_its_size(bare):
    from io import BytesIO

    from PIL import Image

    r = bare.get("/api/studio/art?w=9000&h=70&seed=3")
    assert Image.open(BytesIO(r.content)).size == (hub.ART_MAX_SIDE, 70)


def test_studio_art_makes_30_pictures_a_minute_then_429(bare, monkeypatch):
    from backend import art

    monkeypatch.setattr(art, "webp", lambda *a, **k: b"RIFF")
    codes = [bare.get(f"/api/studio/art?w=64&h=64&seed={i}").status_code for i in range(31)]
    assert codes[:30] == [200] * 30 and codes[30] == 429
    assert bare.get("/api/studio/art?w=64&h=64&seed=0").status_code == 200  # already made: not a render


def test_studio_art_renders_two_at_a_time(monkeypatch):
    import asyncio
    import threading

    from backend import art

    hub._reset_art_for_tests()
    now, peak, lock = [0], [0], threading.Lock()

    def slow(*a, **k):
        with lock:
            now[0] += 1
            peak[0] = max(peak[0], now[0])
        time.sleep(0.05)
        with lock:
            now[0] -= 1
        return b"RIFF"

    monkeypatch.setattr(art, "webp", slow)

    async def many():
        await asyncio.gather(*(hub.studio_art(w=64, h=64, seed=i) for i in range(6)))

    asyncio.run(many())
    assert peak[0] == hub.ART_AT_ONCE == 2


def test_studio_art_reads_no_user_data_or_settings():
    src = (Path(hub.__file__).parent / "art.py").read_text(encoding="utf-8")
    for word in ("settings", "data_dir", "paths", "open(", "environ", "config", "library", "lib_"):
        assert word not in src, word


# -- token.js under node: which URLs carry the token -----------------------------------------
HARNESS = r"""
const fs = require("fs");
const calls = [], es = [];
global.window = global;
global.location = { href: "http://127.0.0.1:7842/index.html", origin: "http://127.0.0.1:7842", hash: "",
                    pathname: "/index.html", search: "" };
global.sessionStorage = { getItem: () => "", setItem: () => {} };
global.history = { replaceState: () => {} };
global.document = { readyState: "complete", documentElement: {}, querySelectorAll: () => [] };
global.Headers = class { constructor(b) { this.m = Object.assign({}, b || {}); } set(k, v) { this.m[k] = v; } };
global.fetch = (input, init) => { calls.push({ url: String(input), init: init || {} });
  return Promise.resolve({ ok: true, json: () => Promise.resolve({ url: "/api/library/a/file?ticket=T" }),
                           blob: () => Promise.resolve("B") }); };
global.URL.createObjectURL = () => "blob:x";
global.EventSource = function (u) { es.push(u); };
global.__OCULIZ_TOKEN__ = "SECRET";
eval(fs.readFileSync(process.argv[2], "utf8"));
new EventSource("/api/agents/stream");
new EventSource("/api/companion/wake/stream");
new EventSource("/api/logs");
const img = {};
oculizLoad(img, "/api/library/a/file");
oculizTicketUrl("/api/library/a/file").then((u) => {
  setTimeout(() => console.log(JSON.stringify({ es, img: img.src, ticket: u,
    calls: calls.map((c) => ({ url: c.url, method: c.init.method || "GET",
                               header: !!(c.init.headers && c.init.headers.m && c.init.headers.m["X-Oculiz-Token"]) })) })), 10);
});
"""


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node isn't installed")
def test_token_js_puts_the_token_in_stream_urls_only(tmp_path):
    import json
    import subprocess

    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(h), str(FRONTEND / "token.js")], capture_output=True,
                                    text=True, check=True, timeout=20).stdout)
    assert out["es"] == ["/api/agents/stream?token=SECRET", "/api/companion/wake/stream?token=SECRET", "/api/logs"]
    assert out["img"] == "blob:x" and out["ticket"] == "/api/library/a/file?ticket=T"
    assert all("SECRET" not in c["url"] for c in out["calls"])
    assert all(c["header"] for c in out["calls"])  # every API fetch sends the header instead
    assert {"url": "/api/tickets", "method": "POST", "header": True} in out["calls"]
