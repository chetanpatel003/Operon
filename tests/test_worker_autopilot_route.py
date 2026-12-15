"""F227 (UIX-Z): the worker's own route for the UI executor's Decide call (x-oculiz-kind: autopilot_decide).

Decide's prompt carries a page's or an app's text (as data). Before this route the worker didn't know the kind, so it
fell into the generic text branch, whose first choice is OpenRouter's free models. Now:

    autopilot_decide   Gemini direct (AI_MODELS_GEMINI_AUTOPILOT) -> OpenRouter paid with zero data retention
                       (AI_MODELS_OR_AUTOPILOT) -> busy. Never a free model, never Workers AI, never a picked model
                       first, with or without a picture.

The eval pin (x-oculiz-autopilot-model, for the bake-off) is honoured only for an account in AI_EVAL_ACCOUNTS and a
model in AI_MODELS_AUTOPILOT_PINNABLE; a free model is never pinnable; a pinned call has no fallback.
Run in node with fetch and Workers AI stubbed. Offline: nothing is deployed and no model is called."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_worker_routing import FLASH, LITE, OR_FLASH, OR_LITE, run

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
KIND = "autopilot_decide"
FREE = ["google/gemma-4-31b-it:free", "openrouter/free"]


def _no_free_and_no_workers_ai(r: dict) -> None:
    assert not any(p.startswith("cf:") for p in r["plan"]), r["plan"]
    assert not any(p.endswith(":free") or "openrouter/free" in p for p in r["plan"]), r["plan"]
    assert not any(c["via"] == "cf" for c in r["calls"]), r["calls"]
    assert not any(str(c["model"]).endswith(":free") for c in r["calls"]), r["calls"]


def test_decide_goes_gemini_then_paid_zero_retention_openrouter(tmp_path):
    r = run(tmp_path, kind=KIND)
    assert r["plan"] == [LITE, FLASH, OR_LITE, OR_FLASH]
    assert r["answered"] == LITE
    _no_free_and_no_workers_ai(r)


def test_decide_falls_back_to_openrouter_only_with_zero_data_retention(tmp_path):
    r = run(tmp_path, kind=KIND, fail=["gemini"])
    assert r["answered"] == OR_LITE
    orc = [c for c in r["calls"] if c["via"] == "or"]
    assert orc and all(c["provider"] == {"zdr": True, "data_collection": "deny"} for c in orc)


def test_decide_is_busy_never_free_or_workers_ai_when_everything_fails(tmp_path):
    r = run(tmp_path, kind=KIND, fail=["gemini", "or"], status=503)
    assert r["error"]["code"] == "busy"
    _no_free_and_no_workers_ai(r)


def test_decide_with_a_picture_takes_the_same_route(tmp_path):
    r = run(tmp_path, kind=KIND, image=True, fail=["gemini", "or"])
    assert r["plan"] == [LITE, FLASH, OR_LITE, OR_FLASH]
    _no_free_and_no_workers_ai(r)


def test_free_models_in_the_routes_own_list_are_dropped(tmp_path):
    r = run(tmp_path, kind=KIND, env={"AI_MODELS_OR_AUTOPILOT": ",".join(FREE + ["google/gemini-3.5-flash-lite"])})
    assert r["plan"] == [LITE, FLASH, OR_LITE]


def test_the_route_has_its_own_model_lists(tmp_path):
    r = run(tmp_path, kind=KIND, env={"AI_MODELS_GEMINI_AUTOPILOT": "gemini-flash-latest",
                                      "AI_MODELS_OR_AUTOPILOT": "google/gemini-3.8-flash"})
    assert r["plan"] == [FLASH, OR_FLASH]
    other = run(tmp_path, kind="files", env={"AI_MODELS_GEMINI_AUTOPILOT": "gemini-flash-latest"})
    assert other["plan"][0] == LITE  # the files route doesn't read the autopilot lists


@pytest.mark.parametrize("wanted", [
    {"via": "cf", "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "mult": 1},
    {"via": "or", "model": "google/gemma-4-31b-it:free", "mult": 1},
    {"via": "gemini", "model": "gemini-flash-latest", "mult": 2},
])
def test_a_picked_model_never_jumps_the_decide_route(tmp_path, wanted):
    assert run(tmp_path, kind=KIND, wanted=wanted)["plan"] == [LITE, FLASH, OR_LITE, OR_FLASH]


def test_without_gemini_or_the_openrouter_budget_it_is_busy(tmp_path):
    r = run(tmp_path, kind=KIND, geminiLeft=False, orScreenLeft=False)
    assert r["plan"] == [] and r["error"]["code"] == "busy" and r["calls"] == []


@pytest.mark.parametrize("step", [
    {"model": "google/gemma-4-31b-it:free", "via": "or", "paid": False},
    {"model": "openrouter/free", "via": "or", "paid": False},
    {"model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "via": "cf", "paid": False},
])
def test_run_plan_refuses_a_free_or_workers_ai_model_for_decide_whatever_the_plan_says(tmp_path, step):
    """Defence in depth: even a plan that names one (a bad env var, a later edit) never sends page text there."""
    r = run(tmp_path, kind=KIND, plan=[step])
    assert r["error"]["code"] == "busy" and r["calls"] == []


def test_the_app_and_the_worker_use_the_same_kind_name():
    from backend.companion import brain

    src = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    assert brain.AUTOPILOT_DECIDE == KIND
    assert f'AUTOPILOT_KIND = "{KIND}"' in src


def test_the_route_lists_are_in_wrangler_toml_and_name_no_free_model():
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    for var in ("AI_MODELS_GEMINI_AUTOPILOT", "AI_MODELS_OR_AUTOPILOT", "AI_MODELS_AUTOPILOT_PINNABLE"):
        line = next((ln for ln in toml.splitlines() if ln.startswith(var + " =")), None)
        assert line is not None, var
        assert ":free" not in line and "openrouter/free" not in line and "@cf/" not in line, line


# -- the bake-off pin ---------------------------------------------------------------------------------------------------
PIN_HARNESS = r"""
const src = require("fs").readFileSync(process.argv[2], "utf8").replace("export default {", "const __default = {")
  // the welcome-email module (./mail.js) is not under test here: stand-ins for what index.js imports from it
  .replace(/^import .*from "\.\/mail\.js";/m, "const sendWelcome = async () => {}, sendPendingWelcomes = async () => {};");
