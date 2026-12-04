"""openai_client and openrouter_client ask for stream_options.include_usage,
so their streams end with a usage-only chunk whose `choices` is empty. The
main chat path (/api/query → main._stream_answer) must stream the text and
finish normally, and the client must keep the reported usage.

The real OpenAI SDK parses a real SSE body here (an httpx mock transport
stands in for the network), so this is the same chunk shape production sees.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import openai
import pytest

from backend import config, main
from companion_replay import isolate_data_dir
from backend.models import QueryRequest, RouteDecision

SSE_CHUNKS = [
    {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": "m",
     "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Paris is "}, "finish_reason": None}]},
    {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": "m",
     "choices": [{"index": 0, "delta": {"content": "the capital."}, "finish_reason": "stop"}]},
    # The usage-only chunk include_usage adds at the end: no choices at all.
    {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": "m", "choices": [],
     "usage": {"prompt_tokens": 21, "completion_tokens": 5, "total_tokens": 26}},
]


@pytest.fixture
def fake_openai(monkeypatch, tmp_path):
    """Every AsyncOpenAI the clients build talks to a mock transport that
    answers any chat completion with SSE_CHUNKS; records the request bodies."""
    isolate_data_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(config, "get_key", lambda provider: "test-key")
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in SSE_CHUNKS) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())

    real = openai.AsyncOpenAI

    class MockedAsyncOpenAI(real):
        def __init__(self, **kw):
            kw["http_client"] = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            super().__init__(**kw)

    monkeypatch.setattr(openai, "AsyncOpenAI", MockedAsyncOpenAI)
    created = []
    real_get_client = main.get_client

    def tracking_get_client(tool):
        c = real_get_client(tool)
        created.append(c)
        return c

    monkeypatch.setattr(main, "get_client", tracking_get_client)
    return {"sent": sent, "clients": created}


def _events(raw: list[str]) -> list[tuple[str, dict]]:
    out = []
    for block in raw:
        ev = next((ln[7:] for ln in block.splitlines() if ln.startswith("event: ")), "")
        data = next((ln[6:] for ln in block.splitlines() if ln.startswith("data: ")), "{}")
        out.append((ev, json.loads(data)))
    return out


@pytest.mark.parametrize("tool,model", [("openrouter", "openai/gpt-6-luna"), ("gpt4o", "gpt-4o")])
def test_main_chat_streams_through_a_usage_only_last_chunk(fake_openai, tool, model):
    request = QueryRequest(transcript="what is the capital of France?")
    decision = RouteDecision(tool=tool, model=model, reason="test", source="manual_override",
                             connected_tools=[tool])

    async def go():
        return [chunk async for chunk in main._stream_answer(request, decision, "log-1")]

    evs = _events(asyncio.run(go()))
    kinds = [k for k, _ in evs]
    assert "error" not in kinds, evs
    assert "".join(d["text"] for k, d in evs if k == "token") == "Paris is the capital."
    assert kinds[-1] == "done" and evs[-1][1]["full_text"] == "Paris is the capital."
    assert fake_openai["sent"][0]["stream_options"] == {"include_usage": True}
    assert fake_openai["clients"][-1].usage == {"input": 21, "output": 5}
