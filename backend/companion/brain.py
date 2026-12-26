"""Which connected model answers a companion turn, and the streamed call.

The companion needs a model that can see a screenshot, reads small UI text
well, gives reasonable pixel boxes, and starts talking fast. Through
OpenRouter that's a short preference list, checked against the live
catalogue (ids change as labs ship). With only a direct key it's that
provider's vision model. Settings can pin one ("companion_model").
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from typing import AsyncIterator

from .. import capability_registry as registry
from .. import model_config
from .. import settings as app_settings
from ..clients import get_client
from ..clients.base import ModelClientError

# Fast, cheap vision models that are good at UI grounding, best first (PR E2: backend/model_config.py).
OPENROUTER_PREFERENCE = tuple(model_config.get("companion_openrouter"))
# Tools in the order the companion prefers them when several are connected.
# The built-in Oculiz AI comes before local Ollama: small local models are
# slow on most PCs and too weak to read a screen well.
TOOL_PREFERENCE = ("oculiz_pro", "openrouter", "claude", "gemini", "gpt4o", "grok", "oculiz_ai", "ollama")

# Gemini models in the order the companion tries them.
GEMINI_LADDER = tuple(model_config.get("companion_gemini"))

# Local vision models too small to follow the companion's instructions
# (they answer with stray labels like "Google Chrome (app)"). Never used.
WEAK_LOCAL_MODELS = ("moondream", "smolvlm", "tinyllava", "llava-phi", "bakllava", "llava:7b", "llava:latest")

# (tool, model) -> time until which it's out of quota / overloaded, so later
# turns skip it straight away instead of waiting on another refusal.
_cooldown: dict[tuple[str, str], float] = {}
_strikes: dict[tuple[str, str], int] = {}  # hangs in a row: each one waits longer
_cooldown_loaded = False

# A model that hasn't said a word after this long is treated as stuck.
# No screenshot. Measured 21 Dec with Haiku 5.5 first (user decision 18 Dec), the last 60 calls: first word median
# 5.5 s, 90th percentile 9.6 s, max 17 s. The old 6 s (set when Gemini, 0.5 s, came first) cut off about half of them:
# the Files lane's "take a screenshot" ended with "took too long" at 6.2 s, and each cut-off also put the model in
# cooldown. 90th percentile x 1.5, rounded up: 15 s.
FIRST_TOKEN_TIMEOUT_S = 15
# With a screenshot. TEMPORARY (F20): a measuring window, long enough to record
# Gemini's real time to first token on screen turns (the trace's
# first_token_ms). After about 20 Gemini screen turns, set it to their
# 95th percentile x 1.5, rounded up to a whole second.
SCREEN_FIRST_TOKEN_TIMEOUT_S = 20
# Autopilot's Decide (Chetan's 15 Dec run: a Decide with no first word in 6 s ended the task while the route took
# 2-11 s): its own limit. The loop's 60 s step limit still bounds the whole step.
DECIDE_FIRST_TOKEN_TIMEOUT_S = 15
GAP_TIMEOUT_S = 20
TIMEOUT_COOLDOWN_CAP_S = 30 * 60  # a model that hung is skipped at most this long (quota/daily skips aren't capped)


def _cooldown_file():
    from .. import paths

    return paths.data_dir() / "model_cooldown.json"


def _load_cooldown() -> None:
    """Skips survive restarts (a quota that resets in 11 h is still gone after a reboot)."""
    global _cooldown_loaded
    if _cooldown_loaded:
        return
    _cooldown_loaded = True
    if "pytest" in sys.modules:
        return
    try:
        rows = json.loads(_cooldown_file().read_text(encoding="utf-8"))
        now = time.time()
        for r in rows:
            if r["until"] > now:
                _cooldown[(r["tool"], r["model"])] = r["until"]
            if r.get("strikes"):
                _strikes[(r["tool"], r["model"])] = int(r["strikes"])
    except Exception:
        pass


def _save_cooldown() -> None:
    if "pytest" in sys.modules:
        return
    try:
        now = time.time()
        rows = [{"tool": t, "model": m, "until": u, "strikes": _strikes.get((t, m), 0)}
                for (t, m), u in _cooldown.items() if u > now - 24 * 3600]
        _cooldown_file().write_text(json.dumps(rows), encoding="utf-8")
    except Exception:
        pass


def _usable(tool: str, model: str) -> bool:
    _load_cooldown()
    if tool == "ollama" and any(w in (model or "").lower() for w in WEAK_LOCAL_MODELS):
        return False
    return _cooldown.get((tool, model), 0) <= time.time()


def _busy_reason(low: str) -> str:
    if "took too long" in low:
        return "timeout"
    if "per day" in low or "perday" in low or "daily" in low:
        return "daily"
    if "quota" in low or "resource_exhausted" in low:
        return "quota"
    if any(k in low for k in ("429", "rate limit", "rate-limit", "too many requests")):
        return "rate_limit"
    if any(k in low for k in ("503", "overloaded", "unavailable", "high demand")):
        return "overloaded"
    return "busy"


def note_busy(tool: str, model: str, e: Exception) -> dict:
    """Remember a refusal: out of today's quota -> until it resets; rate
    limited -> a minute; overloaded -> 20 s. Returns what was decided
    ({tool, model, seconds, reason, strikes}) for the turn's trace."""
    text = f"{getattr(e, 'detail', '') or ''} {e}"
    low = text.lower()
    wait = 20.0
    if any(k in low for k in ("429", "quota", "rate limit", "rate-limit", "too many requests", "resource_exhausted")):
        wait = 60.0
    m = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", low)
    if m and any(m.groups()):
        h, mi, s = (float(g) if g else 0.0 for g in m.groups())
        wait = max(wait, h * 3600 + mi * 60 + s)
    m = re.search(r"retry_delay\s*\{\s*seconds:\s*(\d+)", low)
    if m:
        wait = max(wait, float(m.group(1)))
    if "per day" in low or "perday" in low or "daily" in low:
        wait = max(wait, 3600.0)
    _load_cooldown()
    if any(k in low for k in ("503", "overloaded", "unavailable", "high demand")) and "took too long" not in low:
        # Overloaded: 2 minutes, then 10, then 30 if it keeps refusing.
        n = _strikes.get((tool, model), 0) + 1
        _strikes[(tool, model)] = n
        wait = max(wait, (120.0, 600.0, 1800.0)[min(n, 3) - 1])
    if "took too long" in low:
        # Hung without a word. Once: skip it 10 minutes; again and after: 30
        # minutes (F20: a slow morning mustn't lock a model out for hours).
        n = _strikes.get((tool, model), 0) + 1
        _strikes[(tool, model)] = n
        wait = max(wait, min(600.0 * (3 ** (n - 1)), float(TIMEOUT_COOLDOWN_CAP_S)))
    wait = min(wait, 24 * 3600.0)
    _cooldown[(tool, model)] = time.time() + wait
    _save_cooldown()
    return {"tool": tool, "model": model, "seconds": round(wait), "reason": _busy_reason(low),
            "strikes": _strikes.get((tool, model), 0)}


