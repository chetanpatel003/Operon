"""Profiles, model context windows (K2) and the context budget (K1).

Offline. The fixture tests use the Replay fixture, which isolates the data
dir before anything runs."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from backend import ai_models
from backend import capability_registry as registry
from backend.companion import brain, context, context_windows, profiles, prompt
from companion_replay import Replay

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = {
    "finder": "how do I make a new folder here",
    "browser-form": "walk me through filling in this form",
    "system-settings": "walk me through switching to dark mode",
    "spreadsheet": "how do I add a chart to this spreadsheet",
    "dialog": "what does this button do",
}


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


# -- profiles -------------------------------------------------------------------
def test_three_profiles_with_their_six_settings():
    q, look, g = profiles.QUERY, profiles.LOOK, profiles.GUIDE
    assert q.looks_at_screen is False and look.looks_at_screen and g.looks_at_screen
    assert q.instructions == prompt.SYSTEM_BLIND and g.instructions == prompt.SYSTEM
    assert look.instructions == prompt.SYSTEM + prompt.LOOK_HINT  # F16: Look never starts a walkthrough
    assert q.model == "light" == look.model and g.model == "premium"
    for p in (q, look, g):
        assert p.tools and p.tiers and p.data.sends and p.data.to
    assert "screenshot" not in q.data.sends and "screenshot" in look.data.sends
    assert "click" in g.tools and "click" not in look.tools and "click" not in q.tools
    assert not (q.tools & profiles.MARKS)  # Query never draws


# -- K2: every model the router can reach is in the table -------------------------
def _model_of(entry: str) -> str:
    """One list entry as the worker reads it: a chain entry (AI_MODELS_*_CHAIN, "gemini:<model>" or "or:<model>",
    worker/src/index.js engineChain) is its model without the source; any other entry is the model itself."""
    src, sep, model = entry.partition(":")
    return model.strip() if sep and src.strip().lower() in ("gemini", "or") else entry


def _wrangler_models() -> set[str]:
    text = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    out: set[str] = set()
    for m in re.finditer(r'^AI_MODELS_\w+\s*=\s*"([^"]*)"', text, re.M):
        out.update(_model_of(x.strip()) for x in m.group(1).split(",") if x.strip())
    return out


def test_chain_entries_are_read_without_their_source():
    assert _model_of("or:anthropic/claude-haiku-5.5") == "anthropic/claude-haiku-5.5"
    assert _model_of("gemini:gemini-flash-lite-latest") == "gemini-flash-lite-latest"
    assert _model_of("google/gemma-4-31b-it:free") == "google/gemma-4-31b-it:free"  # a ":free" suffix is a model
    assert "anthropic/claude-haiku-5.5" in _wrangler_models()
    assert not any(m.startswith(("or:", "gemini:")) for m in _wrangler_models())


def _worker_routes() -> set[str]:
    """The worker's picker keys: AI_PICKER_MODELS in wrangler.toml (PR E2: no model in index.js)."""
    text = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    line = re.search(r'^AI_PICKER_MODELS\s*=\s*"([^"]*)"', text, re.M).group(1)
    return {e.split("=", 1)[0].strip() for e in line.split(";") if "=" in e}


def test_every_oculiz_ai_model_has_a_window_entry():
    table = context_windows.MODELS
    for key in set(ai_models.MODELS) | _worker_routes() | _wrangler_models():
        assert f"oculiz_ai:{key}" in table, f"add oculiz_ai:{key} to context_windows.MODELS"


def test_every_connected_provider_model_has_a_window_entry():
    table = context_windows.MODELS
    wanted = [f"openrouter:{m}" for m in brain.OPENROUTER_PREFERENCE]
    wanted += [f"gemini:{m}" for m in brain.GEMINI_LADDER]
    for tool in ("claude", "gpt4o", "grok"):
        info = registry.TOOL_REGISTRY[tool]
        wanted += [f"{tool}:{info['best_model']}", f"{tool}:{info['cheapest_model']}"]
    for key in wanted:
        assert key in table, f"add {key} to context_windows.MODELS"
    assert set(context_windows.DYNAMIC) >= {"openrouter", "oculiz_pro", "ollama"}


