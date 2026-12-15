"""F255 (UIX-R R4): how much Gemini thinks on the UI executor's Decide call (x-oculiz-kind: autopilot_decide).

    product   the GEMINI_AUTOPILOT_THINKING var (none, minimal, low); unset in wrangler.toml: the model's own default
    eval      an account in AI_EVAL_ACCOUNTS may set its own level per call with x-oculiz-autopilot-thinking (the
              bake-off sends flash-min's "minimal"); anyone else's header is ignored, not an error

Before this the autopilot pin had no thinking at all, so the bake-off's "Flash (minimal thinking)" ran with Flash's
default thinking. Run in node with fetch stubbed. Offline: nothing is deployed and no model is called."""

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
const W = new Function(src + "\nreturn { autopilotPinCheck, callThinking, runPlan };")();
const sc = JSON.parse(process.argv[3]);
// PR E2: the prices (AI_MODEL_MULT) live in wrangler.toml now, not in index.js
const TOML = require("fs").readFileSync(process.argv[2].replace(/src[\\/]index\.js$/, "wrangler.toml"), "utf8");
const env = { GEMINI_API_KEY: "g", OPENROUTER_API_KEY: "o",
  AI_MODEL_MULT: (TOML.match(/^AI_MODEL_MULT\s*=\s*"([^"]*)"/m) || [])[1] || "",
  AI_MODELS_AUTOPILOT_PINNABLE: "gemini-flash-lite-latest,gemini-flash-latest", ...(sc.env || {}) };
const request = { headers: new Headers(sc.headers || {}) };
const calls = [];
globalThis.fetch = async (url, init) => {
  const body = JSON.parse(init.body);
  calls.push({ model: body.model, reasoning_effort: body.reasoning_effort ?? null });
  return new Response("data: ok\n\n");
};
(async () => {
  const kind = sc.kind || "autopilot_decide";
  const body = { messages: [{ role: "user", content: "hi" }] };
  const pin = W.autopilotPinCheck(env, request.headers, sc.acct, kind).pin;
  const thinking = W.callThinking(env, request, body, kind, pin);
  const model = (pin && pin.model) || "gemini-flash-lite-latest";
  await W.runPlan(env, [{ model, via: "gemini", paid: true }], body, { kind, image: false, thinking });
  console.log(JSON.stringify({ pin, thinking, calls }));
})();
"""

EVAL = {"AI_EVAL_ACCOUNTS": "acct-eval-1"}
ACCT = {"id": "acct-eval-1", "email": "eval@example.com"}


def run(tmp_path, **sc) -> dict:
    h = tmp_path / "think.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), json.dumps(sc)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("level", ["none", "minimal", "low"])
def test_an_eval_account_sets_decides_thinking_with_its_pin(tmp_path, level):
    r = run(tmp_path, env=EVAL, acct=ACCT, headers={"x-oculiz-autopilot-model": "gemini-flash-latest",
                                                    "x-oculiz-autopilot-thinking": level})
    assert r["pin"] == {"model": "gemini-flash-latest", "thinking": level}
    assert r["calls"] == [{"model": "gemini-flash-latest", "reasoning_effort": level}]


def test_a_level_without_a_model_pin_still_applies_for_an_eval_account(tmp_path):
    r = run(tmp_path, env=EVAL, acct=ACCT, headers={"x-oculiz-autopilot-thinking": "minimal"})
    assert r["pin"] == {"model": "", "thinking": "minimal"} and r["calls"][0]["reasoning_effort"] == "minimal"


@pytest.mark.parametrize("sc", [
    {"acct": ACCT},  # no AI_EVAL_ACCOUNTS
    {"acct": {"id": "someone-else"}, "env": EVAL},
    {"acct": ACCT, "env": EVAL, "headers": {"x-oculiz-autopilot-thinking": "high"}},  # not a Decide level
])
def test_anyone_elses_or_an_unknown_level_is_ignored(tmp_path, sc):
    sc.setdefault("headers", {"x-oculiz-autopilot-thinking": "minimal"})
    r = run(tmp_path, **sc)
    assert r["thinking"] == "" and r["calls"][0]["reasoning_effort"] is None


def test_the_product_route_uses_the_var_and_leaves_the_default_when_it_is_unset(tmp_path):
    assert run(tmp_path, env={"GEMINI_AUTOPILOT_THINKING": "low"})["calls"][0]["reasoning_effort"] == "low"
    assert run(tmp_path)["calls"][0]["reasoning_effort"] is None
    assert run(tmp_path, env={"GEMINI_AUTOPILOT_THINKING": "high"})["calls"][0]["reasoning_effort"] is None


def test_the_var_is_for_decide_only(tmp_path):
    r = run(tmp_path, kind="files", env={"GEMINI_AUTOPILOT_THINKING": "low"})
    assert r["calls"][0]["reasoning_effort"] is None


def test_the_var_ships_unset():
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    assert not any(line.strip().startswith("GEMINI_AUTOPILOT_THINKING") for line in toml.splitlines())
    assert "GEMINI_AUTOPILOT_THINKING" in toml  # documented, in a comment