def note_ok(tool: str, model: str) -> None:
    """It answered: forget past refusals, so a later blip starts at the short wait again."""
    _load_cooldown()
    if _strikes.pop((tool, model), None) is not None:
        _save_cooldown()


class NoModel(RuntimeError):
    pass


NO_AI = "Connect an AI in Oculiz first — open Oculiz, then Settings → Connect AI."
SIGNED_OUT = "You're signed out of Oculiz, so Oculiz AI can't answer. Sign in again in Oculiz, under Settings."


def no_model_message() -> str:
    """Why no AI can answer, in the user's words: signed out of Oculiz, or nothing connected."""
    try:
        from .. import oculiz_account

        if not oculiz_account.signed_in():
            return SIGNED_OUT
    except Exception:
        pass
    from .. import edition

    if not edition.own_keys():
        return edition.BUSY  # F51: signed in, but Oculiz AI can't be reached
    return NO_AI


class NoScreenModel(NoModel):
    """The only connected AI is a local Ollama model, and the request needs the screen."""


# Ollama answers Query turns only (no screen): Look and Guide never route to it.
# Query asks it for this context window; Ollama's own default is 4,096 below
# 24 GiB VRAM (docs.ollama.com/context-length), too small for a turn.
LOCAL_ONLY = ("ollama",)
# What Oculiz AI's server routes on (worker aiChat, F46/F47): the turn's profile.
# UIX-A: "autopilot_decide" is the UI executor's Decide call (autopilot/decide.py). The worker routes it on its own
# (F227: Gemini, then paid zero-retention OpenRouter, never a free model or Workers AI). Not in TURN_KINDS
# (that tuple is the profiles' turns, pinned by tests/test_worker_routing.py); stream() accepts it by name.
AUTOPILOT_DECIDE = "autopilot_decide"
INTENT = "intent"  # Part C: the intent call (intent_call.py); worker: Gemini -> paid zero-retention OpenRouter -> busy
# The engine (companion/engine/): its planner and its fast decisions. The worker routes both on their own (paid, zero
# retention, never free, never Workers AI, never a picked model). The planner's text-only prompt is long, so it gets
# its own first-word limit; with a picture the screen limit applies as for every call.
ENGINE = "engine"
ENGINE_QUICK = "engine_quick"
ENGINE_HARD = "engine_hard"  # item 3: the engine's planner after repeated misses (the worker's stronger chain)
ENGINE_FIRST_TOKEN_S = {ENGINE: 15, ENGINE_QUICK: 6, ENGINE_HARD: 20}
TURN_KINDS = ("guide", "look", "query", "files")
OLLAMA_QUERY_NUM_CTX = 8192
SCREEN_NEEDS_A_REAL_AI = ("Screen questions need Oculiz AI or your own AI key. Ollama on this computer answers "
                          "questions that don't need the screen. You can connect one in Oculiz, under Settings, "
                          "Connect AI.")


