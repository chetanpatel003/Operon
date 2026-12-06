"""Ollama answers Query turns only, with num_ctx 8192; Look and Guide never
go to it. Offline: no Ollama server, no API key. The data dir is isolated
(Replay, or isolate_data_dir) before anything runs."""

from __future__ import annotations

import asyncio

import pytest

from backend import ai_models
from backend import capability_registry as registry
from backend.companion import brain, context_windows
from companion_replay import Replay, isolate_data_dir


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def _connected(monkeypatch, tools):
    async def connected():
        return list(tools)

    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    monkeypatch.setattr(registry, "connected_tools", connected)
    monkeypatch.setattr(ai_models, "refresh_status", lambda force=False: ai_models._status)

    async def model_for(tool):
        return {"ollama": "qwen2.5:1.5b", "oculiz_ai": "oculiz-ai", "claude": "claude-opus-5"}.get(tool)

    monkeypatch.setattr(brain, "_model_for", model_for)


def test_screen_requests_never_go_to_ollama(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)
    _connected(monkeypatch, ["ollama", "oculiz_ai"])
    for choice in ("auto", "best", "ollama"):
        tool, _ = asyncio.run(brain.resolve_screen(choice))
        assert tool == "oculiz_ai", choice
    _connected(monkeypatch, ["ollama", "claude"])
    assert asyncio.run(brain.resolve_screen("ollama"))[0] == "claude"


def test_ollama_alone_cannot_take_a_screen_request(monkeypatch, tmp_path):
    isolate_data_dir(monkeypatch, tmp_path)
    _connected(monkeypatch, ["ollama"])
    with pytest.raises(brain.NoScreenModel) as e:
        asyncio.run(brain.resolve_screen("auto"))
    assert "Oculiz AI or your own AI key" in str(e.value)
    assert asyncio.run(brain.resolve("auto"))[0] == "ollama"  # a Query may still use it


def test_query_asks_ollama_for_num_ctx_8192_and_nobody_else(monkeypatch):
    sent = []

    class FakeClient:
        async def complete(self, **kw):
            sent.append(kw)
            yield 'say("hi")\n'

    monkeypatch.setattr(brain, "get_client", lambda tool: FakeClient())

    async def go(tool):
        return [c async for c in brain.stream(tool, "m", "sys", [{"role": "user", "content": "q"}], None)]

    asyncio.run(go("ollama"))
    asyncio.run(go("claude"))
    assert sent[0]["options"] == {"num_ctx": brain.OLLAMA_QUERY_NUM_CTX} == {"num_ctx": 8192}
    assert "options" not in sent[1]


def test_ollama_sets_the_query_ceiling_only():
    assert "ollama:*" in context_windows.REACHABLE["query"]
    assert not any(k.startswith("ollama:") for k in context_windows.REACHABLE["look"] + context_windows.REACHABLE["guide"])
    assert context_windows.ceiling("query") == 4096


def test_ollama_only_screen_question_says_so_and_never_captures(replay, monkeypatch):
    """Only Ollama is connected and the question needs the screen: a plain
    message, no screenshot, no model call."""
    from backend.companion import session, trace

    snap = replay.fixture("dialog")
    replay._install(snap)  # the snapshot's windows and capture stand-ins (capture is counted)
    streamed = []

    async def only_ollama(choice="auto"):
        return "ollama", "qwen2.5:1.5b"

    async def screen_refused(choice="auto"):
        raise brain.NoScreenModel(brain.SCREEN_NEEDS_A_REAL_AI)

    async def stream(*a, **k):
        streamed.append(a)
        yield 'say("never said")\n'

    monkeypatch.setattr(brain, "resolve", only_ollama)
    monkeypatch.setattr(brain, "resolve_screen", screen_refused)
    monkeypatch.setattr(brain, "stream", stream)

    async def go():
        return [ev async for ev in session.run_turn(text="what does this button do", voice=False, monitor=None,
                                                    cursor=None)]

    events = asyncio.run(go())
    assert trace.flush()
    assert replay.captures == 0 and streamed == []
    err = [e for e in events if e["type"] == "error"]
    assert err and "Oculiz AI or your own AI key" in err[0]["message"]
    assert not [e for e in events if e["type"] == "line"]


def test_ollama_answers_a_query_turn(replay, monkeypatch):
    """A question that doesn't need the screen may go to Ollama."""
    from backend.companion import session, trace

    replay._install_blind()
    seen = []

    async def only_ollama(choice="auto"):
        return "ollama", "qwen2.5:1.5b"

    async def stream(tool, model, system, messages, image_b64, meter=None, kind=""):
        seen.append((tool, image_b64))
        yield 'say("Shakespeare.")\n'

    monkeypatch.setattr(brain, "resolve", only_ollama)
    monkeypatch.setattr(brain, "stream", stream)

    async def go():
        return [ev async for ev in session.run_turn(text="who wrote Hamlet?", voice=False, monitor=None, cursor=None)]

    events = asyncio.run(go())
    assert trace.flush()
    assert seen == [("ollama", None)] and replay.captures == 0
    assert [e["text"] for e in events if e["type"] == "line"] == ["Shakespeare."]