const W = new Function(src + "\nreturn { autopilotPinCheck, filesPinCheck, pinnedPlan, runPlan };")();
const sc = JSON.parse(process.argv[3]);
// PR E2: the prices (AI_MODEL_MULT) live in wrangler.toml now, not in index.js
const TOML = require("fs").readFileSync(process.argv[2].replace(/src[\\/]index\.js$/, "wrangler.toml"), "utf8");
const env = { GEMINI_API_KEY: "g", OPENROUTER_API_KEY: "o",
  AI_MODEL_MULT: (TOML.match(/^AI_MODEL_MULT\s*=\s*"([^"]*)"/m) || [])[1] || "",
  AI_MODELS_AUTOPILOT_PINNABLE: "gemini-flash-lite-latest,gemini-flash-latest,anthropic/claude-haiku-5.5,google/gemma-4-31b-it:free",
  ...(sc.env || {}) };
const headers = new Headers(sc.headers || {});
const calls = [];
globalThis.fetch = async (url, init) => {
  const body = JSON.parse(init.body);
  calls.push({ via: url.includes("openrouter") ? "or" : "gemini", model: body.model, provider: body.provider || null });
  return (sc.fail || []).includes(body.model) ? new Response("quota", { status: 429 }) : new Response("data: ok\n\n");
};
(async () => {
  const kind = sc.kind || "autopilot_decide";
  const c = W.autopilotPinCheck(env, headers, sc.acct, kind);
  const out = { pin: c.pin, header: c.header, files: W.filesPinCheck(env, headers, sc.acct, kind).pin };
  if (c.pin && c.pin.model) {
    const plan = W.pinnedPlan(env, c.pin, true, true);
    out.plan = plan.map((p) => `${p.via}:${p.model}`);
    try {
      const hit = await W.runPlan(env, plan, { messages: [{ role: "user", content: "hi" }] }, { kind, image: false });
      out.answered = `${hit.via}:${hit.model}`;
    } catch (e) { out.error = e.code || String(e); }
  }
  out.calls = calls;
  console.log(JSON.stringify(out));
})();
"""

EVAL = {"AI_EVAL_ACCOUNTS": "acct-eval-1"}
ACCT = {"id": "acct-eval-1", "email": "eval@example.com"}


def pin(tmp_path, **sc) -> dict:
    h = tmp_path / "pin.js"
    h.write_text(PIN_HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), json.dumps(sc)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_an_eval_account_pins_decide_to_one_gemini_model_with_no_fallback(tmp_path):
    r = pin(tmp_path, env=EVAL, acct=ACCT, headers={"x-oculiz-autopilot-model": "gemini-flash-latest"},
            fail=["gemini-flash-latest"])
    assert r["pin"]["model"] == "gemini-flash-latest" and r["header"] == "applied: gemini-flash-latest"
    assert r["plan"] == ["gemini:gemini-flash-latest"] and r["error"] == "busy"
    assert [c["model"] for c in r["calls"]] == ["gemini-flash-latest"]  # nothing else answered for it


def test_a_pinned_openrouter_model_goes_with_zero_data_retention(tmp_path):
    r = pin(tmp_path, env=EVAL, acct=ACCT, headers={"x-oculiz-autopilot-model": "anthropic/claude-haiku-5.5"})
    assert r["plan"] == ["or:anthropic/claude-haiku-5.5"] and r["answered"] == "or:anthropic/claude-haiku-5.5"
    assert r["calls"][0]["provider"] == {"zdr": True, "data_collection": "deny"}


def test_a_free_model_is_never_pinned_even_when_listed(tmp_path):
    r = pin(tmp_path, env=EVAL, acct=ACCT, headers={"x-oculiz-autopilot-model": "google/gemma-4-31b-it:free"})
    assert r["pin"] is None and r["header"] == "ignored: model not pinnable" and r["calls"] == []


@pytest.mark.parametrize("sc,why", [
    ({"acct": ACCT}, "account not listed"),  # no AI_EVAL_ACCOUNTS
    ({"acct": {"id": "someone-else"}, "env": EVAL}, "account not listed"),
    ({"acct": ACCT, "env": EVAL, "kind": "files"}, "not an autopilot call"),
    ({"acct": ACCT, "env": EVAL, "headers": {"x-oculiz-autopilot-model": "gemini-3.8-pro"}}, "model not pinnable"),
])
def test_anyone_elses_pin_is_ignored_not_an_error(tmp_path, sc, why):
    sc.setdefault("headers", {"x-oculiz-autopilot-model": "gemini-flash-latest"})
    r = pin(tmp_path, **sc)
    assert r["pin"] is None and r["header"] == "ignored: " + why


def test_the_files_pin_header_does_not_pin_decide_and_the_decide_pin_does_not_pin_files(tmp_path):
    r = pin(tmp_path, env={**EVAL, "AI_MODELS_FILES_PINNABLE": "gemini-flash-latest"}, acct=ACCT,
            headers={"x-oculiz-files-model": "gemini-flash-latest"})
    assert r["pin"] is None and r["files"] is None
    r = pin(tmp_path, env={**EVAL, "AI_MODELS_FILES_PINNABLE": "gemini-flash-latest"}, acct=ACCT, kind="files",
            headers={"x-oculiz-autopilot-model": "gemini-flash-latest"})
    assert r["files"] is None


def test_the_app_never_sends_the_pin_header():
    for path in (ROOT / "backend").rglob("*.py"):
        assert "x-oculiz-autopilot-model" not in path.read_text(encoding="utf-8"), path
