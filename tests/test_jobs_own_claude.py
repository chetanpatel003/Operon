"""Jobs on the user's own Claude or Gemini key (18 Dec 2026): the OpenAI-shaped job loop runs on Claude through the
Anthropic SDK; Claude's blocks (thinking included) go back unchanged; a refusal ends the job plainly."""

from __future__ import annotations

import json
from types import SimpleNamespace as NS

from backend.agents import claude_chat, jobs


def _block(**kw):
    b = NS(**kw)
    b.model_dump = lambda mode="json", exclude_none=True, b=b: {k: v for k, v in vars(b).items()
                                                                if k != "model_dump" and v is not None}
    return b


def test_history_becomes_claude_messages_with_its_own_blocks_and_grouped_tool_results():
    raw = [{"type": "thinking", "thinking": "", "signature": "sig"},
           {"type": "tool_use", "id": "t1", "name": "update_plan", "input": {"steps": []}},
           {"type": "tool_use", "id": "t2", "name": "write_file", "input": {"path": "a"}}]
    hist = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "make a report"},
            {"role": "assistant", "content": "", "tool_calls": [], "_claude": raw},
            {"role": "tool", "tool_call_id": "t1", "content": "plan updated"},
            {"role": "tool", "tool_call_id": "t2", "content": "written"}]
    system, msgs = claude_chat.messages_of(hist)
    assert system == "SYS" and msgs[1]["content"] == raw  # replayed exactly as Claude sent them
    assert [b["tool_use_id"] for b in msgs[2]["content"]] == ["t1", "t2"] and len(msgs) == 3


async def test_a_call_sends_drop_block_fallbacks_and_reads_tool_calls(monkeypatch):
    sent = {}

    class Beta:
        async def create(self, **kw):
            sent.update(kw)
            return NS(stop_reason="tool_use", content=[
                _block(type="thinking", thinking="", signature="s"),
                _block(type="text", text="Planning.", citations=None),
                _block(type="tool_use", id="t9", name="write_file", input={"path": "r.md", "content": "x"})])

    class FakeAnthropic:
        def __init__(self, **kw):
            self.beta = NS(messages=Beta())

    import anthropic
    monkeypatch.setattr(anthropic, "AsyncAnthropic", FakeAnthropic)
    client = claude_chat.ClaudeChat("sk-test")
    r = await client.chat.completions.create(model="claude-opus-5-5", messages=[
        {"role": "system", "content": "SYS"}, {"role": "user", "content": "go"}],
        tools=[{"type": "function", "function": {"name": "write_file", "description": "d",
                                                 "parameters": {"type": "object"}}}])
    assert sent["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
    assert "thinking-binding-controls-2026-08-01" in sent["betas"] and sent["fallbacks"] == "default"
    assert sent["tools"][0]["input_schema"] == {"type": "object"} and sent["system"] == "SYS"
    msg = r.choices[0].message
    assert msg.content == "Planning." and msg.tool_calls[0].function.name == "write_file"
    assert json.loads(msg.tool_calls[0].function.arguments) == {"path": "r.md", "content": "x"}
    assert msg.raw_blocks[0] == {"type": "thinking", "thinking": "", "signature": "s"}
    assert msg.tool_calls[0].model_dump()["id"] == "t9"


def test_a_refusal_ends_plainly():
    r = claude_chat.reply_of(NS(stop_reason="refusal", content=[]))
    assert r.choices[0].message.content == claude_chat.REFUSED and r.choices[0].message.tool_calls == []


async def test_jobs_pick_the_users_claude_or_gemini_key(monkeypatch):
    from backend import config, edition

    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    monkeypatch.setattr(edition, "own_keys", lambda: True)
    keys = {"anthropic": "sk-ant"}
    monkeypatch.setattr(config, "get_key", lambda p: keys.get(p))
    monkeypatch.setattr(jobs.app_settings, "load", lambda: {})
    assert await jobs.pick_model() == ("anthropic", "claude-opus-5-5")
    keys.clear(); keys["google"] = "g-key"
    assert await jobs.pick_model() == ("google", "gemini-flash-latest")
    assert str(jobs._client("google").base_url).startswith("https://generativelanguage.googleapis.com/")
