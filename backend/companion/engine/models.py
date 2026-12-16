"""The engine's models: the planner and the fast decision call, through the companion's own model layer.

Which AI answers is brain.pick(): in v1 (edition.OWN_AI_KEYS = False) that is Oculiz AI only, through the worker's
`engine` and `engine_quick` routes (paid, zero data retention, never a free model, never a model the app picks,
priced per model, a daily cap per account). With own keys switched on (a later edition), the same pick reaches the
user's connected provider: its key lives in the OS keychain (config.get_key / backend.secrets) and its client is one
of the thin HTTP clients in backend/clients/. Nothing here reads or names a key, and no model id is written here
(models are configuration: the worker's AI_MODELS_ENGINE_CHAIN vars, or the provider the user connected).

Credits (the worker's CREDIT_COSTS x the model's AI_MODEL_MULT): a planner call is 1 credit on Haiku 5.5 or
Flash-Lite, a decision 0.2. A dry run is one planner call. A 10-look task with 5 risk decisions is about 11 credits.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import AsyncIterator, Optional

from . import quick as quick_mod
from .planner import SYSTEM, PlannerError, PlanRequest, build_prompt

MAX_REPLY_CHARS = 4000  # the planner's reply: a plan and up to MAX_LINES commands
MAX_QUICK_CHARS = 400


@dataclass
class BrainPlanner:
    """The real planner: one streamed call per look, kind `engine`. Nothing here runs in the suite (tests use
    ScriptedPlanner, or replace brain.stream)."""
    last_meter: dict = field(default_factory=dict)
    last_ms: int = 0

    async def stream(self, request: PlanRequest) -> AsyncIterator[str]:
        from .. import brain

        t0 = time.monotonic()
        try:
            tool, model = await brain.pick()
        except brain.NoModel as e:
            raise PlannerError(str(e)) from e
        meter: dict = {}
        messages = [{"role": "user", "content": build_prompt(request)}]
        image = request.image.b64 if request.image is not None else None  # only when the screen changed
        size = 0
        try:
            agen = brain.stream(tool, model, SYSTEM, messages, image, meter, kind=brain.ENGINE).__aiter__()
            try:
                async for chunk in agen:
                    size += len(chunk)
                    yield chunk
                    if size >= MAX_REPLY_CHARS:
                        break
            finally:
                try:
                    await agen.aclose()
                except Exception:
                    pass
        except (brain.ModelTimeout, brain.ModelClientError) as e:
            raise PlannerError(str(e)) from e
        finally:
            self.last_meter = meter
            self.last_ms = int((time.monotonic() - t0) * 1000)


async def quick_complete(prompt: str, system: str, image_b64: Optional[str]) -> str:
    """One decision call, kind `engine_quick`: the reply's text (short)."""
    from .. import brain

    tool, model = await brain.pick()
    out: list[str] = []
    size = 0
    agen = brain.stream(tool, model, system, [{"role": "user", "content": prompt}], image_b64, None,
                        kind=brain.ENGINE_QUICK).__aiter__()
    try:
        async for chunk in agen:
            out.append(chunk)
            size += len(chunk)
            if size >= MAX_QUICK_CHARS:
                break
    finally:
        try:
            await agen.aclose()
        except Exception:
            pass
    return "".join(out)


def make_quick() -> quick_mod.ModelQuick:
    return quick_mod.ModelQuick(quick_complete)
