"""R8.4: the eval's OpenRouter candidates. Bake-off (Autopilot Decide): haiku-5.5, luna, terra beside the Gemini pins;
Files eval: --files-model takes the OpenRouter ids. Each candidate's credits per call is the worker's PINNED_MULT, and
each pin is in the worker's pinnable list. Offline: the probe goes through a stub sender, no network."""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import files_terminal_eval as fte  # noqa: E402
from ui_executor_eval import bakeoff, netguard  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WORKER = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
TOML = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")


def worker_mult() -> dict:
    """The worker's PINNED_MULT, from AI_MODEL_MULT in wrangler.toml (PR E2: no model in index.js)."""
    line = re.search(r'^AI_MODEL_MULT\s*=\s*"([^"]*)"', TOML, re.M).group(1)
    return {k.strip(): float(v) for k, v in (p.split("=", 1) for p in line.split(",") if "=" in p)}


def toml_list(name: str) -> list[str]:
    return re.search(rf'^{name}\s*=\s*"([^"]*)"', TOML, re.M).group(1).split(",")


NEW = {"haiku-5.5": "anthropic/claude-haiku-5.5", "luna": "openai/gpt-6-luna", "terra": "openai/gpt-6.1-terra"}


def test_the_bakeoff_has_the_openrouter_candidates():
    by = {c.key: c for c in bakeoff.CANDIDATES}
    for key, mid in NEW.items():
        c = by[key]
        assert c.pin == mid and c.model_id == mid and not c.assumed
        assert bakeoff.eval_headers(c) == {"x-oculiz-autopilot-model": mid}  # no thinking header: Gemini's only


def test_every_candidate_is_priced_as_the_worker_bills_it_and_pinnable():
    mult, pinnable = worker_mult(), toml_list("AI_MODELS_AUTOPILOT_PINNABLE")
    for c in bakeoff.CANDIDATES:
        assert c.pin in pinnable and c.credits_per_call == mult[c.pin], c.key


def test_the_files_eval_prices_match_the_worker_and_the_list():
    mult, pinnable = worker_mult(), toml_list("AI_MODELS_FILES_PINNABLE")
    assert set(fte.FILES_PIN_CREDITS) == set(pinnable)
    assert all(fte.FILES_PIN_CREDITS[m] == mult[m] for m in pinnable)


@pytest.mark.parametrize("model,per", [("openai/gpt-6.2-sol", 7.0), ("openai/gpt-6-luna", 1.0),
                                       ("anthropic/claude-haiku-5.5", 1.0), ("", 1.0)])
def test_the_files_estimate_uses_the_pinned_models_price(capsys, model, per):
    assert fte.main(["--estimate", *(["--files-model", model] if model else [])]) == 0
    est = json.loads(capsys.readouterr().out)
    assert est["credits_per_call"] == per and est["credits_expected"] == round(est["calls_expected"] * per, 1)


def test_a_files_model_with_no_price_is_refused_before_anything(capsys):
    assert fte.main(["--estimate", "--files-model", "openai/gpt-unpriced"]) == 2
    assert "no price" in capsys.readouterr().err


def test_the_files_eval_expects_the_key_the_worker_names_the_model_by():
    assert fte.model_key("openai/gpt-6-luna") == "openai/gpt-6-luna"
    assert fte.model_key("gemini-flash-lite-latest") == "gemini-flash-lite"
    assert fte.model_key("gemini-3.8-flash") == "gemini-3.8-flash"


@pytest.mark.parametrize("key", list(NEW))
def test_the_probe_works_for_each_openrouter_candidate(monkeypatch, capsys, key):
    blocked = netguard.install(monkeypatch)
    cand = next(c for c in bakeoff.CANDIDATES if c.key == key)
    sent = []

    def factory(c):
        async def send(system, prompt):
            sent.append(c.pin)
            ref = re.search(r'@(\d+) \w+ "Name"', prompt).group(1)
            return bakeoff.Reply(f'type @{ref} "Asha Rao"', c.model_id, c.credits_per_call)
        return send

    monkeypatch.setattr(bakeoff, "SENDER_FACTORY", factory)
    assert asyncio.run(bakeoff.probe(cand)) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["pinned_model_answered"] and out["parsed"] and sent == [cand.pin] and blocked == []


def test_the_probe_fails_when_another_model_answered(monkeypatch, capsys):
    netguard.install(monkeypatch)
    cand = next(c for c in bakeoff.CANDIDATES if c.key == "luna")

    def factory(c):
        async def send(system, prompt):
            return bakeoff.Reply('done "x"', "gemini-flash-lite", 1.0)
        return send

    monkeypatch.setattr(bakeoff, "SENDER_FACTORY", factory)
    assert asyncio.run(bakeoff.probe(cand)) == 1


def test_the_estimate_lists_every_candidate_at_its_price(capsys):
    assert bakeoff.main(["--estimate"]) == 0
    est = json.loads(capsys.readouterr().out)
    by = {c.key: c for c in bakeoff.CANDIDATES}
    for k, m in est["models"].items():
        assert m["credits"] == round(m["calls"] * by[k].credits_per_call, 1)
