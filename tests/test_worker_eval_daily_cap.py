"""R8.5: EVAL_DAILY_CAP (wrangler.toml, default "" = off). When set, an account listed in AI_EVAL_ACCOUNTS uses it as
its daily cap instead of its plan's (PRO_DAILY_CAP, MAX_DAILY_CAP); nobody else changes, and the monthly allowance
still applies. Run in node through the real aiChat with D1 and fetch stubbed. Offline: nothing deployed, no model."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOML = ROOT / "worker" / "wrangler.toml"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")

HARNESS = r"""
const src = require("fs").readFileSync(process.argv[2], "utf8").replace("export default {", "const __default = {")
  // the welcome-email module (./mail.js) is not under test here: stand-ins for what index.js imports from it
  .replace(/^import .*from "\.\/mail\.js";/m, "const sendWelcome = async () => {}, sendPendingWelcomes = async () => {};");
const W = new Function(src + "\nreturn { aiChat, creditsStatus, creditFrom, sha256, day, month };")();
const toml = require("fs").readFileSync(process.argv[3], "utf8");
const vars = {};
for (const m of toml.matchAll(/^([A-Z_]+)\s*=\s*"([^"]*)"/gm)) vars[m[1]] = m[2];
// the routes' own lists, with the users' switch and Haiku first off unless a scenario sets them (wrangler.toml has both on)
vars.TEAM_DAILY_LIMIT = ""; vars.OPENROUTER_FOR_USERS = "0"; vars.AI_MODELS_FIRST = ""; vars.GLOBAL_DAILY_PLAY_SEARCH_ASKS = "0";
const sc = JSON.parse(process.argv[4]);
const calls = [];
(async () => {
  const good = await W.sha256("good-token");
  const acct = { id: sc.acct || "acc-user", plan: sc.plan || "pro", email: sc.email || "user@example.com" };
  const answer = (sql, args) => {
    if (sql.includes("FROM tokens t JOIN accounts")) return args[0] === good ? [acct] : [];
    if (sql.includes("FROM usage") && sql.includes("'credits'")) {
      return [{ period: W.day(), count: sc.usedDay || 0 }, { period: W.month(), count: sc.usedMonth || 0 }];
    }
    return [];
  };
  const stmt = (sql) => ({ sql, args: [], bind(...a) { this.args = a; return this; },
    async first() { return answer(this.sql, this.args)[0] || null; },
    async all() { return { results: answer(this.sql, this.args) }; },
    async run() { return {}; } });
  const DB = { prepare: stmt, async batch(ss) { return ss.map((s) => ({ results: answer(s.sql, s.args) })); } };
  globalThis.fetch = async (url, init) => {
    calls.push(JSON.parse(init.body).model);
    return new Response('data: {"choices":[{"delta":{"content":"ok"}}]}\n\n', { status: 200, headers: { "content-type": "text/event-stream" } });
  };
  const env = { ...vars, GEMINI_API_KEY: "g", DB, ...(sc.env || {}) };
  env.ctx = { waitUntil() {} };
  const headers = { "x-oculiz-kind": "autopilot_decide", authorization: "Bearer good-token" };
  const out = {};
  try {
    const r = await W.aiChat(new Request("https://w/ai/v1/chat/completions", { method: "POST", headers,
      body: JSON.stringify({ messages: [{ role: "user", content: "hi" }] }) }), env);
    out.status = r.status;
  } catch (e) { out.status = e.status; out.code = e.code; }
  out.calls = calls;
  out.credit = W.creditFrom(env, acct, { [W.day()]: sc.usedDay || 0, [W.month()]: sc.usedMonth || 0 });
  console.log(JSON.stringify(out));
})();
"""

EVAL = {"AI_EVAL_ACCOUNTS": "acc-eval, Eval@Example.com"}


def run(tmp_path, **sc) -> dict:
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), str(TOML), json.dumps(sc)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_it_ships_off():
    assert re.search(r'^EVAL_DAILY_CAP\s*=\s*""', TOML.read_text(encoding="utf-8"), re.M)


# -- off (""): nothing changes ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("plan,cap", [("pro", 300), ("max", 800)])
def test_off_an_eval_account_keeps_its_plans_cap(tmp_path, plan, cap):
    r = run(tmp_path, acct="acc-eval", plan=plan, usedDay=cap, env=EVAL)
    assert r["credit"]["daily_cap"] == cap and r["code"] == "daily_cap" and r["calls"] == []


@pytest.mark.parametrize("blank", ["", "  "])
def test_blank_is_off(tmp_path, blank):
    r = run(tmp_path, acct="acc-eval", usedDay=300, env={**EVAL, "EVAL_DAILY_CAP": blank})
    assert r["credit"]["daily_cap"] == 300 and r["code"] == "daily_cap"


# -- set: eval accounts only --------------------------------------------------------------------------------------------
def test_set_an_eval_account_uses_it(tmp_path):
    r = run(tmp_path, acct="acc-eval", usedDay=300, env={**EVAL, "EVAL_DAILY_CAP": "1500"})
    assert r["credit"]["daily_cap"] == 1500 and r["credit"]["daily_left"] == 1200
    assert r["status"] == 200 and r["calls"]


def test_set_an_eval_account_named_by_email_uses_it(tmp_path):
    r = run(tmp_path, acct="acc-other", email="eval@example.com", usedDay=300, env={**EVAL, "EVAL_DAILY_CAP": "1500"})
    assert r["credit"]["daily_cap"] == 1500 and r["status"] == 200


def test_set_the_eval_cap_itself_still_stops(tmp_path):
    r = run(tmp_path, acct="acc-eval", usedDay=1500, env={**EVAL, "EVAL_DAILY_CAP": "1500"})
    assert r["code"] == "daily_cap" and r["calls"] == []


@pytest.mark.parametrize("plan,cap", [("pro", 300), ("max", 800)])
def test_set_nobody_else_changes(tmp_path, plan, cap):
    r = run(tmp_path, plan=plan, usedDay=cap, env={**EVAL, "EVAL_DAILY_CAP": "1500"})
    assert r["credit"]["daily_cap"] == cap and r["code"] == "daily_cap" and r["calls"] == []


def test_set_with_no_eval_accounts_nobody_changes(tmp_path):
    r = run(tmp_path, acct="acc-eval", usedDay=300, env={"EVAL_DAILY_CAP": "1500"})
    assert r["credit"]["daily_cap"] == 300 and r["code"] == "daily_cap"


def test_set_a_free_eval_account_keeps_its_daily_allowance(tmp_path):
    r = run(tmp_path, acct="acc-eval", plan="free", usedDay=20, env={**EVAL, "EVAL_DAILY_CAP": "1500"})
    assert "daily_cap" not in r["credit"] and r["code"] == "credit_limit"


def test_set_the_monthly_allowance_still_applies(tmp_path):
    r = run(tmp_path, acct="acc-eval", usedDay=300, usedMonth=2000, env={**EVAL, "EVAL_DAILY_CAP": "1500"})
    assert r["code"] == "credit_limit" and r["calls"] == []