def test_every_entry_has_a_source_and_unknown_windows_say_so():
    for key, m in context_windows.MODELS.items():
        assert m.source, key
        if m.window is None:
            assert m.source.startswith("unpublished"), key
        else:
            assert m.window > 0, key


def test_ceilings_are_half_the_smallest_window():
    assert context_windows.smallest("query") == ("ollama:*", 8192)  # the num_ctx Query asks Ollama for
    assert profiles.QUERY.ceiling == 4096
    for name in ("look", "guide"):
        assert context_windows.smallest(name)[1] == 128000
        assert profiles.PROFILES[name].ceiling == 64000


def test_a_screenshot_never_costs_zero_for_a_model_that_can_see():
    for name in ("look", "guide"):
        for key in context_windows.REACHABLE[name]:
            assert context_windows.image_tokens(context_windows.MODELS[key].image, 1280, 832) > 0, key


def test_published_image_rules():
    t = context_windows.image_tokens
    assert t("anthropic", 1000, 1000) == 1296            # Anthropic's own table
    assert t("anthropic", 1920, 1080) <= 1568             # standard tier cap
    assert t("gemini", 300, 300) == 1120                  # Gemini 3/4 default per image
    assert t("gemini", 960, 540) == max(1120, 6 * 258)    # Google's 960x540 example: 6 tiles
    assert t("openai_tiles:85:170", 1280, 832) == 85 + 170 * 6
    assert t("default", 1280, 800) == context_windows.DEFAULT_IMAGE_TOKENS


# -- K1: every profile's prompt, on every fixture, fits for every reachable model --------
@pytest.mark.parametrize("name", list(FIXTURES))
@pytest.mark.parametrize("profile", ["query", "look", "guide"])
def test_every_profile_prompt_is_under_its_ceiling_for_every_model(replay, name, profile):
    snap = replay.fixture(name)
    question = FIXTURES[name]
    prof = profiles.PROFILES[profile]
    controls = replay.controls(snap, question)
    shot = snap.get("shot") or {}
    w, h = shot.get("w") or 1280, shot.get("h") or 832
    cur = (controls[0]["rect"][0] + 1, controls[0]["rect"][1] + 1) if controls else None
    history = [{"role": "user", "content": "an earlier question " * 40},
               {"role": "assistant", "content": "an earlier answer " * 60}] * 6
    task = context.Task(goal=question, facts=prompt.facts_lines(screen_shared=prof.looks_at_screen),
                        guide=prompt.guide_lines({"task": question, "plan": ["a", "b", "c"], "steps": ["a"],
                                                  "current": 2}, {"on_target": True}) if profile == "guide" else [],
                        hints=[prompt.GUIDE_HINT, prompt.ROUTE_HINT], entries=[("user", "a fact " * 50)])
    for key in context_windows.REACHABLE[profile]:
        tool, model = key.split(":", 1)
        screen = context.Screen(shot_w=w, shot_h=h, monitor_count=1, cursor=cur, controls=controls, query=question,
                                image_tokens=context_windows.image_cost(tool, model, w, h))
        built = context.build(prof, task=task, ask=question, turns=history, screen=screen,
                              data=[prompt.window_line(snap.get("window"))])
        s = built.sizes
        assert s["total"] <= s["ceiling"] == prof.ceiling, (key, s)
        assert s["system"] <= prof.caps.system, s
        for section in ("task", "turns", "screen", "data"):
            assert s[section] <= getattr(prof.caps, section), (section, s)
        if profile == "query":
            assert s["screen"] == 0 and s["image"] == 0 and "CONTROLS" not in built.prompt
        else:
            assert s["image"] > 0


# -- K1: trim order --------------------------------------------------------------
def _controls(n: int) -> list[dict]:
    return [{"id": i, "kind": "button", "name": f"Button number {i}", "rect": [10 * i, 10, 9, 9], "enabled": True}
            for i in range(1, n + 1)]


