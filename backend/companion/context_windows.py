"""Context windows and screenshot token costs of the models the companion can
send a request to, each with where the number comes from (K2).

A profile's token ceiling is half the smallest window among the models the
router can send that profile to (`ceiling()`); `REACHABLE` lists those models
and why each is reachable. A screenshot counts toward the budget
(`image_tokens()`); where a model's image cost isn't published, a stated
conservative default is used, never zero.

Numbers were looked up on 4 December 2026. When a model is added to
`worker/wrangler.toml`, `ai_models.MODELS`, `brain.OPENROUTER_PREFERENCE`,
`brain.GEMINI_LADDER` or a provider's best/cheapest model, add it here:
`tests/test_companion_profiles.py` fails until it is.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# -- sources -----------------------------------------------------------------
OPENROUTER = "https://openrouter.ai/api/v1/models (context_length)"
CLOUDFLARE = "https://developers.cloudflare.com/workers-ai/models/{} (Context Window)"
ANTHROPIC_MODELS = "https://docs.claude.com/en/docs/about-claude/models/overview (Context window)"
XAI = "https://docs.x.ai/docs/models (maxPromptLength)"
GEMINI_IMAGES = ("https://ai.google.dev/gemini-api/docs/media-resolution (Gemini 3/4 default: 1120 per image) and "
                 "https://ai.google.dev/gemini-api/docs/image-understanding (258 per 768x768 tile)")
ANTHROPIC_IMAGES = "https://docs.claude.com/en/docs/build-with-claude/vision (ceil(w/28) x ceil(h/28), capped)"
OPENAI_IMAGES = "https://developers.openai.com/api/docs/guides/images-vision (tiles: base + per tile; patches: x multiplier)"
OLLAMA = "https://docs.ollama.com/context-length (4k default below 24 GiB VRAM)"

# A screenshot's cost for a model whose image tokenisation isn't published:
# twice the largest published cost of a 1280x800 screenshot among the token
# rules below that count real model tokens (Gemini's 1,548), rounded up.
# Scaled up by area for larger images (the companion's are at most 1280 px).
DEFAULT_IMAGE_TOKENS = 3100
DEFAULT_IMAGE_SOURCE = "unpublished: conservative default (2 x Gemini's 1,548 for 1280x800)"


@dataclass(frozen=True)
class Model:
    window: int | None  # tokens; None = not published (see `note`)
    source: str
    image: str = "default"  # how a screenshot is counted: gemini | anthropic | anthropic_hires | openai_tiles:B:T | openai_patches:M | default | none
    note: str = ""


# "tool:model" -> its window. Oculiz AI models are keyed by what the app sends
# (picker keys) and by what the worker really calls (its model ids).
MODELS: dict[str, Model] = {
    # --- Oculiz AI picker (ai_models.MODELS -> worker MODEL_ROUTES) ---------------------------
    "oculiz_ai:claude-haiku-5.5": Model(1000000, OPENROUTER + ": anthropic/claude-haiku-5.5", "anthropic_hires"),
    "oculiz_ai:llama-3.3-70b": Model(24000, CLOUDFLARE.format("llama-3.3-70b-instruct-fp8-fast"), "none",
                                     "Workers AI's fp8-fast build; OpenRouter's copy has 131,072"),
    "oculiz_ai:llama-4-scout": Model(131000, CLOUDFLARE.format("llama-4-scout-17b-16e-instruct")),
    "oculiz_ai:gpt-oss-120b": Model(128000, CLOUDFLARE.format("gpt-oss-120b"), "none"),
    "oculiz_ai:gpt-oss-20b": Model(128000, CLOUDFLARE.format("gpt-oss-20b"), "none"),
    "oculiz_ai:qwen-3.8-27b": Model(262144, CLOUDFLARE.format("qwen3.8-27b")),
    "oculiz_ai:qwen-coder-32b": Model(32768, CLOUDFLARE.format("qwen2.5-coder-32b-instruct"), "none"),
    "oculiz_ai:mistral-small-3.1": Model(128000, CLOUDFLARE.format("mistral-small-3.1-24b-instruct")),
    "oculiz_ai:granite-micro": Model(131000, CLOUDFLARE.format("granite-4.0-h-micro"), "none"),
    "oculiz_ai:gemini-flash": Model(1048576, OPENROUTER + ": ~google/gemini-flash-latest", "gemini",
                                    "the worker calls Google's gemini-flash-latest alias"),
    "oculiz_ai:gemini-flash-lite": Model(None, "unpublished: the gemini-flash-lite-latest alias's window isn't "
                                               "listed by Google's or OpenRouter's pages", "gemini"),
    # --- worker fallback lists (wrangler.toml AI_MODELS_*), when Auto or the pick is busy -----------
    "oculiz_ai:google/gemma-4-31b-it:free": Model(262144, OPENROUTER),
    "oculiz_ai:nvidia/nemotron-3.5-super-vl:free": Model(1000000, OPENROUTER),
    "oculiz_ai:google/gemma-4-26b-a4b-it:free": Model(262144, OPENROUTER),
    "oculiz_ai:qwen/qwen3.7-flash": Model(1000000, OPENROUTER),
    "oculiz_ai:openai/gpt-5-nano": Model(400000, OPENROUTER, "openai_patches:1.5"),
    "oculiz_ai:@cf/meta/llama-4-scout-17b-16e-instruct": Model(131000, CLOUDFLARE.format("llama-4-scout-17b-16e-instruct")),
    "oculiz_ai:@cf/qwen/qwen3.8-27b": Model(262144, CLOUDFLARE.format("qwen3.8-27b")),
    "oculiz_ai:@cf/mistralai/mistral-small-3.1-24b-instruct": Model(128000, CLOUDFLARE.format("mistral-small-3.1-24b-instruct")),
    "oculiz_ai:@cf/meta/llama-3.3-70b-instruct-fp8-fast": Model(24000, CLOUDFLARE.format("llama-3.3-70b-instruct-fp8-fast"), "none"),
    "oculiz_ai:@cf/openai/gpt-oss-20b": Model(128000, CLOUDFLARE.format("gpt-oss-20b"), "none"),
    "oculiz_ai:gemini-flash-latest": Model(1048576, OPENROUTER + ": ~google/gemini-flash-latest", "gemini"),
    "oculiz_ai:gemini-flash-lite-latest": Model(None, "unpublished (see oculiz_ai:gemini-flash-lite)", "gemini"),
    # E8: live talk's model (AI_MODELS_LIVE), voice only; the engine's own prompts never go to it
    "oculiz_ai:gemini-4-live": Model(None, "unpublished: https://aistudio.google.com/docs/pricing lists its prices "
                                           "(16 Dec 2026), not its context window", "none"),
    # F46: the screen fallback through OpenRouter (AI_MODELS_OR_SCREEN), paid, zero data retention.
    "oculiz_ai:google/gemini-3.5-flash-lite": Model(1048576, OPENROUTER + " (6 Dec 2026)", "gemini"),
    "oculiz_ai:google/gemini-3.8-flash": Model(1048576, OPENROUTER + " (6 Dec 2026)", "gemini"),
    "oculiz_ai:gemini-3.8-flash": Model(1048576, OPENROUTER + ": google/gemini-3.8-flash (6 Dec 2026)", "gemini",
                                        "step 11: the Files bake-off's pinned Flash (AI_MODELS_FILES_PINNABLE)"),
    # R8.3: the eval's OpenRouter pins (AI_MODELS_AUTOPILOT_PINNABLE, AI_MODELS_FILES_PINNABLE), eval accounts only
    "oculiz_ai:anthropic/claude-haiku-5.5": Model(1000000, OPENROUTER, "anthropic_hires"),
    # 22 Dec 2026: the engine's planner after a miss (AI_MODELS_ENGINE_HARD_CHAIN)
    "oculiz_ai:anthropic/claude-sonnet-5.5": Model(1000000, OPENROUTER + " (22 Dec 2026)", "anthropic_hires"),
    "oculiz_ai:openai/gpt-6-luna": Model(1050000, OPENROUTER, "default",
                                         "OpenAI's image page lists no multiplier for gpt-6-luna"),
    "oculiz_ai:openai/gpt-6.1-terra": Model(None, "unpublished: not checked yet; an eval pin only (R8), text only", "default"),
    "oculiz_ai:openai/gpt-6.2-sol": Model(None, "unpublished: not checked yet; an eval pin only (R8), text only", "default"),
    # --- the user's own AIs (brain._model_for / brain.alternatives) ----------------------------------
    "claude:claude-opus-5": Model(1000000, OPENROUTER + ": anthropic/claude-opus-5", "anthropic_hires"),
    "claude:claude-haiku-4-5-20251001": Model(200000, OPENROUTER + ": anthropic/claude-haiku-4.5", "anthropic"),
    "gpt4o:gpt-4o": Model(128000, OPENROUTER + ": openai/gpt-4o", "openai_tiles:85:170"),
    "gpt4o:gpt-4o-mini": Model(128000, OPENROUTER + ": openai/gpt-4o-mini", "openai_tiles:2833:5667"),
    "gemini:gemini-flash-latest": Model(1048576, OPENROUTER + ": ~google/gemini-flash-latest", "gemini"),
    "gemini:gemini-flash-lite-latest": Model(None, "unpublished (see oculiz_ai:gemini-flash-lite)", "gemini"),
    "gemini:gemini-pro-latest": Model(1048576, OPENROUTER + ": ~google/gemini-pro-latest", "gemini"),
    "grok:grok-4.7": Model(500000, XAI),
    "grok:grok-4.6": Model(500000, XAI),
    "openrouter:anthropic/claude-haiku-5.5": Model(1000000, OPENROUTER, "anthropic_hires"),
    "openrouter:openai/gpt-6-luna": Model(1050000, OPENROUTER, "default",
                                          "OpenAI's image page lists no multiplier for gpt-6-luna"),
    "openrouter:google/gemini-3.8-flash": Model(1048576, OPENROUTER, "gemini"),
    "openrouter:anthropic/claude-sonnet-5.5": Model(1000000, OPENROUTER, "anthropic_hires"),
    "openrouter:google/gemini-3.7-flash": Model(1048576, OPENROUTER, "gemini"),
    # Query only (brain.LOCAL_ONLY): Query turns ask Ollama for num_ctx 8192
    # (brain.OLLAMA_QUERY_NUM_CTX); Ollama's own default is 4,096. Look and
    # Guide never route to it.
    "ollama:*": Model(8192, "num_ctx the companion requests for Query turns (brain.OLLAMA_QUERY_NUM_CTX); "
                            "Ollama's default without it: " + OLLAMA, "none"),
}

# Reached, but which model answers is decided at run time, so they can't be in
# a fixed table: listed here so the omission is explicit.
DYNAMIC = {
    "openrouter": "a live-catalogue vision model when none of OPENROUTER_PREFERENCE is offered; "
                  "the catalogue reports each model's context_length",
    "oculiz_pro": "the cloud service's live catalogue (same data as OpenRouter's)",
    "ollama": "whichever local model is pulled; Query only, with num_ctx 8192 (see MODELS['ollama:*'])",
}

_OCULIZ_TEXT = ["claude-haiku-5.5", "llama-3.3-70b", "llama-4-scout", "gpt-oss-120b", "gpt-oss-20b", "qwen-3.8-27b", "qwen-coder-32b",
                "mistral-small-3.1", "granite-micro", "gemini-flash", "gemini-flash-lite",
                "google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free", "google/gemma-4-26b-a4b-it:free",
                "qwen/qwen3.7-flash", "openai/gpt-5-nano",
                "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/meta/llama-4-scout-17b-16e-instruct",
                "@cf/openai/gpt-oss-20b", "@cf/mistralai/mistral-small-3.1-24b-instruct"]
_OCULIZ_VISION = ["claude-haiku-5.5", "llama-4-scout", "qwen-3.8-27b", "mistral-small-3.1", "gemini-flash", "gemini-flash-lite",
                  "google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free", "google/gemma-4-26b-a4b-it:free",
                  "qwen/qwen3.7-flash", "openai/gpt-5-nano",
                  "@cf/meta/llama-4-scout-17b-16e-instruct", "@cf/qwen/qwen3.8-27b",
                  "@cf/mistralai/mistral-small-3.1-24b-instruct", "gemini-flash-latest", "gemini-flash-lite-latest"]
_YOURS = ["claude:claude-opus-5", "claude:claude-haiku-4-5-20251001", "gpt4o:gpt-4o", "gpt4o:gpt-4o-mini",
          "gemini:gemini-flash-latest", "gemini:gemini-flash-lite-latest", "gemini:gemini-pro-latest",
          "grok:grok-4.7", "grok:grok-4.6",
          "openrouter:anthropic/claude-haiku-5.5", "openrouter:openai/gpt-6-luna", "openrouter:google/gemini-3.8-flash",
          "openrouter:anthropic/claude-sonnet-5.5", "openrouter:google/gemini-3.7-flash"]

# Which models each profile's requests can reach.
#  query: no screenshot. Oculiz AI: any picker model (Auto's text pick, or the user's), then the worker's
#         text plan (free OpenRouter, Workers AI text, cheap paid). The user's own AIs: brain picks their
#         vision model (and its fast model when busy) for every turn.
#         A local Ollama model, with the num_ctx Query requests.
#  look / guide: always a screenshot; never Ollama (brain.resolve_screen). Oculiz AI: a vision picker model (non-vision picks are swapped by
#         ai_models.for_image), Gemini first on the worker, then its vision plan. Same own AIs.
REACHABLE: dict[str, list[str]] = {
    "query": [f"oculiz_ai:{m}" for m in _OCULIZ_TEXT] + _YOURS + ["ollama:*"],
    "look": [f"oculiz_ai:{m}" for m in _OCULIZ_VISION] + _YOURS,
    "guide": [f"oculiz_ai:{m}" for m in _OCULIZ_VISION] + _YOURS,
    # Part D: Answer is Look with an optional image: the worker's look route (vision with a screenshot, text without)
    "answer": [f"oculiz_ai:{m}" for m in dict.fromkeys([*_OCULIZ_VISION, *_OCULIZ_TEXT])] + _YOURS,
    # Phase 7: Files is text only (names, kinds, sizes, dates; capped file text). Never a
    # local Ollama: its 4,096-token window can't hold a folder listing.
    "files": [f"oculiz_ai:{m}" for m in _OCULIZ_TEXT] + _YOURS,
}


def lookup(tool: str, model: str) -> Model | None:
    return MODELS.get(f"{tool}:{model}") or MODELS.get(f"{tool}:*")


def smallest(profile: str) -> tuple[str, int]:
    """The reachable model with the smallest published window, and that window."""
    known = [(k, MODELS[k].window) for k in REACHABLE[profile] if MODELS[k].window]
    return min(known, key=lambda kv: kv[1])


def ceiling(profile: str) -> int:
    """Half the smallest published window among the models this profile can reach."""
    return smallest(profile)[1] // 2


def image_tokens(rule: str, w: int, h: int) -> int:
    """What one w x h screenshot costs under a model's image rule. Never zero
    for a model that can see (an unknown rule falls back to the default)."""
    w, h = max(1, int(w)), max(1, int(h))
    if rule == "none":
        return 0  # a text-only model: the screenshot is never sent to it
    if rule == "gemini":
        # Gemini 3/4 default: 1120 per image; earlier models: 258 per tile. The
        # "latest" aliases can move between generations, so take the larger.
        unit = max(1, math.floor(min(w, h) / 1.5))
        tiles = 1 if max(w, h) <= 384 else math.ceil(w / unit) * math.ceil(h / unit)
        return max(1120, 258 * tiles)
    if rule in ("anthropic", "anthropic_hires"):
        edge, cap = (2576, 4784) if rule == "anthropic_hires" else (1568, 1568)
        s = min(1.0, edge / max(w, h))
        tw, th = w * s, h * s
        n = math.ceil(tw / 28) * math.ceil(th / 28)
        if n > cap:
            s2 = math.sqrt(cap / n)
            n = min(cap, math.ceil(tw * s2 / 28) * math.ceil(th * s2 / 28))
        return n
    if rule.startswith("openai_tiles:"):
        _, base, per = rule.split(":")
        s = min(1.0, 2048 / max(w, h))
        tw, th = w * s, h * s
        s = min(1.0, 768 / min(tw, th))
        tw, th = tw * s, th * s
        return int(base) + int(per) * math.ceil(tw / 512) * math.ceil(th / 512)
    if rule.startswith("openai_patches:"):
        mult = float(rule.split(":")[1])
        return math.ceil(math.ceil(w / 32) * math.ceil(h / 32) * mult)  # no patch budget assumed: the larger count
    return math.ceil(DEFAULT_IMAGE_TOKENS * max(1.0, (w * h) / (1280 * 800)))


def image_cost(tool: str, model: str, w: int, h: int) -> int:
    m = lookup(tool, model)
    return image_tokens(m.image if m else "default", w, h)


def worst_image_cost(profile: str, w: int, h: int) -> tuple[str, int]:
    """The reachable model whose screenshot costs most, and that cost."""
    costs = [(k, image_tokens(MODELS[k].image, w, h)) for k in REACHABLE[profile]]
    return max(costs, key=lambda kv: kv[1])