async def _model_for(tool: str) -> str | None:
    """The model to use for one connected tool right now, or None if it's out
    of capacity."""
    if tool == "openrouter":
        catalogue = await registry.openrouter_catalogue()
        ids = {m["id"] for m in catalogue if m.get("vision")}
        for model in OPENROUTER_PREFERENCE:
            if model in ids and _usable(tool, model):
                return model
        model = await registry.openrouter_vision_model()
        return model if model and _usable(tool, model) else None
    if tool == "gemini":
        # Flash: far faster than Pro, higher free-tier limits, and excellent
        # at reading screens. When Flash is overloaded (Google's "high
        # demand" 503s), Flash-Lite is fast and usually has room; Pro last.
        return next((g for g in GEMINI_LADDER if _usable(tool, g)), None)
    model = await registry.vision_model_for(tool)
    if model and _usable(tool, model):
        return model
    # Its best model is out of quota: its fast model may still have room.
    cheap = (registry.TOOL_REGISTRY.get(tool) or {}).get("cheapest_model")
    if model and cheap and cheap != model and tool not in ("ollama", "oculiz_pro") and _usable(tool, cheap):
        return cheap
    return None


async def pick(skip: tuple[str, ...] = ()) -> tuple[str, str]:
    """(tool, model) for the next turn when nothing was chosen: Oculiz AI
    first (fastest for everyday questions), then the user's own AIs.
    Raises NoModel when nothing that can see the screen is connected."""
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return "fake", "scripted-test-model"
    connected = await registry.connected_tools()
    pinned = (app_settings.load().get("companion_model") or "").strip()
    if pinned and ":" in pinned:
        tool, model = pinned.split(":", 1)
        if tool in connected and model and _usable(tool, model):
            return tool, model
    order = ["oculiz_ai", *TOOL_PREFERENCE]
    try:
        from .. import ai_models

        await asyncio.to_thread(ai_models.refresh_status)
        if ai_models._status["status"] and not any(ai_models.available(k) for k in ai_models.MODELS)                 and any(t in connected for t in TOOL_PREFERENCE):
            # Every Oculiz model is resting (today's allowance): go straight to the user's own AI.
            order = [*TOOL_PREFERENCE, "oculiz_ai"]
    except Exception:
        pass
    for tool in order:
        if tool not in connected or tool in skip:
            continue
        model = await _model_for(tool)
        if model:
            return tool, model
    if skip and any(t in connected for t in skip):
        raise NoScreenModel(SCREEN_NEEDS_A_REAL_AI)
    raise NoModel("No AI that can see your screen is connected yet.")


