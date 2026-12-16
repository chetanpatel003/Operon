"""T3: the engine's models. The worker's `engine` and `engine_quick` routes (paid, zero data retention, never a free
model, never Workers AI, never a model the app picks, a daily cap per account, checked in preflight's one round trip
before any model), and the app side (brain kinds, BrainPlanner, the decision call, v1 is Oculiz AI only). Offline:
the worker runs in node with fetch and D1 stubbed; no model is called."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from tests import test_worker_preflight as pf
from tests import test_worker_routing as wr

node = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")

LITE, FLASH, OR_LITE, OR_FLASH = wr.LITE, wr.FLASH, wr.OR_LITE, wr.OR_FLASH


# -- routes -------------------------------------------------------------------------------------------------------------

@node
@pytest.mark.parametrize("image", [True, False])
def test_the_engine_planner_goes_gemini_then_paid_zero_retention_then_busy(tmp_path, image):
    r = wr.run(tmp_path, kind="engine", image=image)
    assert r["plan"] == [LITE, FLASH, OR_LITE, OR_FLASH] and r["answered"] == LITE
    r = wr.run(tmp_path, kind="engine", image=image, fail=["gemini"])
    assert r["answered"] == OR_LITE and r["calls"][-1]["provider"] == {"zdr": True, "data_collection": "deny"}
    r = wr.run(tmp_path, kind="engine", image=image, fail=["gemini", "or"])
    assert r["error"]["code"] == "busy" and not any(c["via"] == "cf" for c in r["calls"])


@node
def test_engine_decisions_use_their_own_list(tmp_path):
    r = wr.run(tmp_path, kind="engine_quick")
    assert r["plan"] == [LITE, OR_LITE] and r["answered"] == LITE


@node
@pytest.mark.parametrize("kind", ["engine", "engine_quick"])
def test_the_engine_never_reaches_a_free_model_or_workers_ai_even_when_handed_one(tmp_path, kind):
    for plan in ([{"model": "google/gemma-4-31b-it:free", "via": "or", "paid": False}],
                 [{"model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "via": "cf", "paid": False}],
                 [{"model": "qwen/qwen3.7-flash", "via": "or", "paid": True}]):  # paid but not zero-retention
        r = wr.run(tmp_path, kind=kind, image=True, plan=plan)
        assert "answered" not in r and r["calls"] == []


@node
@pytest.mark.parametrize("kind", ["engine", "engine_quick"])
def test_a_picked_model_never_jumps_the_engine_route(tmp_path, kind):
    llama = {"via": "cf", "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "mult": 1}
    gem = {"via": "gemini", "model": "gemini-flash-latest", "mult": 2}
    for wanted in (llama, gem):
        r = wr.run(tmp_path, kind=kind, wanted=wanted)
        assert r["plan"][0] == LITE


@node
def test_an_empty_engine_list_is_busy_never_a_built_in_model(tmp_path):
    r = wr.run(tmp_path, kind="engine", env={"AI_MODELS_GEMINI_ENGINE": "", "AI_MODELS_OR_ENGINE": ""})
    assert r["plan"] == [] or r["error"]["code"] == "busy"


@node
def test_users_never_reach_openrouter_for_the_engine_without_the_switch(tmp_path):
    assert wr.run(tmp_path, kind="engine", image=True, toml_users=True)["plan"] == [LITE, FLASH]


def test_every_engine_model_in_wrangler_is_paid():
    toml = (wr.ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    import re

    lists = dict(re.findall(r'^(AI_MODELS_(?:GEMINI|OR)_ENGINE(?:_QUICK)?)\s*=\s*"([^"]*)"', toml, re.M))
    assert set(lists) == {"AI_MODELS_GEMINI_ENGINE", "AI_MODELS_OR_ENGINE", "AI_MODELS_GEMINI_ENGINE_QUICK",
                          "AI_MODELS_OR_ENGINE_QUICK"}
    for name, v in lists.items():
        for m in filter(None, (x.strip() for x in v.split(","))):
            assert not m.endswith(":free") and not m.startswith("@cf/") and not m.startswith("openrouter/free"), m
    assert re.search(r'^ENGINE_PER_ACCOUNT_PER_DAY\s*=\s*"[1-9]\d*"', toml, re.M)


# -- the daily cap, in preflight's one round trip ----------------------------------------------------------------------

CAP_HARNESS = pf.HARNESS.replace(
    '    if (sql.includes("FROM global_usage")) return [];',
    '    if (sql.includes("FROM global_usage")) return [];\n'
    '    if (sql.includes("FROM usage") && sql.includes("kind IN")) return [{ kind: "engine", count: sc.engineUsed || 0 }];')


def cap_run(tmp_path, **sc) -> dict:
    h = tmp_path / "cap.js"
    h.write_text(CAP_HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(pf.ROOT / "worker" / "src" / "index.js"),
                          str(pf.ROOT / "worker" / "wrangler.toml"), json.dumps(sc)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


@node
@pytest.mark.parametrize("kind", ["engine", "engine_quick"])
def test_an_engine_call_under_the_cap_is_one_round_trip_then_gemini(tmp_path, kind):
    r = cap_run(tmp_path, token="good-token", kind=kind, engineUsed=10)
    assert r["status"] == 200 and r["models"] == ["model:gemini"] and r["reads_before_model"] == 1


@node
@pytest.mark.parametrize("kind", ["engine", "engine_quick"])
def test_no_engine_call_over_the_daily_cap_reaches_a_model(tmp_path, kind):
    r = cap_run(tmp_path, token="good-token", kind=kind, engineUsed=400)
    assert r["status"] == 429 and r["code"] == "engine_limit" and r["models"] == []


@node
def test_other_kinds_ignore_the_engine_counter(tmp_path):
    r = cap_run(tmp_path, token="good-token", kind="intent", engineUsed=10_000)
    assert r["status"] == 200 and r["models"] == ["model:gemini"]


def test_prices_and_the_cloud_mirror():
    src = (wr.ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    assert "engine: 1, engine_quick: 0.2" in src
    from cloud import ai

    assert ai.WEIGHTS["engine"] == 1.0 and ai.WEIGHTS["engine_quick"] == 0.2


# -- the app side -------------------------------------------------------------------------------------------------------

def test_brain_sends_the_engine_kinds_and_gives_the_planner_its_own_first_word_limit():
    from backend.companion import brain

    assert brain.ENGINE == "engine" and brain.ENGINE_QUICK == "engine_quick"
    assert brain.ENGINE_FIRST_TOKEN_S[brain.ENGINE] >= brain.FIRST_TOKEN_TIMEOUT_S
    assert brain.TURN_KINDS == ("guide", "look", "query", "files")  # the profiles' turns are unchanged


class _Client:
    kind = ""

    def __init__(self, chunks):
        self.chunks, self.seen = chunks, []

    async def complete(self, model, messages, system, images_b64=None, **kw):
        self.seen.append({"kind": self.kind, "images": images_b64, "system": system, "messages": messages})
        for c in self.chunks:
            yield c


async def test_brain_planner_streams_with_kind_engine_and_sends_the_frame_only_when_given(monkeypatch):
    from backend.companion import brain
    from backend.companion.autopilot.types import Lane, Observation, Screenshot
    from backend.companion.engine.models import BrainPlanner
    from backend.companion.engine.planner import PlanRequest

    client = _Client(['step "Look"\n', "scroll down\n"])

    async def pick(skip=()):
        return "oculiz_ai", ""

    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "get_client", lambda tool: client)
    obs = Observation(lane=Lane.DESKTOP, controls=(), where="Notes")
    out = "".join([c async for c in BrainPlanner().stream(PlanRequest(goal="g", observation=obs))])
    assert out == 'step "Look"\nscroll down\n' and client.seen[0]["kind"] == "engine"
    assert client.seen[0]["images"] is None
    shot = Screenshot("aGk=", (10, 10), (0.0, 0.0), 1.0)
    _ = [c async for c in BrainPlanner().stream(PlanRequest(goal="g", observation=obs, image=shot))]
    assert client.seen[1]["images"] == ["aGk="]


async def test_quick_decision_call_uses_kind_engine_quick(monkeypatch):
    from backend.companion import brain
    from backend.companion.engine import quick
    from backend.companion.engine.models import make_quick

    client = _Client(['{"answer": 0.9}'])

    async def pick(skip=()):
        return "oculiz_ai", ""

    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "get_client", lambda tool: client)
    a = await quick.ask(make_quick(), quick.RISK, "ACTION: click button \"Send\"")
    assert a.value == pytest.approx(0.9) and a.source == "model" and client.seen[0]["kind"] == "engine_quick"


async def test_a_planner_that_cannot_reach_a_model_is_a_planner_error(monkeypatch):
    from backend.companion import brain
    from backend.companion.autopilot.types import Lane, Observation
    from backend.companion.engine.models import BrainPlanner
    from backend.companion.engine.planner import PlannerError, PlanRequest

    async def pick(skip=()):
        raise brain.NoModel("no AI")

    monkeypatch.setattr(brain, "pick", pick)
    with pytest.raises(PlannerError):
        _ = [c async for c in BrainPlanner().stream(PlanRequest(goal="g", observation=Observation(
            lane=Lane.DESKTOP, controls=())))]


def test_v1_reads_no_own_key_for_the_engine(monkeypatch):
    """Bring-your-own key stays behind the edition gate: v1 ships OWN_AI_KEYS = False, and then no provider key is
    read (config.get_key is None) and only Oculiz AI is connected. The engine names no key itself."""
    from backend import config, edition

    ed = (wr.ROOT / "backend" / "edition.py").read_text(encoding="utf-8")
    assert "\nOWN_AI_KEYS = False\n" in ed
    monkeypatch.setattr(edition, "OWN_AI_KEYS", False)
    assert config.get_key("openai") is None
    src = (wr.ROOT / "backend" / "companion" / "engine" / "models.py").read_text(encoding="utf-8")
    assert "get_key" not in src.split('"""', 2)[2] and "keyring" not in src
