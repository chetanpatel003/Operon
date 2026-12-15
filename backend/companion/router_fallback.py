"""The router's model fallback (F31): when no word rule can place a request,
one light-model call returns one label: query, look, guide, files (phase 8,
F79), new_task or aside. At most 64 output tokens and 2 seconds; on a timeout, an error or
an answer that isn't a label, the router keeps today's default.

It is not the turn's model call, and nothing about it touches one: it
never sets a model cooldown (brain.note_busy is never called), never
reaches the turn's meter, and the main call's first-token window (F20)
starts only when the main call does (brain.stream times itself).
Clear cases never get here (router.wants_fallback).
"""

from __future__ import annotations

import asyncio
import inspect
import os
import re
import time

LABELS = ("query", "look", "guide", "files", "new_task", "aside")
MAX_TOKENS = 64
TIMEOUT_S = 2.0

SYSTEM = (
    "You sort one request made to a desktop assistant that can see the user's screen when it needs to. "
    "Answer with exactly one word from this list and nothing else:\n"
    "query - a question it can answer without looking at the screen\n"
    "look - about something on the user's screen: look and explain\n"
    "guide - the user wants step-by-step help doing something on their computer\n"
    "files - the user wants it done for them on their computer: open, find, move, rename, zip or delete files "
    "and folders, open a web page, launch, quit or install an app, free up space, check battery, memory or disk\n"
    "new_task - during a walkthrough: a different task from the walkthrough\n"
    "aside - during a walkthrough: about the current step or what is on the screen"
)


def parse(text: str) -> str | None:
    """The label, or None for anything else (junk keeps today's default)."""
    t = re.sub(r"[^a-z_ ]", " ", (text or "").strip().lower()).split()
    if not t:
        return None
    first = "new_task" if t[:2] == ["new", "task"] else t[0]
    return first if first in LABELS else None


def prompt(text: str, walkthrough: str = "") -> str:
    where = f"A walkthrough is under way: {walkthrough}\n" if walkthrough else "No walkthrough is under way.\n"
    return f"{where}Request: {text.strip()[:400]}"


async def _light_model() -> tuple[str, str] | None:
    """A connected tool and its light model. Reads the cooldowns (a model
    put aside isn't asked) but never sets one."""
    from .. import capability_registry as registry
    from . import brain

    connected = await registry.connected_tools()
    for tool in ("oculiz_ai", *brain.TOOL_PREFERENCE):
        if tool not in connected or tool in brain.LOCAL_ONLY:
            continue
        if tool == "oculiz_ai":
            return tool, ""  # the server's own fast pick
        model = (registry.TOOL_REGISTRY.get(tool) or {}).get("cheapest_model") or ""
        if model and brain._usable(tool, model):
            return tool, model
    return None


async def _ask(text: str, walkthrough: str) -> str | None:
    from ..clients import get_client

    picked = await _light_model()
    if picked is None:
        return None
    tool, model = picked
    client = get_client(tool)
    extra = {"max_tokens": MAX_TOKENS} if "max_tokens" in inspect.signature(client.complete).parameters else {}
    out = ""
    from . import debug_trace

    agen = client.complete(model=model, messages=[{"role": "user", "content": prompt(text, walkthrough)}],
                           system=SYSTEM, **extra).__aiter__()
    with debug_trace.stage("fallback"):  # PR I: this call's label in the debug trace
        try:
            async for chunk in agen:
                out += chunk
                if len(out) >= MAX_TOKENS * 4:  # a client without max_tokens: stop reading at about 64 tokens
                    break
        finally:
            try:
                await agen.aclose()
            except Exception:
                pass
    return parse(out)


async def classify(text: str, walkthrough: str = "") -> dict:
    """{"label": one of LABELS or None, "latency_ms", "outcome": label, timeout,
    junk, error or no_model}. Never raises, never takes longer than TIMEOUT_S."""
    t0 = time.perf_counter()
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return {"label": None, "latency_ms": 0, "outcome": "no_model"}
    try:
        label = await asyncio.wait_for(_ask(text, walkthrough), timeout=TIMEOUT_S)
        outcome = "label" if label else "junk"
    except asyncio.TimeoutError:
        label, outcome = None, "timeout"
    except Exception:
        label, outcome = None, "error"  # never a cooldown: the turn's own model is untouched
    return {"label": label, "latency_ms": round((time.perf_counter() - t0) * 1000), "outcome": outcome}