# Tools the user can switch the companion and Present mode to, best first.
# (Oculiz AI is the fast default; "best" means the strongest of these.)
BEST_ORDER = ("claude", "gpt4o", "gemini", "openrouter", "oculiz_pro", "grok")


# The model that really answered the last Oculiz AI request (the server
# names it; it can differ from the pick when that one was busy).
LAST_ANSWERED_BY = ""


def label(tool: str, model: str = "") -> str:
    if tool == "oculiz_ai":
        from .. import ai_models

        return ai_models.label(model) if ai_models.is_model(model) else "Oculiz AI"
    return (registry.TOOL_REGISTRY.get(tool) or {}).get("label") or tool


async def best() -> tuple[str, str]:
    """The strongest connected AI with room right now (falls back to pick())."""
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return "fake", "scripted-test-model"
    connected = await registry.connected_tools()
    for tool in BEST_ORDER:
        if tool in connected:
            model = await _model_for(tool)
            if model:
                return tool, model
    return await pick()


def current_choice() -> str:
    """The saved choice of AI (settings "companion_choice"): "auto" (Oculiz AI), "best" or a tool id. An older "oculiz_ai:<model>" counts as "auto"."""
    try:
        return str(app_settings.load().get("companion_choice") or "auto").strip() or "auto"
    except Exception:
        return "auto"


def set_choice(choice: str) -> str:
    """Save the choice of AI; every surface (orb, Settings, words, the engine) reads it back."""
    choice = (choice or "auto").strip()[:80] or "auto"
    app_settings.save({"companion_choice": choice})
    try:
        from .session import STATE

        STATE.choice["companion"] = choice
    except Exception:
        pass
    return choice


async def for_screen(strong: bool = False) -> tuple[str, str]:
    """(tool, model) for a request that sends the screen, honouring the saved choice. `strong` (item 3, the engine
    after repeated misses) on Auto: the strongest of the user's own AIs, else Oculiz AI (whose engine_hard route is
    the stronger chain). A model the user chose is always kept."""
    choice = current_choice()
    if strong and choice in ("", "auto") and os.environ.get("OCULIZ_FAKE_BRAIN") != "1":
        connected = await registry.connected_tools()
        for tool in BEST_ORDER:
            if tool in connected and tool not in LOCAL_ONLY:
                model = await _model_for(tool)
                if model:
                    return tool, model
    if choice in ("", "auto"):
        return await pick()
    return await resolve_screen(choice)


async def stand_in(tool: str) -> tuple[str, str] | None:
    """Oculiz AI, for the rest of a request whose AI (`tool`, one of the user's own) failed or never began to answer
    (bug 182); None when there is no Oculiz AI to turn to. The saved choice stays as the user left it."""
    if tool in ("", "fake", "oculiz_ai") or "oculiz_ai" not in await registry.connected_tools():
        return None
    model = await _model_for("oculiz_ai")
    return ("oculiz_ai", model) if model else None


def stand_in_line(tool: str) -> str:
    line = f"{label(tool)} didn't answer, so Oculiz AI is doing this one."
    if current_choice() in ("", "auto"):  # not an AI they picked: nothing to go back from
        return line
    return line + ' To stay with Oculiz AI, say "go back to Oculiz".'


async def for_work(choice: str) -> tuple[str, str]:
    """(tool, model) for real work the AI does itself (the user's direction, 18 Dec 2026: a document, a sheet with
    pivots, a deck, code): on Auto, the strongest of the user's own AIs, else Oculiz AI (loop.decide then asks it for
    its strongest model). A choice the user made is always kept."""
    if choice not in ("", "auto") or os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return await resolve(choice)
    connected = await registry.connected_tools()
    for tool in BEST_ORDER:
        if tool in connected and tool not in LOCAL_ONLY and tool != "oculiz_ai":
            model = await _model_for(tool)
            if model:
                return tool, model
    return await resolve(choice)


