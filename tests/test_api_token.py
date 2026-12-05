"""T1: the local API needs the launch token, refuses other Host headers, and
never lets the token reach a log."""

from __future__ import annotations

import asyncio
import logging
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from backend import security
from companion_replay import isolate_data_dir
from conftest import TEST_TOKEN


@pytest.fixture
def client(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)
    from backend.main import app

    return TestClient(app, headers={"X-Oculiz-Token": ""})  # no token unless a test adds one


def test_a_request_without_the_token_is_refused(client):
    r = client.get("/api/logs?limit=1")
    assert r.status_code == 401 and r.json() == {"detail": "missing or wrong token"}


def test_a_wrong_token_is_refused(client):
    assert client.get("/api/logs?limit=1", headers={"X-Oculiz-Token": "nope"}).status_code == 401
    assert client.get("/api/logs?limit=1&token=nope").status_code == 401


def test_the_right_token_is_let_through(client):
    assert client.get("/api/logs?limit=1", headers={"X-Oculiz-Token": TEST_TOKEN}).status_code == 200
    # F39: ?token= counts on the two stream paths only (tests/test_tickets.py).
    assert client.get(f"/api/logs?limit=1&token={TEST_TOKEN}").status_code == 401


def test_the_query_token_only_counts_on_get(client):
    r = client.post(f"/api/debug/log?token={TEST_TOKEN}", json={})
    assert r.status_code == 401


def test_another_host_is_refused(client):
    r = client.get("/api/logs?limit=1", headers={"X-Oculiz-Token": TEST_TOKEN, "Host": "evil.example:7842"})
    assert r.status_code == 400
    r = client.get("/", headers={"Host": "attacker.test"})
    assert r.status_code == 400  # DNS rebinding: the page itself too
    ok = client.get("/api/logs?limit=1", headers={"X-Oculiz-Token": TEST_TOKEN, "Host": "localhost:7842"})
    assert ok.status_code == 200


def test_the_page_and_the_sign_in_callbacks_need_no_token(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/pro/callback").status_code != 401
    assert client.get("/api/auth/oauth/google/callback").status_code != 401


def test_the_token_is_stripped_before_the_app_sees_it():
    seen = {}

    async def app(scope, receive, send):
        seen["qs"] = scope["query_string"]
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    guard = security.ApiGuard(app)
    scope = {"type": "http", "method": "GET", "path": "/api/agents/stream",
             "query_string": f"since=3&token={TEST_TOKEN}".encode(), "headers": [(b"host", b"127.0.0.1:7842")]}
    sent = []

    async def send(m):
        sent.append(m)

    asyncio.run(guard(scope, None, send))
    assert sent[0]["status"] == 200 and seen["qs"] == b"since=3" and scope["query_string"] == b"since=3"


def test_the_log_filter_scrubs_tokens():
    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                            ("127.0.0.1:5000", "GET", f"/api/agents/stream?token={TEST_TOKEN}&x=1", "1.1", 200), None)
    security.ScrubTokens().filter(rec)
    assert TEST_TOKEN not in rec.getMessage() and "token=<redacted>&x=1" in rec.getMessage()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_stream_request_leaves_no_token_in_any_log(monkeypatch, tmp_path, caplog):
    """A real uvicorn server (its own free port, never 7842) with access and
    error logging: an EventSource-style request with ?token= is let through,
    and the token appears in no log record and no file in the data folder."""
    import uvicorn

    data = isolate_data_dir(monkeypatch, tmp_path)
    port = _free_port()
    monkeypatch.setenv("OCULIZ_PORT", str(port))
    app = FastAPI()

    @app.get("/api/agents/stream")
    async def stream(request: Request):
        logging.getLogger("uvicorn.error").warning("stream for %s", request.url)  # an app log naming the URL

        async def gen():
            yield b"data: hello\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    records: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    grab = Grab()
    server = uvicorn.Server(uvicorn.Config(security.ApiGuard(app), host="127.0.0.1", port=port, log_level="info",
                                           access_log=True))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    for name in ("uvicorn.access", "uvicorn.error"):
        logging.getLogger(name).addHandler(grab)
    try:
        with caplog.at_level(logging.INFO):
            r = httpx.get(f"http://127.0.0.1:{port}/api/agents/stream?token={TEST_TOKEN}", timeout=5)
            assert r.status_code == 200 and "hello" in r.text
            bad = httpx.get(f"http://127.0.0.1:{port}/api/agents/stream?token=wrong-{TEST_TOKEN}", timeout=5)
            assert bad.status_code == 401
            time.sleep(0.2)
    finally:
        server.should_exit = True
        t.join(5)
        for name in ("uvicorn.access", "uvicorn.error"):
            logging.getLogger(name).removeHandler(grab)
    every = "\n".join(records + [r.getMessage() for r in caplog.records])
    assert "/api/agents/stream" in every  # the requests were logged
    assert TEST_TOKEN not in every
    for f in Path(data).rglob("*"):
        if f.is_file():
            assert TEST_TOKEN not in f.read_text(encoding="utf-8", errors="ignore"), f


def test_the_token_file_is_written_only_in_source_mode(monkeypatch, tmp_path):
    f = tmp_path / "api-token"
    monkeypatch.setenv("OCULIZ_TOKEN_FILE", str(f))
    monkeypatch.delenv("OCULIZ_EXTERNAL_BACKEND", raising=False)
    assert security.write_token_file() is None and not f.exists()  # a normal launch
    monkeypatch.setenv("OCULIZ_EXTERNAL_BACKEND", "1")
    assert security.write_token_file() == f and f.read_text() == TEST_TOKEN
    if hasattr(__import__("os"), "getuid"):
        assert (f.stat().st_mode & 0o777) == 0o600  # user-only
