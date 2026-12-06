"""F59: Oculiz AI calls share one kept-alive connection across turns, and the
companion opens it when the talk key goes down (or the type box opens).
A local server counts TCP connections; nothing reaches Oculiz's server."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from backend import oculiz_account
from backend.clients import oculiz_conn
from backend.clients.oculiz_ai_client import OculizAIClient

REAL_WARM = oculiz_conn.warm  # conftest turns warming off for every other test


class Server:
    """HTTP/1.1 with keep-alive: answers /healthz and a one-chunk chat stream."""

    def __init__(self):
        self.connections = 0
        self.requests: list[str] = []

    async def handle(self, reader, writer):
        self.connections += 1
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                line = head.split(b"\r\n", 1)[0].decode()
                self.requests.append(line)
                length = 0
                for h in head.split(b"\r\n")[1:]:
                    if h.lower().startswith(b"content-length:"):
                        length = int(h.split(b":")[1])
                if length:
                    await reader.readexactly(length)
                if "/healthz" in line:
                    body, ctype = b'{"ok":true}', b"application/json"
                else:
                    body = (b'data: {"id":"x","object":"chat.completion.chunk","created":0,"model":"m",'
                            b'"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":null}]}\n\ndata: [DONE]\n\n')
                    ctype = b"text/event-stream"
                writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: " + ctype + b"\r\ncontent-length: "
                             + str(len(body)).encode() + b"\r\nconnection: keep-alive\r\n\r\n" + body)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionResetError):
            pass
        finally:
            writer.close()


@pytest.fixture
def signed_in(monkeypatch):
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "session-token")
    monkeypatch.setattr(oculiz_account, "signed_in", lambda: True)
    monkeypatch.setattr(oculiz_account, "has_token", lambda: True)
    monkeypatch.setattr(oculiz_conn, "warm", REAL_WARM)


async def _turns(monkeypatch, srv: Server, warm_first: bool) -> list[str]:
    server = await asyncio.start_server(srv.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setenv("OCULIZ_SERVER_URL", f"http://127.0.0.1:{port}")
    out = []
    try:
        if warm_first:
            await oculiz_conn.warm()  # the talk key went down
        for _ in range(2):  # two turns
            c = OculizAIClient()
            c.kind = "guide"
            out.append("".join([x async for x in c.complete("oculiz-ai", [{"role": "user", "content": "hi"}])]))
    finally:
        await oculiz_conn.http_client().aclose()  # the kept-alive connection, else the server waits on it
        server.close()
        await asyncio.wait_for(server.wait_closed(), 5)
    return out


def test_two_turns_and_the_warm_up_share_one_connection(monkeypatch, signed_in):
    srv = Server()
    out = asyncio.run(_turns(monkeypatch, srv, warm_first=True))
    assert out == ["ok", "ok"]
    assert srv.requests[0].startswith("GET /healthz") and len(srv.requests) == 3
    assert srv.connections == 1  # was one per call


def test_the_connection_is_kept_long_enough_between_turns():
    assert oculiz_conn.KEEPALIVE_S >= 60


def test_warm_does_nothing_when_signed_out(monkeypatch):
    monkeypatch.setattr(oculiz_conn, "warm", REAL_WARM)
    monkeypatch.setattr(oculiz_account, "has_token", lambda: False)

    async def go():
        return oculiz_conn.warm()

    assert asyncio.run(go()) is None


def test_the_talk_key_and_the_type_box_open_the_connection(monkeypatch):
    from backend.companion import routes, session
    from backend.main import app

    calls = []
    monkeypatch.setattr(oculiz_conn, "warm", lambda: calls.append("warm"))
    monkeypatch.setattr(session, "prepare", lambda *a, **k: type("P", (), {"window": {}})())

    class Rec:
        error = ""

        def start(self):
            return True

    monkeypatch.setattr(routes, "shared_recorder", lambda: Rec())
    from conftest import TEST_TOKEN

    c = TestClient(app, headers={"X-Oculiz-Token": TEST_TOKEN})
    assert c.post("/api/companion/listen/start", json={}).status_code == 200
    assert c.post("/api/companion/prepare", json={}).status_code == 200
    assert calls == ["warm", "warm"]