async def resolve(choice: str) -> tuple[str, str]:
    """(tool, model) for a choice: "auto" (Oculiz AI first), "best", or a tool id."""
    choice = (choice or "auto").strip()
    if choice == "best":
        return await best()
    if choice.startswith("oculiz_ai:"):
        # A single Oculiz model can no longer be picked: an older saved pick means Oculiz AI.
        choice = "auto"
    if choice not in ("", "auto"):
        connected = await registry.connected_tools()
        if choice in connected:
            model = await _model_for(choice)
            if model:
                return choice, model
    return await pick()


async def resolve_screen(choice: str) -> tuple[str, str]:
    """Like resolve(), for a request that sends the screen: never a local
    Ollama model. Raises NoScreenModel when Ollama is all there is."""
    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return "fake", "scripted-test-model"
    choice = (choice or "auto").strip()
    if choice not in ("", "auto", "best") and choice not in LOCAL_ONLY:
        tool, model = await resolve(choice)
        if tool not in LOCAL_ONLY:
            return tool, model
    if choice == "best":
        connected = await registry.connected_tools()
        for tool in BEST_ORDER:
            if tool in connected and tool not in LOCAL_ONLY:
                model = await _model_for(tool)
                if model:
                    return tool, model
    return await pick(skip=LOCAL_ONLY)


async def choices() -> list[dict]:
    """What the model picker offers: two kinds of AI only. Oculiz AI (the default; Oculiz picks
    the model for each request) and each AI the user has connected with their own key that can
    see the screen. Single Oculiz models are not offered."""
    out = [{"id": "auto", "label": "Oculiz AI", "group": "oculiz", "logo": "", "tags": ["Recommended"],
            "hint": "Included with your plan: Oculiz picks the right model for each request"}]
    try:
        connected = await registry.connected_tools()
    except Exception:
        connected = []
    for tool in registry.VISION_CAPABLE_ORDER:
        if tool in connected and tool not in ("oculiz_ai",):
            out.append({"id": tool, "label": label(tool), "group": "yours", "hint": "Your connected AI · your key, no credits"})
    return out


async def is_connected(tool: str) -> bool:
    try:
        return tool in await registry.connected_tools()
    except Exception:
        return False


async def alternatives(tool: str, model: str) -> list[tuple[str, str]]:
    """What to try, in order, if (tool, model) is rate-limited or busy before
    it says anything: the same AI's fast model first (e.g. Gemini Flash has far
    higher free-tier limits than Gemini Pro), then any other connected AI that
    can see the screen."""
    if tool == "fake":
        return []
    out: list[tuple[str, str]] = []
    if tool == "gemini":
        out += [(tool, g) for g in GEMINI_LADDER if g != model and _usable(tool, g)]
    profile = registry.TOOL_REGISTRY.get(tool) or {}
    cheap = profile.get("cheapest_model")
    if (tool != "gemini" and cheap and cheap != model and tool in registry.VISION_CAPABLE_ORDER
            and tool not in ("openrouter", "oculiz_pro", "ollama") and _usable(tool, cheap)):
        out.append((tool, cheap))
    try:
        connected = await registry.connected_tools()
    except Exception:
        return out
    for other in TOOL_PREFERENCE:
        if other == tool or other not in connected:
            continue
        if other == "gemini":
            g = next((g for g in GEMINI_LADDER if _usable(other, g)), "")
            if g:
                out.append((other, g))
            continue
        try:
            m = await registry.vision_model_for(other)
        except Exception:
            m = ""
        if m and _usable(other, m):
            out.append((other, m))
    return out


def is_busy_error(e: Exception) -> bool:
    """Rate limits / overload: worth retrying on another model right away."""
    text = f"{getattr(e, 'detail', '') or ''} {e}".lower()
    return any(k in text for k in ("429", "rate limit", "rate-limit", "ratelimit", "resource_exhausted",
                                   "quota", "overloaded", "503", "unavailable", "too many requests"))


