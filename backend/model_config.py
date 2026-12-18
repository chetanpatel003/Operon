"""PR E2 (Chetan, 15 Dec 2026: "do not hardcode the model in any LLM call, make them configurable"): the one place the
app's model choices live.

Every call path that picks a model by name (the companion's own-key ladders, jobs, the own-key router's defaults, the
screen turn's picker keys, text-to-speech) reads it here with `get(key)`. DEFAULTS are the shipped values; a
`models.json` in the app's data folder overrides any key (a partial file is fine), read when the app starts. Change a
model there and restart Oculiz: no code change, no build.

v1 (Oculiz AI only) sends every call to the worker, which picks the model from its own config (worker/wrangler.toml:
AI_MODELS_*, AI_PICKER_MODELS, AI_MODEL_MULT, AI_MODEL_IMAGE); the keys below matter for the own-key paths and the
picker keys the app asks the worker for."""

from __future__ import annotations

import copy
import json
import logging

log = logging.getLogger("oculiz.model_config")

DEFAULTS: dict = {
    # The companion with the user's own OpenRouter key: fast vision models good at UI grounding, best first.
    "companion_openrouter": ["anthropic/claude-haiku-5.5", "openai/gpt-6-luna", "google/gemini-3.8-flash",
                             "anthropic/claude-sonnet-5.5", "google/gemini-3.7-flash"],
    # The companion with the user's own Gemini key, in the order tried.
    "companion_gemini": ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest"],
    # Oculiz AI picker keys (the worker's AI_PICKER_MODELS) for a screen turn: guiding, then a question.
    "screen_guide_picks": ["gemini-flash", "gemini-flash-lite"],
    # The user's direction, 18 Dec 2026: real work (a document, a sheet with pivots, a deck, code) is written by
    # Oculiz AI's strongest model, never the quick one that does file chores.
    "work_picks": ["gemini-flash", "gpt-oss-120b"],
    "screen_question_picks": ["gemini-flash-lite", "gemini-flash"],
    # Background jobs with the user's own keys: tool-using models, best first (OpenRouter ids); OpenAI direct.
    "jobs_openrouter": ["openai/gpt-6-luna", "anthropic/claude-haiku-5.5", "google/gemini-3.8-flash",
                        "anthropic/claude-sonnet-5.5"],
    "jobs_openai": "gpt-4o-mini",
    # The user's direction, 18 Dec 2026: with their own key, jobs run on it (Claude through the Anthropic SDK,
    # Gemini through Google's OpenAI-compatible endpoint, which runs tools).
    "jobs_anthropic": "claude-opus-5-5",
    "jobs_gemini": "gemini-flash-latest",
    "jobs_web_search_openrouter": "openai/gpt-6-luna",
    # Web search on the user's other own keys (jobs.search): each provider's own search.
    "jobs_web_search_openai": "gpt-5-mini",
    "jobs_web_search_anthropic": "claude-opus-5-5",
    "jobs_web_search_gemini": "gemini-flash-lite-latest",
    "jobs_web_search_perplexity": "sonar",
    # The own-key router's classifier model per provider (the cheapest capable one).
    "router_defaults": {"claude": "claude-haiku-4-5-20251001", "gpt4o": "gpt-4o-mini", "gemini": "gemini-flash-latest",
                        "mistral": "mistral-small-latest", "deepseek": "deepseek-chat"},
    # OpenAI text-to-speech (the user's own OpenAI key).
    "tts_openai": "gpt-4o-mini-tts",
}

_loaded: dict | None = None


def _override() -> dict:
    try:
        from .paths import data_dir

        p = data_dir() / "models.json"
        if not p.exists():
            return {}
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        log.warning("models.json in the data folder couldn't be read; using the shipped models")
        return {}


def _valid(key: str, value) -> bool:
    """An override must have the shipped value's shape (a list of names, a name, or a name per provider)."""
    want = DEFAULTS[key]
    if isinstance(want, list):
        return isinstance(value, list) and bool(value) and all(isinstance(x, str) and x.strip() for x in value)
    if isinstance(want, dict):
        return isinstance(value, dict) and all(isinstance(v, str) and v.strip() for v in value.values())
    return isinstance(value, str) and bool(value.strip())


def load(force: bool = False) -> dict:
    global _loaded
    if _loaded is None or force:
        out = copy.deepcopy(DEFAULTS)
        for k, v in _override().items():
            if k in DEFAULTS and _valid(k, v):
                out[k] = {**out[k], **v} if isinstance(out[k], dict) else v
            else:
                log.warning("models.json: ignored %r (unknown key or wrong shape)", k)
        _loaded = out
    return _loaded


def get(key: str):
    """A copy of one setting (KeyError for a key that doesn't exist: a typo in code fails loudly)."""
    return copy.deepcopy(load()[key])
