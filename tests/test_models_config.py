"""PR E2 (Chetan, 15 Dec 2026: "do not hardcode the model in any LLM call, make them configurable"): no model id is
written in a call path. The app's live in backend/model_config.py (an override file in the data folder changes them);
the worker's in worker/wrangler.toml (AI_MODELS_*, AI_PICKER_MODELS, AI_MODEL_MULT, AI_MODEL_IMAGE)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend import model_config

ROOT = Path(__file__).resolve().parents[1]
MODEL_ID = re.compile(r"""["'](?:google/|gemini-[0-9a-z.]|@cf/|openai/|anthropic/|meta-llama/|nvidia/|mistralai/|"""
                      r"""deepseek-|qwen/|claude-[0-9a-z]|gpt-[0-9a-z]|mistral-|grok-)[^"']*["']""")
# The call paths that pick a model. Catalogues (context windows, prices, the own-key provider registry) describe
# models; they don't choose one for a call.
CALL_PATHS = ["backend/companion/brain.py", "backend/agents/jobs.py", "backend/router.py", "backend/companion/loop.py",
              "backend/companion/speech.py"]


def _code_lines(path: Path):
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        s = line.strip()
        if s.startswith(("#", "*", "//", "/*")) or s.startswith(('"""', "'''")):
            continue
        yield n, line


@pytest.mark.parametrize("path", CALL_PATHS + ["worker/src/index.js"])
def test_no_model_id_is_written_in_a_call_path(path):
    hits = [f"{path}:{n}: {line.strip()}" for n, line in _code_lines(ROOT / path) if MODEL_ID.search(line)]
    assert hits == [], "a model id in code (put it in backend/model_config.py or worker/wrangler.toml):\n" + "\n".join(hits)


def test_every_worker_model_var_the_code_reads_is_set_in_wrangler_toml():
    js = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    used = set(re.findall(r"env\.(AI_MODELS?_[A-Z_]+|AI_PICKER_MODELS)", js))
    # optional: each falls back to another var (the route's general list), never to a model in code
    optional = {"AI_MODELS_GEMINI_JOB", "AI_MODELS_OR_JOB", "AI_MODELS_GEMINI_INTENT", "AI_MODELS_OR_INTENT",
                "AI_MODELS_OR_FILES", "AI_MODELS_OR_PLAY", "AI_MODELS_CF_TEXT", "AI_MODELS_CF_VISION",
                "AI_MODELS_ENGINE_HARD_CHAIN", "AI_MODELS_LIVE"}  # E8: may be empty (live talk then answers busy)
    missing = {v for v in used - optional if not re.search(rf'^{v}\s*=\s*"[^"]+"', toml, re.M)}
    assert missing == set(), missing


def test_the_picker_and_prices_parse_from_wrangler_toml():
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    picker = re.search(r'^AI_PICKER_MODELS\s*=\s*"([^"]*)"', toml, re.M).group(1)
    entries = [e for e in picker.split(";") if e.strip()]
    pat = re.compile(r"^([\w.-]+)=(cf|gemini|or)\|([^|]+)\|([\d.]+)(\|vision)?$")
    assert entries and all(pat.match(e.strip()) for e in entries), entries
    mult = re.search(r'^AI_MODEL_MULT\s*=\s*"([^"]*)"', toml, re.M).group(1)
    assert all(re.match(r"^[^=\s]+=[\d.]+$", p.strip()) for p in mult.split(","))


def test_a_models_json_in_the_data_folder_overrides_and_bad_entries_are_ignored(tmp_path, monkeypatch):
    from backend import paths

    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)  # this test's own folder (conftest's stays set)
    (tmp_path / "models.json").write_text(json.dumps({
        "jobs_openai": "gpt-9-nano", "router_defaults": {"gemini": "gemini-zeta-latest"},
        "companion_gemini": "not a list", "no_such_key": ["x"]}), encoding="utf-8")
    try:
        cfg = model_config.load(force=True)
        assert cfg["jobs_openai"] == "gpt-9-nano"
        assert cfg["router_defaults"]["gemini"] == "gemini-zeta-latest"
        assert cfg["router_defaults"]["claude"] == model_config.DEFAULTS["router_defaults"]["claude"]  # merged
        assert cfg["companion_gemini"] == model_config.DEFAULTS["companion_gemini"]  # wrong shape: the shipped value
        assert "no_such_key" not in cfg
    finally:
        monkeypatch.undo()
        model_config.load(force=True)


def test_a_broken_models_json_falls_back_to_the_shipped_models(tmp_path, monkeypatch):
    from backend import paths

    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)
    (tmp_path / "models.json").write_text("{ not json", encoding="utf-8")
    try:
        assert model_config.load(force=True) == model_config.DEFAULTS
    finally:
        monkeypatch.undo()
        model_config.load(force=True)


def test_get_returns_a_copy_and_an_unknown_key_fails_loudly():
    a = model_config.get("companion_openrouter")
    a.append("x")
    assert "x" not in model_config.get("companion_openrouter")
    with pytest.raises(KeyError):
        model_config.get("companion_openroutr")
