"""Model escalation (architecture item 3, 18 Dec): the cheap model plans first; after two misses in one task (a failed
action, a check that didn't hold, a control that isn't there) the rest is planned by a stronger one. On Oculiz AI that
is the worker's engine_hard route, asked for only once the server lists it; with the user's own keys, their best AI."""

from __future__ import annotations

import pytest

from backend import ai_models
from backend.companion import brain
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Lane
from backend.companion.engine import modes
from backend.companion.engine.loop import ESCALATE_AFTER, Engine
from backend.companion.engine.models import engine_kind
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests import test_worker_routing as wr
from tests.engine_fakes import DirectActor, RecHost

node = pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node isn't installed")


@node
def test_the_worker_routes_engine_hard_through_its_own_chain_with_the_engine_rules(tmp_path):
    r = wr.run(tmp_path, kind="engine_hard", env={"AI_MODELS_ENGINE_HARD_CHAIN": "gemini:gemini-flash-latest"})
    assert r["plan"] == ["gemini:gemini-flash-latest"] and r["answered"] == "gemini:gemini-flash-latest"
    r = wr.run(tmp_path, kind="engine_hard",
               env={"AI_MODELS_ENGINE_HARD_CHAIN": "cf:@cf/meta/llama,or:google/gemma:free,gemini:gemini-flash-latest"})
    assert r["plan"] == ["gemini:gemini-flash-latest"] and not any(c["via"] == "cf" for c in r["calls"])  # never free


def test_the_worker_lists_the_route_only_while_its_chain_is_set():
    src = (wr.ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    assert 'const kinds = env.AI_MODELS_ENGINE_HARD_CHAIN ? [ENGINE_HARD_KIND] : [];' in src
    assert "engine_hard: 1," in src
    from cloud import ai

    assert ai.WEIGHTS["engine_hard"] == 1.0


def test_the_app_asks_for_engine_hard_only_when_escalated_on_oculiz_ai_and_listed(monkeypatch):
    monkeypatch.setattr(ai_models, "refresh_status", lambda force=False: ai_models._status)
    monkeypatch.setitem(ai_models._status, "kinds", [])
    assert engine_kind("oculiz_ai", True) == brain.ENGINE      # an older server: never an unknown kind
    monkeypatch.setitem(ai_models._status, "kinds", ["engine_hard"])
    assert engine_kind("oculiz_ai", True) == brain.ENGINE_HARD
    assert engine_kind("oculiz_ai", False) == brain.ENGINE
    assert engine_kind("claude", True) == brain.ENGINE         # the user's own AI: its best model, same kind


async def test_escalated_auto_uses_the_users_strongest_ai_and_a_chosen_one_is_kept(monkeypatch):
    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)

    async def connected():
        return ["oculiz_ai", "gemini", "claude"]

    async def model_for(tool):
        return {"claude": "claude-opus-5-5", "gemini": "gemini-pro", "oculiz_ai": "oculiz-ai"}[tool]

    async def pick(skip=()):
        return "oculiz_ai", "oculiz-ai"

    monkeypatch.setattr(brain.registry, "connected_tools", connected)
    monkeypatch.setattr(brain, "_model_for", model_for)
    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "current_choice", lambda: "auto")
    assert await brain.for_screen() == ("oculiz_ai", "oculiz-ai")
    assert await brain.for_screen(strong=True) == ("claude", "claude-opus-5-5")
    monkeypatch.setattr(brain, "current_choice", lambda: "gemini")

    async def resolve_screen(choice):
        return "gemini", "gemini-pro"

    monkeypatch.setattr(brain, "resolve_screen", resolve_screen)
    assert await brain.for_screen(strong=True) == ("gemini", "gemini-pro")  # the user's pick stands


class Escalating(ScriptedPlanner):
    def __init__(self, replies):
        super().__init__(replies)
        self.strong_from = None

    def escalate(self):
        self.strong_from = len(self.requests)
        return True


async def test_a_miss_hands_the_rest_of_the_task_to_the_stronger_model():
    modes.set_consent(Mode.DRIVE, True)
    try:
        s = Screen("form", [FakeControl("textbox", "Name"), FakeControl("button", "Save")], data_text="Form",
                   title="Form", where="https://ex.test/")
        d = FakeDriver([s], lane=Lane.WEB)
        plan = Escalating(['click @9\n', 'click @8\n', 'click @2\ndone "Saved."\n'])
        res = await Engine(goal="save the form", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                           mode=Mode.DRIVE).run()
        assert ESCALATE_AFTER == 1 and plan.strong_from == 1  # after the first miss, before the second plan (22 Dec 2026)
        assert res.outcome == "done"
    finally:
        modes.set_consent(Mode.DRIVE, False)
