"""F59: a screen turn's checks in the worker (sign-in, credits, budget
counters) take ONE D1 round trip, all before any model call; a missing or
unknown token, or no credits left, never reaches a model. aiChat and
/ai/status run in node against a D1 stub that logs every read and write in
order with the model calls. Offline."""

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
const W = new Function(src + "\nreturn { aiChat, creditsStatus, sha256, day, month };")();
const toml = require("fs").readFileSync(process.argv[3], "utf8");
const vars = {};
for (const m of toml.matchAll(/^([A-Z_]+)\s*=\s*"([^"]*)"/gm)) vars[m[1]] = m[2];
// the routes' own lists, with the users' switch and Haiku first off unless a scenario sets them (wrangler.toml has both on)
vars.TEAM_DAILY_LIMIT = ""; vars.OPENROUTER_FOR_USERS = "0"; vars.AI_MODELS_FIRST = ""; vars.GLOBAL_DAILY_PLAY_SEARCH_ASKS = "0";
const sc = JSON.parse(process.argv[4]);
const log = [];
(async () => {
  const good = await W.sha256("good-token");
  const answer = (sql, args) => {
    if (sql.includes("FROM tokens t JOIN accounts")) return args[0] === good ? [{ id: "acc1", plan: sc.plan || "pro", email: "x" }] : [];
    if (sql.includes("FROM usage") && sql.includes("'credits'")) {
      return [{ period: W.day(), count: sc.usedDay || 0 }, { period: W.month(), count: sc.usedMonth || 0 }];
    }
    if (sql.includes("FROM global_usage")) return [];
    return [];
  };
  const stmt = (sql) => ({ sql, args: [], bind(...a) { this.args = a; return this; },
    async first() { log.push("read"); return answer(this.sql, this.args)[0] || null; },
    async all() { log.push("read"); return { results: answer(this.sql, this.args) }; },
    async run() { log.push("write"); return {}; } });
  const DB = { prepare: stmt, async batch(ss) {
    log.push(ss.every((s) => /^\s*SELECT/i.test(s.sql)) ? "read" : "write");
    return ss.map((s) => ({ results: answer(s.sql, s.args) }));
  } };
  globalThis.fetch = async (url, init) => {
    log.push("model:" + (url.includes("openrouter") ? "or" : "gemini"));
    return new Response('data: {"choices":[{"delta":{"content":"ok"}}]}\n\n', { status: 200, headers: { "content-type": "text/event-stream" } });
  };
  const env = Object.create({ ...vars, GEMINI_API_KEY: "g", OPENROUTER_API_KEY: "o", DB,
    AI: { async run() { log.push("model:cf"); return "data: {\"response\":\"ok\"}\n\n"; } } });
  env.ctx = { waitUntil() {} };
  const headers = { "x-oculiz-kind": sc.kind || "guide", ...(sc.token ? { authorization: "Bearer " + sc.token } : {}) };
  const image = { messages: [{ role: "user", content: [{ type: "text", text: "x" }, { type: "image_url", image_url: { url: "data:," } }] }] };
  const out = {};
  try {
    const req = sc.status
      ? new Request("https://w/ai/status", { headers })
      : new Request("https://w/ai/v1/chat/completions", { method: "POST", headers, body: JSON.stringify(image) });
    const r = await (sc.status ? W.creditsStatus(req, env) : W.aiChat(req, env));
    out.status = r.status;
    out.model = r.headers.get("x-oculiz-model-key");
  } catch (e) { out.status = e.status; out.code = e.code; }
  const firstModel = log.findIndex((x) => x.startsWith("model:"));
  out.reads_before_model = log.slice(0, firstModel < 0 ? log.length : firstModel).filter((x) => x === "read").length;
  out.models = log.filter((x) => x.startsWith("model:"));
  console.log(JSON.stringify(out));
})();
"""


def run(tmp_path, **sc) -> dict:
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), str(ROOT / "worker" / "wrangler.toml"),
                          json.dumps(sc)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("plan", ["pro", "free"])
def test_a_screen_turn_checks_everything_in_one_round_trip_then_calls_gemini(tmp_path, plan):
    r = run(tmp_path, token="good-token", plan=plan)
    assert r["status"] == 200 and r["models"] == ["model:gemini"]
    assert r["reads_before_model"] == 1  # was 4 in a row (sign-in, credits x2, budget counters)


@pytest.mark.parametrize("token", [None, "stolen-or-expired"])
def test_no_or_an_unknown_token_never_reaches_a_model(tmp_path, token):
    r = run(tmp_path, token=token)
    assert r["status"] == 401 and r["code"] == "signed_out" and r["models"] == []


@pytest.mark.parametrize("plan,used", [("free", {"usedDay": 20}), ("pro", {"usedMonth": 2000}), ("pro", {"usedDay": 300})])
def test_no_credits_left_never_reaches_a_model(tmp_path, plan, used):
    r = run(tmp_path, token="good-token", plan=plan, **used)
    assert r["status"] == 429 and r["code"] in ("credit_limit", "daily_cap") and r["models"] == []


def test_ai_status_is_one_round_trip(tmp_path):
    r = run(tmp_path, token="good-token", status=True)
    assert r["status"] == 200 and r["reads_before_model"] == 1


# -- Part C: the intent call goes through the same one-round-trip preflight --------------------------------------
@pytest.mark.parametrize("plan", ["pro", "free"])
def test_an_intent_call_checks_everything_in_one_round_trip_then_calls_gemini(tmp_path, plan):
    r = run(tmp_path, token="good-token", plan=plan, kind="intent")
    assert r["status"] == 200 and r["models"] == ["model:gemini"] and r["reads_before_model"] == 1


def test_an_intent_call_with_no_credits_left_never_reaches_a_model(tmp_path):
    r = run(tmp_path, token="good-token", plan="free", usedDay=20, kind="intent")
    assert r["status"] == 429 and r["models"] == []


def test_an_intent_call_signed_out_never_reaches_a_model(tmp_path):
    r = run(tmp_path, token=None, kind="intent")
    assert r["status"] == 401 and r["models"] == []