def _meter_from(client, meter: dict | None) -> None:
    """Copy what the client learned about the call (the model that really
    answered, credits charged, token usage) into the turn's meter."""
    if meter is None:
        return
    meter["answered_by"] = getattr(client, "answered_by", "") or ""
    meter["model_version"] = getattr(client, "answered_version", "") or ""  # F82
    meter["credits"] = getattr(client, "credits_used", None)
    meter["credits_base"] = getattr(client, "credits_base", None)
    meter["usage"] = getattr(client, "usage", None)
    if getattr(client, "ended", ""):  # "length" or "closed": the reply stopped early (clients/base.py)
        meter["ended"] = client.ended
    if hasattr(client, "http_status"):  # F102: Oculiz AI's HTTP status and pin diagnostic, for the Files trace
        meter["http_status"] = getattr(client, "http_status", None)
        meter["files_pin"] = getattr(client, "files_pin", "") or ""


async def stream(tool: str, model: str, system: str, messages: list[dict], image_b64: str | None,
                 meter: dict | None = None, kind: str = "") -> AsyncIterator[str]:
    """Stream one model call. `meter`, when given, is filled with the call's
    answered_by / credits / usage (for the turn's trace) as they become known.
    `kind` (guide, look, query) tells Oculiz AI's server which route to take
    (F46/F47: x-oculiz-kind)."""
    if tool == "fake":
        async for chunk in _fake_stream(messages):
            yield chunk
        return
    client = get_client(tool)
    if (kind in TURN_KINDS or kind in (AUTOPILOT_DECIDE, INTENT, ENGINE, ENGINE_QUICK, ENGINE_HARD)) \
            and hasattr(client, "kind"):
        client.kind = kind
    # Never hang: give up if the model goes quiet (first words within
    # FIRST_TOKEN_TIMEOUT_S, or SCREEN_FIRST_TOKEN_TIMEOUT_S with a
    # screenshot; then no gap longer than GAP_TIMEOUT_S) and move on to the next AI.
    images = [image_b64] if image_b64 else None  # no screenshot unless the question needed one
    pictured = bool(image_b64) or any(isinstance(m.get("content"), list) and any(
        isinstance(p, dict) and p.get("type") == "image_url" for p in m["content"]) for m in messages or [])
    first_limit = SCREEN_FIRST_TOKEN_TIMEOUT_S if pictured else (
        DECIDE_FIRST_TOKEN_TIMEOUT_S if kind == AUTOPILOT_DECIDE else FIRST_TOKEN_TIMEOUT_S)
    if meter is not None:
        meter["first_token_limit_s"] = first_limit
    t0 = time.perf_counter()
    extra = {"options": {"num_ctx": OLLAMA_QUERY_NUM_CTX}} if tool == "ollama" else {}  # Query only: see LOCAL_ONLY
    if kind in ENGINE_FIRST_TOKEN_S and not image_b64:  # the engine's own limit (a picture keeps the screen limit)
        first_limit = ENGINE_FIRST_TOKEN_S[kind]
        if meter is not None:
            meter["first_token_limit_s"] = first_limit
    agen = client.complete(model=model, messages=messages, system=system, images_b64=images, **extra).__aiter__()
    first = True
    while True:
        try:
            chunk = await asyncio.wait_for(agen.__anext__(), timeout=first_limit if first else GAP_TIMEOUT_S)
        except StopAsyncIteration:
            _meter_from(client, meter)
            return
        except ModelClientError:
            if meter is not None and hasattr(client, "http_status"):
                meter["http_status"] = getattr(client, "http_status", None)  # F102: a failed call's status too
            raise
        except asyncio.TimeoutError:
            try:
                await agen.aclose()
            except Exception:
                pass
            raise ModelTimeout(f"{tool} took too long to answer (503 timeout).",
                               first_token=first, waited_s=first_limit if first else GAP_TIMEOUT_S) from None
        if first and tool == "oculiz_ai":
            global LAST_ANSWERED_BY
            LAST_ANSWERED_BY = getattr(client, "answered_by", "") or ""
        if first:
            _meter_from(client, meter)  # headers are known once it starts; usage comes at the end
            if meter is not None:
                meter["first_token_ms"] = round((time.perf_counter() - t0) * 1000)
        first = False
        yield chunk


