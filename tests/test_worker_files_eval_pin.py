"""Phase 8 step 11 prep: the Files model bake-off's eval headers in the worker (worker/src/index.js), run in node.

x-oculiz-files-model pins the files route to one model and x-oculiz-files-thinking sets its thinking, only for an
account in AI_EVAL_ACCOUNTS and only a model in AI_MODELS_FILES_PINNABLE; any other account's headers are ignored
(not an error). A pinned call has no fallback: another model never answers for it."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")

HARNESS = r"""
const src = require("fs").readFileSync(process.argv[2], "utf8").replace("export default {", "const __default = {")
  // the welcome-email module (./mail.js) is not under test here: stand-ins for what index.js imports from it
  .replace(/^import .*from "\.\/mail\.js";/m, "const sendWelcome = async () => {}, sendPendingWelcomes = async () => {};");
const W = new Function(src + "\nreturn { filesEvalPin, filesPinCheck, pinnedPlan, pinnedMult, runPlan, routePlan };")();
const sc = JSON.parse(process.argv[3]);
// PR E2: the prices (AI_MODEL_MULT) live in wrangler.toml now, not in index.js
const TOML = require("fs").readFileSync(process.argv[2].replace(/src[\\/]index\.js$/, "wrangler.toml"), "utf8");
const env = { GEMINI_API_KEY: "g", OPENROUTER_API_KEY: "o",
  AI_MODEL_MULT: (TOML.match(/^AI_MODEL_MULT\s*=\s*"([^"]*)"/m) || [])[1] || "", AI_MODELS_FILES_PINNABLE: "gemini-3.8-flash,gemini-flash-lite-latest",
  ...(sc.env || {}) };