def _big(monkeypatch, ceiling: int):
    """Guide with roomy caps and a small ceiling, so the ceiling trims."""
    monkeypatch.setattr(context_windows, "ceiling", lambda name: ceiling)
    return replace(profiles.GUIDE, caps=profiles.Caps(system=10 ** 6, task=10 ** 6, turns=10 ** 6, screen=10 ** 6,
                                                      data=10 ** 6))


def _inputs():
    task = context.Task(goal="file my taxes", guide=['GUIDING: the task is "file my taxes".'],
                        facts=["Local time: now."], entries=[("user", "fact " * 200), ("skill", "skill " * 200)])
    turns = [{"role": "user", "content": f"old question {i} " * 30} for i in range(6)]
    screen = context.Screen(shot_w=1280, shot_h=800, monitor_count=1, cursor=(35, 14), controls=_controls(80),
                            query="taxes", image_tokens=1000)
    return task, turns, screen, ["page text " * 400]


def test_over_the_ceiling_trims_data_then_controls_then_turns_then_task(monkeypatch):
    task, turns, screen, data = _inputs()
    full = context.build(_big(monkeypatch, 10 ** 6), task=task, ask="go", turns=turns, screen=screen, data=data)
    assert full.trimmed == []
    s = full.sizes
    order = []
    for drop in ("data", "screen", "turns"):
        order.append(drop)
        # A ceiling just below what's left once the earlier sections are gone forces exactly the next trim.
        left = s["total"] - sum(s[x] for x in order[:-1])
        b = context.build(_big(monkeypatch, left - 1), task=task, ask="go", turns=turns, screen=screen, data=data)
        expect = [{"screen": "controls"}.get(x, x) for x in order]
        assert b.trimmed == expect, (drop, b.trimmed)


def test_the_goal_and_the_control_under_the_pointer_always_stay(monkeypatch):
    task, turns, screen, data = _inputs()
    b = context.build(_big(monkeypatch, 1), task=task, ask="go", turns=turns, screen=screen, data=data)
    assert b.trimmed == ["data", "controls", "turns", "task"]
    assert 'GUIDING: the task is "file my taxes".' in b.prompt and b.prompt.endswith("User: go")
    assert [c["id"] for c in b.controls_kept] == [3]  # (35, 14) is on button 3
    assert prompt.UNDER_POINTER in b.prompt
    assert "page text" not in b.prompt and len(b.messages) == 1


def test_data_is_fenced_and_cut_to_its_cap(monkeypatch):
    monkeypatch.setattr(context_windows, "ceiling", lambda name: 10 ** 6)
    prof = replace(profiles.LOOK, caps=replace(profiles.LOOK.caps, data=60))
    b = context.build(prof, task=context.Task(goal="q"), ask="q", data=["x" * 5000])
    assert b.trimmed == ["data"] and b.sizes["data"] <= 60
    assert prompt.DATA_FENCE_OPEN in b.prompt and prompt.DATA_FENCE_CLOSE in b.prompt and "[cut]" in b.prompt


def test_history_never_carries_screenshots():
    turns = [{"role": "user", "content": [{"type": "text", "text": "what is this"},
                                          {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}]},
             {"role": "assistant", "content": "a chart"}]
    b = context.build(profiles.LOOK, task=context.Task(goal="q"), ask="q", turns=turns)
    assert b.messages[0] == {"role": "user", "content": "what is this"}
    assert "base64" not in str(b.messages)


def test_a_helper_gets_only_its_slice():
    task = context.Task(goal="book a table", guide=["GUIDING: the task is ..."], facts=["Local time: now."],
                        hints=["a hint"], entries=[("screen", "the restaurant is open until 10")])
    screen = context.Screen(shot_w=1280, shot_h=800, monitor_count=1, cursor=None, controls=_controls(3))
    b = context.build(profiles.LOOK, task=task, ask="is it open?", turns=[{"role": "user", "content": "hi"}],
                      screen=screen, helper=True)
    assert len(b.messages) == 1 and "CONTROLS" not in b.prompt and b.sizes["image"] == 0
    assert "the restaurant is open until 10" in b.prompt
    for gone in ("GUIDING", "Local time", "a hint"):
        assert gone not in b.prompt
