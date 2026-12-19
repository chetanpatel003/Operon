"""Web search works on whatever key the user has, and on Oculiz AI when they have none.

The user's direction (18 Dec): "a user will use their own key, so if that's setup... oculiz should run completely
with the web search. Till the time user doesn't add their own AI API, it works via oculiz AI." Every provider here is
stubbed: no call leaves the machine.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace as NS

import httpx
import pytest

from backend import config, edition
from backend.agents import claude_search, jobs


@pytest.fixture
def keys(monkeypatch):
    """keys(own=True, anthropic="k", ...) sets which keys the user has."""
    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)

    def set_keys(own=True, **have):
        monkeypatch.setattr(edition, "own_keys", lambda: own)
        monkeypatch.setattr(config, "get_key", lambda p: (have.get(p) if own else None))
    return set_keys


@pytest.mark.parametrize("own,have,want", [
    (False, {"anthropic": "k"}, "oculiz_ai"),          # the free edition never reads a key
    (True, {}, "oculiz_ai"),                            # no key yet: Oculiz AI
    (True, {"anthropic": "k"}, "anthropic"),
    (True, {"google": "k"}, "google"),
    (True, {"openai": "k", "anthropic": "k"}, "openai"),
    (True, {"perplexity": "k", "openrouter": "k"}, "perplexity"),
    (True, {"mistral": "k"}, "oculiz_ai"),              # a key that can't search: Oculiz AI
])
def test_the_search_runs_on_the_users_own_key_else_oculiz_ai(keys, own, have, want):
    keys(own, **have)
    assert jobs.search_provider() == want


def test_a_failed_own_key_search_falls_back_to_oculiz_ai(keys, monkeypatch):
    keys(True, anthropic="k")
    calls = []

    async def web(provider, q):
        calls.append(provider)
        return "search failed: the Anthropic key was refused"

    async def oculiz(q, card=False):
        calls.append("oculiz_ai")
        return "Answer.\n\nSources:\nhttps://ex.test"

    monkeypatch.setattr(jobs, "_web_search", web)
    monkeypatch.setattr(jobs, "_oculiz_search", oculiz)
    assert asyncio.run(jobs.search("q")) == "Answer.\n\nSources:\nhttps://ex.test"
    assert calls == ["anthropic", "oculiz_ai"]


def test_the_engine_and_jobs_share_one_search(keys, monkeypatch):
    from backend.companion.engine import loop

    keys(True, google="k")
    seen = []

    async def web(provider, q):
        seen.append(provider)
        return "ok"

    monkeypatch.setattr(jobs, "_web_search", web)
    assert asyncio.run(loop._web_search("weather in pune")) == "ok"
    assert seen == ["google"]


# ------------------------------------------------------------------- Claude (server-side web search tool)

def _msg(stop, content, container=None):
    return NS(stop_reason=stop, content=content, container=container)


def test_claude_search_resumes_a_paused_turn_and_lists_its_sources(monkeypatch):
    import anthropic

    sent = []
    replies = [
        _msg("pause_turn", [NS(type="server_tool_use")], NS(id="c1")),
        _msg("end_turn", [
            NS(type="web_search_tool_result", content=[NS(url="https://a.test"), NS(url="https://b.test")]),
            NS(type="text", text="Sensex closed at 85,000.", citations=[NS(url="https://a.test")]),
        ]),
    ]

    class Messages:
        async def create(self, **kw):
            sent.append(kw)
            return replies.pop(0)

    class Client:
        def __init__(self, **kw):
            assert kw["api_key"] == "user-key"
            self.beta = NS(messages=Messages())

    monkeypatch.setattr(anthropic, "AsyncAnthropic", Client)
    out = asyncio.run(claude_search.search("user-key", "sensex today"))
    assert out.startswith("Sensex closed at 85,000.") and "https://a.test" in out and "https://b.test" in out
    assert sent[0]["tools"][0]["type"] == "web_search_20260318" and "container" not in sent[0]
    assert sent[1]["container"] == "c1" and sent[1]["messages"][-1]["role"] == "assistant"  # resumed, not restarted


def test_claude_search_reports_a_refusal_and_an_error_result_plainly(monkeypatch):
    import anthropic

    class Client:
        def __init__(self, **kw):
            self.beta = NS(messages=NS(create=self.create))

        async def create(self, **kw):
            return _msg("refusal", [])

    monkeypatch.setattr(anthropic, "AsyncAnthropic", Client)
    assert asyncio.run(claude_search.search("k", "q")).startswith("search failed")
    # a search error comes back as an object, not a list: no URLs, and no crash
    out = claude_search.answer_of([NS(type="web_search_tool_result", content=NS(error_code="max_uses_exceeded")),
                                   NS(type="text", text="Partial answer.", citations=None)])
    assert out == "Partial answer."


# ------------------------------------------------------------------- Gemini, OpenAI, Perplexity

def test_gemini_search_sends_the_key_in_a_header_and_lists_grounding_sources(keys, monkeypatch):
    keys(True, google="g-key")
    seen = []

    def srv(req: httpx.Request):
        seen.append(req)
        return httpx.Response(200, json={"candidates": [{
            "content": {"parts": [{"text": "It is 31°C in Pune."}]},
            "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://weather.test/pune"}}]}}]})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(srv), **kw))
    out = asyncio.run(jobs._web_search("google", "weather pune"))
    assert out == "It is 31°C in Pune.\n\nSources:\n- https://weather.test/pune"
    [req] = seen
    assert req.headers["x-goog-api-key"] == "g-key" and "g-key" not in str(req.url)
    assert json.loads(req.content)["tools"] == [{"google_search": {}}]


def test_openai_and_perplexity_searches_return_text_with_sources(keys, monkeypatch):
    import openai

    keys(True, openai="o-key", perplexity="p-key")
    made = []

    class Client:
        def __init__(self, **kw):
            made.append(kw)
            self.responses = NS(create=self.respond)
            self.chat = NS(completions=NS(create=self.chat_create))

        async def respond(self, **kw):
            assert kw["tools"] == [{"type": "web_search"}]
            part = NS(annotations=[NS(url="https://o.test")])
            return NS(output_text="Open answer.", output=[NS(content=[part])])

        async def chat_create(self, **kw):
            return NS(choices=[NS(message=NS(content="Sonar answer."))], citations=["https://p.test"])

    monkeypatch.setattr(openai, "AsyncOpenAI", Client)
    assert asyncio.run(jobs._web_search("openai", "q")) == "Open answer.\n\nSources:\n- https://o.test"
    assert asyncio.run(jobs._web_search("perplexity", "q")) == "Sonar answer.\n\nSources:\n- https://p.test"
    assert made[1]["base_url"] == "https://api.perplexity.ai" and made[1]["api_key"] == "p-key"