const headers = new Headers(sc.headers || {});
const calls = [];
globalThis.fetch = async (url, init) => {
  const body = JSON.parse(init.body);
  calls.push({ url, model: body.model, reasoning_effort: body.reasoning_effort ?? null });
  return (sc.fail || []).includes(body.model) ? new Response("quota", { status: 429 }) : new Response("data: ok\n\n");
};
(async () => {
  const pin = W.filesEvalPin(env, headers, sc.acct, sc.kind || "files");
  const out = { pin, header: W.filesPinCheck(env, headers, sc.acct, sc.kind || "files").header };
  if (pin && pin.model) {
    const plan = W.pinnedPlan(env, pin, sc.geminiLeft !== false);
    out.plan = plan.map((p) => `${p.via}:${p.model}`);
    out.mult = W.pinnedMult(pin.model);
    try {
      const hit = await W.runPlan(env, plan, { messages: [{ role: "user", content: "hi" }] },
                                  { kind: "files", image: false, thinking: pin.thinking });
      out.answered = `${hit.via}:${hit.model}`;
    } catch (e) { out.error = e.code || String(e); }
  }
  out.calls = calls;
  console.log(JSON.stringify(out));
})();
"""

EVAL = {"AI_EVAL_ACCOUNTS": "acct-eval-1, someone@example.com"}
PIN = {"x-oculiz-files-model": "gemini-3.8-flash", "x-oculiz-files-thinking": "minimal"}


def run(tmp_path, **sc) -> dict:
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), json.dumps(sc)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_an_eval_account_pins_the_files_model_and_its_thinking(tmp_path):
    r = run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"}, headers=PIN)
    assert r["pin"] == {"model": "gemini-3.8-flash", "thinking": "minimal"}
    assert r["plan"] == ["gemini:gemini-3.8-flash"] and r["answered"] == "gemini:gemini-3.8-flash"
    assert r["calls"] == [{"url": r["calls"][0]["url"], "model": "gemini-3.8-flash", "reasoning_effort": "minimal"}]
    assert r["mult"] == 2  # Flash's price (gemini-flash)


def test_an_eval_account_can_be_named_by_email(tmp_path):
    assert run(tmp_path, env=EVAL, acct={"id": "x", "email": "Someone@Example.com"}, headers=PIN)["pin"]


@pytest.mark.parametrize("acct", [{"id": "acct-other"}, {"id": "acct-other", "email": "other@example.com"}, None])
def test_any_other_accounts_headers_are_ignored_not_an_error(tmp_path, acct):
    r = run(tmp_path, env=EVAL, acct=acct, headers=PIN)
    assert r["pin"] is None and r["calls"] == []


def test_with_no_eval_accounts_set_nobody_can_pin(tmp_path):
    assert run(tmp_path, acct={"id": "acct-eval-1"}, headers=PIN)["pin"] is None


def test_only_the_files_route_and_only_pinnable_models(tmp_path):
    assert run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"}, headers=PIN, kind="guide")["pin"] is None
    r = run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"}, headers={"x-oculiz-files-model": "gpt-9-ultra"})
    assert r["pin"] is None  # not on the list: ignored
    r = run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"},
            headers={"x-oculiz-files-model": "gemini-3.8-flash", "x-oculiz-files-thinking": "turbo"})
    assert r["pin"] == {"model": "gemini-3.8-flash", "thinking": ""}  # an unknown level isn't sent


def test_a_pinned_call_never_falls_back_to_another_model(tmp_path):
    r = run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"}, headers=PIN, fail=["gemini-3.8-flash"])
    assert r["error"] and [c["model"] for c in r["calls"]] == ["gemini-3.8-flash"]
    r = run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"}, headers=PIN, geminiLeft=False)
    assert r["plan"] == [] and r["calls"] == []  # Gemini's budget used: busy, not Flash-Lite or OpenRouter


def test_flash_lite_pinned_costs_flash_lites_price(tmp_path):
    r = run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"}, headers={"x-oculiz-files-model": "gemini-flash-lite-latest"})
    assert r["mult"] == 1 and r["answered"] == "gemini:gemini-flash-lite-latest"


def test_the_eval_accounts_are_never_in_the_repo():
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    assert "AI_MODELS_FILES_PINNABLE" in toml
    assert not any(line.strip().startswith("AI_EVAL_ACCOUNTS") for line in toml.splitlines())  # a secret



# -- the diagnostic header (x-oculiz-files-pin) --------------------------------------------------------------------------
def test_the_pin_header_says_applied_with_the_model(tmp_path):
    assert run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"}, headers=PIN)["header"] == "applied: gemini-3.8-flash"


@pytest.mark.parametrize("sc, why", [
    ({"acct": {"id": "acct-other", "email": "other@example.com"}}, "account not listed"),
    ({"acct": {"id": "acct-eval-1"}, "headers": {"x-oculiz-files-model": "gpt-9-ultra"}}, "model not pinnable"),
    ({"acct": {"id": "acct-eval-1"}, "kind": "guide"}, "not a files call"),
    ({"acct": None}, "no account"),
])
def test_the_pin_header_says_why_it_was_ignored(tmp_path, sc, why):
    r = run(tmp_path, env=EVAL, **{"headers": PIN, **sc})
    assert r["header"] == "ignored: " + why and r["pin"] is None


def test_the_pin_header_never_names_the_account_list_or_the_account(tmp_path):
    for acct in ({"id": "acct-other", "email": "other@example.com"}, {"id": "acct-eval-1"}):
        h = run(tmp_path, env=EVAL, acct=acct, headers=PIN)["header"]
        assert not any(x in h.lower() for x in ("acct-", "@", "example.com", "someone"))


def test_no_pin_header_when_no_pin_was_asked_for(tmp_path):
    assert run(tmp_path, env=EVAL, acct={"id": "acct-eval-1"}, headers={})["header"] == ""


def test_accounts_are_compared_trimmed_and_ignoring_case(tmp_path):
    env = {"AI_EVAL_ACCOUNTS": "  acct-eval-1  ,\tSomeone@Example.com \n"}
    assert run(tmp_path, env=env, acct={"id": " acct-eval-1 "}, headers=PIN)["header"] == "applied: gemini-3.8-flash"
    assert run(tmp_path, env=env, acct={"id": "x", "email": " someone@example.com "},
               headers=PIN)["header"] == "applied: gemini-3.8-flash"