class ModelTimeout(RuntimeError):
    """No first token in time (first_token=True), or too long a gap after it."""

    def __init__(self, msg: str, *, first_token: bool = True, waited_s: float = 0.0):
        super().__init__(msg)
        self.first_token, self.waited_s = first_token, waited_s


async def _fake_stream(messages: list[dict]) -> AsyncIterator[str]:
    """Dev testing only (OCULIZ_FAKE_BRAIN=1): a scripted answer that points
    at the first real control from the CONTROLS list, so the whole pipeline
    (capture, controls, parsing, snapping, voice, drawing) runs without an
    API key. Guided when the question asks for it."""
    content = messages[-1]["content"] if messages else ""
    if content.startswith("FOLDER: ") and "TASK (the user's words): " in content:
        # Phase 7.2, Files: the listing comes with the request; sort what's there by kind
        # (the smoke check's tidy), as a bash script.
        task = content.split("TASK (the user's words): ", 1)[1].split("\n", 1)[0]
        from . import intent

        named = intent.settings_named(task)
        if named:  # phase 7.2 (f): a settings recipe
            num = re.search(r"\d+", task)
            value = {"dark_mode": "off" if re.search(r"\b(?:off|light)\b", task, re.I) else "on",
                     "volume": num.group(0) if num else "50", "wallpaper": "~/Pictures/wallpaper.jpg"}.get(named[0], "on")
            for line in ["```bash", f"oculiz setting {named[0]} {value}", "```"]:
                await asyncio.sleep(0.05)
                yield line + "\n"
            return
        rows = re.findall(r"^(.+?) \| (\w+) \| [\d,]+ bytes \| ", content, re.M)
        where = {"image": "Images", "screenshot": "Images", "pdf": "Documents", "document": "Documents"}

        def q(name: str) -> str:
            return '"' + re.sub(r'([\\"$`])', r"\\\1", name) + '"'

        body = []
        for name, kind in rows:
            if kind in where:
                body.append(f"mv {q(name)} {where[kind]}/")
            elif kind == "installer":
                body.append(f"rm {q(name)}")
        if not body:
            lines = ["Nothing to sort here."]
        else:
            made = sorted({ln.rsplit(" ", 1)[1].rstrip("/") for ln in body if ln.startswith("mv ")})
            lines = ["I'll sort these by kind.", "```bash", *([f"mkdir -p {' '.join(made)}"] if made else []),
                     *body, "```"]
        for line in lines:
            await asyncio.sleep(0.05)
            yield line + "\n"
        return
    if "Screen: not shared" in content:
        yield "need_screen(\"your screen\")\n"  # as the blind prompt asks: look first, say nothing
        return
    m = re.search(r'^\[\d+\] (\w+) "([^"]*)" (\d+) (\d+) (\d+) (\d+)', content, re.M)
    size = re.search(r"Screenshot: (\d+)x(\d+)", content)
    w, h = (int(size.group(1)), int(size.group(2))) if size else (1280, 720)
    guided = bool(re.search(r"walk me|guide|how do i|step", content, re.I))
    continuing = "GUIDING:" in content
    if m:
        kind, name = m.group(1), m.group(2) or m.group(1)
        x, y, cw, ch = map(int, m.groups()[2:])
    else:
        kind, name, x, y, cw, ch = "button", "this", w // 2 - 40, h // 2 - 15, 80, 30
    if continuing:
        lines = ['say("Nice, that worked. That was the last step.")', "done()"]
    elif guided:
        lines = ["step(1, 2)", f'say("First, click {name} right here.")', f'target({x}, {y}, {cw}, {ch}, "{name}")']
    else:
        lines = [
            f'say("That\'s the {name} {kind}, right here.")',
            f'ring({x}, {y}, {cw}, {ch}, "{name}")',
            'say("And this whole area is the window you\'re working in.")',
            f"box({max(0, w // 6)}, {max(0, h // 5)}, {w // 2}, {h // 2}, \"Your window\")",
            'card("Quick test", ["Capture and controls work", "Drawing is paced to the voice", "Follow-ups below"])',
            'next(["Guide me through it", "What else is here?"])',
        ]
    for line in lines:
        await asyncio.sleep(0.25)
        yield line + "\n"
