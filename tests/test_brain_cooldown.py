"""Companion model choice: skip models that are out of quota, never use tiny local models."""

import time

from backend.companion import brain


def test_daily_quota_is_remembered_for_hours():
    brain._cooldown.clear()
    e = RuntimeError("gemini error: 429 You exceeded your current quota ... Generate content requests per day "
                     "limit exceeded on Free Tier. Please retry in 11h38m17.57s.")
    brain.note_busy("gemini", "gemini-pro-latest", e)
    left = brain._cooldown[("gemini", "gemini-pro-latest")] - time.time()
    assert 11 * 3600 < left < 12 * 3600
    assert not brain._usable("gemini", "gemini-pro-latest")
    assert brain._usable("gemini", "gemini-flash-latest")


def test_overload_waits_longer_each_time_and_resets_on_success():
    brain._cooldown.clear()
    brain._strikes.clear()
    busy = RuntimeError("503 This model is currently experiencing high demand.")
    brain.note_busy("gemini", "gemini-flash-latest", busy)
    first = brain._cooldown[("gemini", "gemini-flash-latest")] - time.time()
    assert 100 < first <= 121  # two minutes, not every question
    brain.note_busy("gemini", "gemini-flash-latest", busy)
    assert brain._cooldown[("gemini", "gemini-flash-latest")] - time.time() > 500
    brain.note_ok("gemini", "gemini-flash-latest")
    brain.note_busy("gemini", "gemini-flash-latest", busy)
    assert brain._cooldown[("gemini", "gemini-flash-latest")] - time.time() <= 121


def test_weak_local_models_never_used():
    assert not brain._usable("ollama", "moondream:latest")
    assert brain._usable("ollama", "qwen2.5vl:7b")
    assert brain.TOOL_PREFERENCE.index("oculiz_ai") < brain.TOOL_PREFERENCE.index("ollama")


def test_natural_voice_phrases_start_short():
    from backend.voice import natural

    p = natural.phrases("Virat Kohli is an Indian cricketer, widely seen as one of the best batters of his generation. Want more?")
    assert len(p[0].split()) <= 6
    assert " ".join(p).replace("  ", " ").startswith("Virat Kohli")
    assert natural.phrases("") == []


def test_hung_model_skipped_for_ten_minutes():
    brain._cooldown.clear()
    brain._strikes.clear()
    brain.note_busy("gemini", "gemini-flash-latest", brain.ModelTimeout("gemini took too long to answer (503 timeout)."))
    left = brain._cooldown[("gemini", "gemini-flash-latest")] - time.time()
    assert 590 < left <= 600
    assert brain.FIRST_TOKEN_TIMEOUT_S <= 15
