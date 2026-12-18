"""Background jobs on the user's own Anthropic key (the user's direction, 18 Dec 2026: with their own key Oculiz runs
completely on it). jobs._loop speaks the OpenAI chat shape (client.chat.completions.create, tool_calls, role "tool");
this adapter answers in that shape and calls Claude through the official SDK's Messages API.

What it keeps right:
- Claude's own reply blocks (thinking included) ride on the job's assistant message as "_claude" and go back
  unchanged on every later request: Claude Opus 5.5 always thinks, and its thinking blocks must be replayed as they
  came. jobs._compact shortens old tool outputs, which changes the history, so every request sets
  thinking.block_binding.prefix_mismatch_behavior "drop_block" (beta thinking-binding-controls-2026-08-01): a block
  that no longer matches is dropped, never a 400.
- consecutive tool results become one user message of tool_result blocks, in order, each with its tool_use id.
- a refusal (stop_reason "refusal") ends the job with a plain line; server-side fallbacks ("default") are on.
"""

from __future__ import annotations

import json
from types import SimpleNamespace as NS
from typing import Any

from .. import model_config

BETAS = ["server-side-fallback-2026-07-01", "thinking-binding-controls-2026-08-01"]
MAX_TOKENS = 16000
REFUSED = "I can't help with that one."


def tools_of(schemas: list[dict]) -> list[dict]:
    """OpenAI function tools to Claude tools."""
    out = []
    for t in schemas or ():
        f = t.get("function") or {}
        if f.get("name"):
            out.append({"name": f["name"], "description": str(f.get("description") or "")[:1024],
                        "input_schema": f.get("parameters") or {"type": "object", "properties": {}}})
    return out


def messages_of(messages: list[dict]) -> tuple[str, list[dict]]:
    """(system, Claude messages) from the job's OpenAI-shaped history."""
    system, out = "", []
    for m in messages:
        role = m.get("role")
        if role == "system":
            system = str(m.get("content") or "")
            continue
        if role == "assistant":
            blocks = m.get("_claude")
            if not blocks:  # a turn that didn't come from Claude: rebuilt from its text and tool calls
                blocks = [{"type": "text", "text": str(m["content"])}] if m.get("content") else []
                for c in m.get("tool_calls") or ():
                    fn = c.get("function") or {}
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    blocks.append({"type": "tool_use", "id": c.get("id"), "name": fn.get("name"), "input": args})
            out.append({"role": "assistant", "content": list(blocks) or [{"type": "text", "text": "…"}]})
            continue
        if role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.get("tool_call_id"), "content": str(m.get("content") or "")}
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) \
                    and all(b.get("type") == "tool_result" for b in out[-1]["content"]):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
            continue
        out.append({"role": "user", "content": str(m.get("content") or "")})
    return system, out


def _dump(block: Any) -> dict:
    return block.model_dump(mode="json", exclude_none=True) if hasattr(block, "model_dump") else dict(block)


def reply_of(resp: Any) -> NS:
    """The OpenAI-shaped response jobs._loop reads: choices[0].message with content, tool_calls and raw_blocks."""
    if getattr(resp, "stop_reason", "") == "refusal":
        msg = NS(content=REFUSED, tool_calls=[], raw_blocks=None)
        return NS(choices=[NS(message=msg, finish_reason="stop")])
    blocks = list(getattr(resp, "content", None) or [])
    text = "".join(getattr(b, "text", "") for b in blocks if getattr(b, "type", "") == "text")
    calls = []
    for b in blocks:
        if getattr(b, "type", "") == "tool_use":
            fn = NS(name=b.name, arguments=json.dumps(b.input or {}))
            call = NS(id=b.id, type="function", function=fn)
            call.model_dump = (lambda c=call: {"id": c.id, "type": "function",
                                               "function": {"name": c.function.name,
                                                            "arguments": c.function.arguments}})
            calls.append(call)
    msg = NS(content=text, tool_calls=calls, raw_blocks=[_dump(b) for b in blocks])
    return NS(choices=[NS(message=msg, finish_reason="tool_calls" if calls else "stop")])


class _Completions:
    def __init__(self, key: str) -> None:
        import anthropic

        self._client = anthropic.AsyncAnthropic(api_key=key, max_retries=2, timeout=600.0)

    async def create(self, model: str, messages: list[dict], tools=None, tool_choice=None, **_) -> NS:
        system, msgs = messages_of(messages)
        resp = await self._client.beta.messages.create(
            model=model or model_config.get("jobs_anthropic"), max_tokens=MAX_TOKENS, system=system, messages=msgs,
            tools=tools_of(tools or []), output_config={"effort": "high"},
            thinking={"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
            betas=BETAS, fallbacks="default",
        )
        return reply_of(resp)


class ClaudeChat:
    """client.chat.completions.create(...) on the user's Anthropic key."""

    def __init__(self, key: str) -> None:
        self.chat = NS(completions=_Completions(key))
