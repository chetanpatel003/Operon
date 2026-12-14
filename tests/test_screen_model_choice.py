"""Phase 6, item 1 (F47): which model a screen turn names on Oculiz AI.

When the worker has a Gemini model on, a screen turn from the app never
names Llama: the companion sends a Gemini key, and with no Gemini on it
sends "oculiz-ai" so the worker's own plan decides. The app and the worker
call Gemini only through Google's "-latest" aliases, so no retired version
id can be left behind. Offline."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import guide_eval as ge
from backend import ai_models
from eval.world import load_tasks

ROOT = Path(__file__).resolve().parents[1]
LLAMA = {k for k in ai_models.MODELS if k.startswith("llama")}


def _status(gemini_on: set[str]) -> dict:
    out = {k: {"ok": True} for k in ai_models.MODELS}
    for k in ("gemini-flash", "gemini-flash-lite"):
        out[k] = {"ok": True} if k in gemini_on else {"ok": False, "why": "off"}
    return out


def _companion_model(monkeypatch, tmp_path, gemini_on) -> str:
    """The model key one companion screen turn sends to Oculiz AI."""
    from backend.companion import brain

    monkeypatch.setattr(ai_models, "refresh_status", lambda force=False: ai_models._status)
    monkeypatch.setitem(ai_models._status, "status", _status(gemini_on))
    sent = []

    async def resolve(choice="auto"):
        return "oculiz_ai", "oculiz-ai"

    async def stream(tool, model, system, messages, image_b64, meter=None, kind=""):
        sent.append(model)
        yield 'say("Here.")\n'

    monkeypatch.setattr(brain, "resolve", resolve)
    monkeypatch.setattr(brain, "stream", stream)
    task = next(t for t in load_tasks() if t["id"] == "ss-dark")
    sim = ge.Sim(task, "live", monkeypatch, tmp_path, 0.0, False, only="oculiz_ai")
    sim.turn(task["words"])
    assert sent, "no model call"
    return sent[0]


@pytest.mark.parametrize("gemini_on,want", [
    ({"gemini-flash", "gemini-flash-lite"}, "gemini-flash"),  # guiding: the stronger screen reader
    ({"gemini-flash-lite"}, "gemini-flash-lite"),
    (set(), "oculiz-ai"),                                      # no Gemini: the worker's plan decides
])
def test_a_companion_screen_turn_never_names_llama(monkeypatch, tmp_path, gemini_on, want):
    model = _companion_model(monkeypatch, tmp_path, gemini_on)
    assert model == want and model not in LLAMA


@pytest.mark.parametrize("gemini_on", [{"gemini-flash"}, {"gemini-flash-lite"}, {"gemini-flash", "gemini-flash-lite"}])
def test_the_chat_windows_image_pick_names_gemini_while_one_is_on(monkeypatch, gemini_on):
    monkeypatch.setitem(ai_models._status, "status", _status(gemini_on))
    assert ai_models.auto_pick("what's on my screen", has_image=True)[0] in gemini_on
    for picked in ("llama-3.3-70b", "gpt-oss-20b", "qwen-coder-32b"):  # text models the user picked
        assert ai_models.for_image(picked) in gemini_on


def _gemini_ids(text: str) -> set[str]:
    return set(re.findall(r"\bgemini-[a-z0-9.\-]*[a-z0-9]", text))


def test_the_app_and_the_worker_call_gemini_only_by_current_aliases():
    """Direct Gemini calls (not OpenRouter's google/... ids, not picker keys)."""
    from backend.companion import brain
    from backend import capability_registry as registry

    app = set(brain.GEMINI_LADDER) | set(registry.TOOL_REGISTRY["gemini"]["models"])
    worker = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    # PR E2: the picker's Gemini models are in wrangler.toml (AI_PICKER_MODELS), and index.js names no model at all
    routes = set(re.findall(r'=gemini\|([^|;"]+)\|', toml))
    lists = {m.strip() for line in toml.splitlines() if line.startswith("AI_MODELS_GEMINI")
             for m in line.split("=", 1)[1].split("#")[0].strip().strip('"').split(",")}
    for ids in (app, routes, lists):
        assert ids and all(i.endswith("-latest") for i in ids), ids
    assert not re.findall(r'"gemini-[^"]+"', worker)
