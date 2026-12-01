"""cloud/ai.py — Oculiz AI's free tier: one allowance per Google account,
weighted asks, the owner's global spending cap, and the OpenAI-compatible
relay (streamed through a mocked upstream; no real network)."""

import json

import httpx
import pytest

from cloud import ai, config, db, proxy

MODELS = [
    {"id": "anthropic/claude-haiku-5.5", "name": "Haiku", "free": False, "vision": True, "context": 200000,
     "pricing": {"prompt": "0.0000001", "completion": "0.0000005"}},
]


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "ai.db")
    monkeypatch.setattr(config, "OCULIZ_MASTER_OPENROUTER_KEY", "or-master-fake")

    async def fake_models():
        return MODELS

    monkeypatch.setattr(proxy, "_priced_models", fake_models)
    monkeypatch.setattr(ai, "FREE_DAILY_ASKS", 3.0)
    ai.init()
    yield
    ai.upstream_transport = None


def _sse_upstream(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        chunks = [
            {"choices": [{"delta": {"content": "Hello"}}]},
            {"choices": [{"delta": {"content": " there"}}]},
            {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}},
        ]
        text = "".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})

    return httpx.MockTransport(handler)


def test_one_account_per_email_and_tokens_per_device():
    a = ai.sign_in("Person@Example.com")
    b = ai.sign_in("person@example.com")
    assert a["token"] != b["token"]
    ia, ib = ai.identify("Bearer " + a["token"]), ai.identify("Bearer " + b["token"])
    assert ia.account_id == ib.account_id and ia.email == "person@example.com"
    with pytest.raises(ai.AIError) as e:
        ai.identify("Bearer ocai_nope")
    assert e.value.status_code == 401


async def _drain(stream):
    return b"".join([chunk async for chunk in stream]).decode()


async def test_streams_through_and_meters_usage():
    seen = []
    ai.upstream_transport = _sse_upstream(seen)
    ident = ai.identify("Bearer " + ai.sign_in("u@example.com")["token"])
    mode, stream = await ai.chat_completions(ident, {"model": "whatever", "stream": True, "messages": [{"role": "user", "content": "hi"}]}, "ask")
    assert mode == "stream"
    text = await _drain(stream)
    assert "Hello" in text and "oculiz-ai" in text and "[DONE]" in text
    # The free tier picks the model and caps the output, whatever was asked for.
    assert seen[0]["model"] == "anthropic/claude-haiku-5.5"
    assert seen[0]["max_tokens"] == ai.FREE_MAX_TOKENS
    assert seen[0]["stream_options"] == {"include_usage": True}
    st = ai.status(ident)
    assert st["used_today"] == 1 and st["remaining"] == 2
    assert ai.usage_today(ident.account_id)["cost_usd"] == pytest.approx(1000 * 1e-7 + 100 * 5e-7)


async def test_daily_allowance_with_weights():
    ai.upstream_transport = _sse_upstream([])
    ident = ai.identify("Bearer " + ai.sign_in("w@example.com")["token"])
    for _ in range(3):
        _, s = await ai.chat_completions(ident, {"stream": True, "messages": []}, "ask")
        await _drain(s)
    with pytest.raises(ai.AIError) as e:
        await ai.chat_completions(ident, {"stream": True, "messages": []}, "ask")
    assert e.value.status_code == 429 and "free Oculiz AI asks" in e.value.message
    # Another account still has its own allowance.
    other = ai.identify("Bearer " + ai.sign_in("x@example.com")["token"])
    for _ in range(4):  # 4 dictation clean-ups = 1 ask
        _, s = await ai.chat_completions(other, {"stream": True, "messages": []}, "dictation")
        await _drain(s)
    assert ai.status(other)["used_today"] == 1


async def test_global_free_budget_pauses_the_free_tier(monkeypatch):
    ai.upstream_transport = _sse_upstream([])
    ident = ai.identify("Bearer " + ai.sign_in("g@example.com")["token"])
    monkeypatch.setattr(ai, "FREE_GLOBAL_DAILY_USD", 0.0)
    with pytest.raises(ai.AIError) as e:
        await ai.chat_completions(ident, {"stream": True, "messages": []}, "ask")
    assert e.value.status_code == 503 and e.value.code == "free_tier_paused"


async def test_not_configured_is_clear(monkeypatch):
    monkeypatch.setattr(config, "OCULIZ_MASTER_OPENROUTER_KEY", None)
    ident = ai.identify("Bearer " + ai.sign_in("n@example.com")["token"])
    with pytest.raises(ai.AIError) as e:
        await ai.chat_completions(ident, {"messages": []}, "ask")
    assert e.value.code == "not_configured"


def test_http_endpoints_return_openai_style_errors():
    from fastapi.testclient import TestClient

    from cloud.main import app

    with TestClient(app) as c:
        r = c.post("/ai/v1/chat/completions", json={"messages": []})
        assert r.status_code == 401 and r.json()["error"]["code"] == "signed_out"
        tok = ai.sign_in("h@example.com")["token"]
        st = c.get("/ai/status", headers={"Authorization": f"Bearer {tok}"}).json()
        assert st["plan"] == "free" and st["daily_limit"] == 3
    _ = db  # db module initialised via the fixture
