"""22 Dec: the planner's first word took 3.1-3.9 s though its instructions are marked for caching, and nothing recorded
whether the cache was hit or which provider answered. The debug log's model_call now says both."""

from __future__ import annotations

from types import SimpleNamespace

from backend.clients.base import provider_of, usage_from


def test_cached_tokens_are_read_when_the_provider_reports_them():
    u = {"prompt_tokens": 5135, "completion_tokens": 236,
         "prompt_tokens_details": {"cached_tokens": 2900, "cache_write_tokens": 0}}
    assert usage_from(u) == {"input": 5135, "output": 236, "cached": 2900, "cache_write": 0}
    obj = SimpleNamespace(prompt_tokens=10, completion_tokens=2, prompt_tokens_details=SimpleNamespace(cached_tokens=8))
    assert usage_from(obj) == {"input": 10, "output": 2, "cached": 8}


def test_a_usage_without_details_keeps_its_two_keys():
    assert usage_from({"prompt_tokens": 3, "completion_tokens": 1}) == {"input": 3, "output": 1}
    assert usage_from({"prompt_tokens": 3, "completion_tokens": 1, "prompt_tokens_details": None}) == \
        {"input": 3, "output": 1}
    assert usage_from(None) is None


def test_the_provider_comes_from_the_chunks_extra_field():
    assert provider_of(SimpleNamespace(model_extra={"provider": "Amazon Bedrock"})) == "Amazon Bedrock"
    assert provider_of({"provider": "Anthropic"}) == "Anthropic"
    assert provider_of(SimpleNamespace(model_extra={})) == ""
    assert provider_of(SimpleNamespace(model_extra=None)) == ""
    assert provider_of(SimpleNamespace(model_extra={"provider": 3})) == ""


def test_the_debug_log_line_carries_the_provider():
    import inspect

    from backend.companion import debug_trace

    src = inspect.getsource(debug_trace)
    assert '"provider": str(getattr(client, "answered_provider"' in src
    assert '("answered_provider", "")' in src  # reset before each call, so a failed call never shows the last one's
