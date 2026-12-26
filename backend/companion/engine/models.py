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

import re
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
    ended: str = ""  # how the last reply's stream ended (Planner.stream)
    tool: str = ""  # the AI of the last call
    instead: Optional[tuple] = None  # bug 182: Oculiz AI, once the user's own AI has failed in this request
    strong: bool = False  # item 3: set by the loop after repeated misses; the rest of the task uses a stronger model

    def escalate(self) -> bool:
        self.strong = True
        return True

    def calm(self) -> None:
        """Back to the everyday model, once the stronger one has the task moving again (23 Dec)."""
        self.strong = False

    async def stand_in(self) -> str:
        """The last call failed or never began: Oculiz AI does the rest of this request. The line that says so, or ""
        when that call was Oculiz AI's already or there is none."""
        from .. import brain

        failed = self.tool
        self.instead = await brain.stand_in(failed)
        return brain.stand_in_line(failed) if self.instead else ""

    def name(self) -> str:
        """The user's own AI that answered (or didn't) last, by name; "" for Oculiz AI."""
        from .. import brain

        return "" if self.tool in ("", "fake", "oculiz_ai") else brain.label(self.tool)

    async def stream(self, request: PlanRequest) -> AsyncIterator[str]:
        import httpx

        from .. import brain

        t0 = time.monotonic()
        self.ended = ""
        try:
            tool, model = self.instead or await brain.for_screen(strong=self.strong)  # the user's choice, else Auto (or stronger)
        except brain.NoModel as e:
            raise PlannerError(str(e)) from e
        self.tool = tool
        if tool == "fake":  # E4: the scripted test model (OCULIZ_FAKE_BRAIN): a short demo plan, no network
            for chunk in demo_reply(request):
                yield chunk
            return
        meter: dict = {}
        messages = [{"role": "user", "content": build_prompt(request)}]
        image = request.image.b64 if request.image is not None else None  # only when the screen changed
        size = 0
        try:
            agen = brain.stream(tool, model, SYSTEM, messages, image, meter, kind=engine_kind(tool, self.strong)).__aiter__()
            try:
                async for chunk in agen:
                    size += len(chunk)
                    yield chunk
                    if size >= MAX_REPLY_CHARS:
                        self.ended = "length"
                        break
            finally:
                try:
                    await agen.aclose()
                except Exception:
                    pass
            self.ended = self.ended or meter.get("ended") or ""
        except brain.ModelClientError as e:
            if size and not getattr(e, "is_quota_error", False):
                self.ended = "closed"  # it broke off while writing: what came stands, and the planner is asked again
                return
            line = str(getattr(e, "detail", "") or "")[:200] if getattr(e, "is_quota_error", False) else ""
            line = re.sub(r"^Error code: \d+\s*-\s*", "", line)  # the server's sentence, without the code
            raise PlannerError(str(e), user_line=line) from e  # E4: "today's credits are used" reaches the user
        except (brain.ModelTimeout, httpx.TransportError) as e:
            if not size:
                raise PlannerError(str(e)) from e
            self.ended = "timeout" if isinstance(e, brain.ModelTimeout) else "closed"
        finally:
            self.last_meter = meter
            self.last_ms = int((time.monotonic() - t0) * 1000)


def engine_kind(tool: str, strong: bool) -> str:
    """The worker route for a planner call: `engine_hard` (its stronger chain) only when escalated, on Oculiz AI, and
    only once the server says it has that route (an older server would treat an unknown kind as an everyday ask)."""
    from .. import brain
    from ... import ai_models

    if strong and tool == "oculiz_ai" and ai_models.has_kind(brain.ENGINE_HARD):
        return brain.ENGINE_HARD
    return brain.ENGINE


def demo_reply(request: PlanRequest) -> list[str]:
    """The scripted model's plan (OCULIZ_FAKE_BRAIN only): look, point at the first named control, finish. It shows
    the whole path (plan card, rings, safety) with no key and no network. Written by code."""
    first = next((c for c in request.observation.controls if (c.name or "").strip() and not c.secure), None)
    lines = ['step "Look at the screen"\n']
    if first is not None and request.turn == 1:
        lines.append(f'step "Point at {first.name[:40].replace(chr(34), chr(39))}"\n')
        lines.append(f"click @{first.ref}\n")
    lines.append('done "That was the scripted test model: nothing real was planned."\n')
    return lines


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
