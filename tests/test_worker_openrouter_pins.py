"""R8: OpenRouter for the eval's pins (Autopilot Decide and Files), priced per model, with users unchanged.

R8.1  OPENROUTER_FOR_USERS (wrangler.toml, default "0"): with the key set and "0", every route for a normal account is
      exactly what it is today with no key: no OpenRouter step in any non-pinned plan. Only an eval account's pinned
      call may use OpenRouter. "1" restores the designed fallbacks (tests/test_worker_routing.py runs with "1").
R8.2  PINNED_MULT: each pinnable model's credits multiplier, in code. A pinnable model with no price is refused
      ("ignored: no price"), never billed at Flash's rate. Gemini direct as before (lite 1, flash 2).
R8.3  The pinnable lists gain the OpenRouter candidates; a Files pin with a "/" goes to OpenRouter paid, never free, with
      zero data retention, on the same OpenRouter daily counter; a pinned Files call never carries a picture.
R8.5  EVAL_DAILY_CAP ("" = off): an eval account's daily cap instead of its plan's; nobody else changes.
Run in node through the real aiChat with D1 and fetch stubbed. Offline: nothing deployed, no model called."""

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
const src = require("fs").readFileSync(process.argv[2], "utf8").replace("export default {", "const __default = {");
const W = new Function(src + "\nreturn { aiChat, creditFrom, sha256, day, month, PINNED_MULT, pinnedMult };")();
const toml = require("fs").readFileSync(process.argv[3], "utf8");
const vars = {};
for (const m of toml.matchAll(/^([A-Z_]+)\s*=\s*"([^"]*)"/gm)) vars[m[1]] = m[2];
const sc = JSON.parse(process.argv[4]);
const calls = [], writes = [];
(async () => {
  const good = await W.sha256("good-token");
  const acct = { id: sc.acct || "acc-user", plan: sc.plan || "pro", email: sc.email || "user@example.com" };
  const answer = (sql, args) => {
    if (sql.includes("FROM tokens t JOIN accounts")) return args[0] === good ? [acct] : [];
    if (sql.includes("FROM usage") && sql.includes("'credits'")) {
      return [{ period: W.day(), count: sc.usedDay || 0 }, { period: W.month(), count: sc.usedMonth || 0 }];
    }
    if (sql.includes("FROM global_usage")) return Object.entries(sc.global || {}).map(([kind, count]) => ({ kind, count }));
    return [];
  };
  const stmt = (sql) => ({ sql, args: [], bind(...a) { this.args = a; return this; },
    async first() { return answer(this.sql, this.args)[0] || null; },
    async all() { return { results: answer(this.sql, this.args) }; },
    async run() { writes.push(this.args); return {}; } });
  const DB = { prepare: stmt, async batch(ss) {
    for (const s of ss) if (!/^\s*SELECT/i.test(s.sql)) writes.push(s.args);
    return ss.map((s) => ({ results: answer(s.sql, s.args) }));
  } };
  globalThis.fetch = async (url, init) => {
    const body = JSON.parse(init.body);
    const via = url.includes("openrouter") ? "or" : "gemini";
    calls.push({ via, model: body.model, provider: body.provider || null });
    const fail = (sc.fail || []).includes(via) || (sc.fail || []).includes(body.model);
    return fail ? new Response("no", { status: 503 })
      : new Response('data: {"choices":[{"delta":{"content":"ok"}}]}\n\n', { status: 200, headers: { "content-type": "text/event-stream" } });
  };
  const env = { ...vars, GEMINI_API_KEY: "g", OPENROUTER_API_KEY: "o", DB,
    AI: { async run(model) { calls.push({ via: "cf", model }); if ((sc.fail || []).includes("cf")) throw new Error("4006: daily free allocation used"); return "data: {\"response\":\"ok\"}\n\n"; } },
    ...(sc.env || {}) };
  for (const k of sc.unset || []) delete env[k];
  const pending = [];
  env.ctx = { waitUntil(p) { pending.push(Promise.resolve(p).catch(() => {})); } };
  const headers = { "x-oculiz-kind": sc.kind || "guide", authorization: "Bearer good-token", ...(sc.headers || {}) };
  const image = [{ type: "text", text: "x" }, { type: "image_url", image_url: { url: "data:," } }];
  const body = { messages: [{ role: "user", content: sc.image ? image : "hi" }], ...(sc.model ? { model: sc.model } : {}) };
  const out = {};
  try {
    const r = await W.aiChat(new Request("https://w/ai/v1/chat/completions", { method: "POST", headers, body: JSON.stringify(body) }), env);
    out.status = r.status;
    out.model = r.headers.get("x-oculiz-model");
    out.credits = Number(r.headers.get("x-oculiz-credits"));
    out.pin = r.headers.get("x-oculiz-autopilot-pin") || r.headers.get("x-oculiz-files-pin");
  } catch (e) { out.status = e.status; out.code = e.code; out.reason = (e.headers || {})["x-oculiz-busy-reason"] || null; }
  await Promise.all(pending);
  out.calls = calls;
  out.counters = writes.filter((a) => a[0] === "_service").map((a) => a.find((x) => typeof x === "string" && /^ai_/.test(x)));
  out.credit = W.creditFrom(env, acct, { [W.day()]: sc.usedDay || 0, [W.month()]: sc.usedMonth || 0 });
  out.mult = W.PINNED_MULT;
  console.log(JSON.stringify(out));
})();
"""

EVAL = {"AI_EVAL_ACCOUNTS": "acc-eval"}


def run(tmp_path, **sc) -> dict:
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), str(TOML), json.dumps(sc)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def ev(tmp_path, kind, model, **sc) -> dict:
    hdr = "x-oculiz-autopilot-model" if kind == "autopilot_decide" else "x-oculiz-files-model"
    env = {**EVAL, **sc.pop("env", {})}
    return run(tmp_path, kind=kind, acct="acc-eval", headers={hdr: model}, env=env, **sc)


def toml_var(name: str) -> str:
    m = re.search(rf'^{name}\s*=\s*"([^"]*)"', TOML.read_text(encoding="utf-8"), re.M)
    assert m, name
    return m.group(1)


# -- R8.1: users unchanged ---------------------------------------------------------------------------------------------
def test_the_users_switch_ships_off():
    assert toml_var("OPENROUTER_FOR_USERS") == "0"


CASES = [("guide", True), ("look", True), ("ask", True), ("query", False), ("files", False), ("job", False),
         ("search", False), ("autopilot_decide", False), ("autopilot_decide", True), ("ask", False), ("website", False)]


@pytest.mark.parametrize("plan", ["pro", "free"])
@pytest.mark.parametrize("kind,image", CASES)
@pytest.mark.parametrize("fail", [[], ["gemini", "cf"]])
def test_with_the_key_and_the_switch_off_every_route_is_what_it_is_with_no_key(tmp_path, kind, image, plan, fail):
    sc = dict(kind=kind, image=image, plan=plan, fail=fail, env={"AI_MODELS_FREE": "google/gemma-4-31b-it:free",
                                                                   "AI_MODELS_PRO": "openai/gpt-6-luna"})
    with_key = run(tmp_path, **sc)
    no_key = run(tmp_path, unset=["OPENROUTER_API_KEY"], **sc)
    assert not any(c["via"] == "or" for c in with_key["calls"]), with_key["calls"]
    for k in ("status", "code", "model", "credits", "calls", "counters"):
        assert with_key.get(k) == no_key.get(k), (k, with_key, no_key)


def test_an_eval_accounts_unpinned_call_never_reaches_openrouter_either(tmp_path):
    r = run(tmp_path, kind="autopilot_decide", acct="acc-eval", env=EVAL, fail=["gemini"])
    assert r["code"] == "busy" and not any(c["via"] == "or" for c in r["calls"])


def test_the_switch_on_restores_the_designed_fallbacks(tmp_path):
    r = run(tmp_path, kind="guide", image=True, fail=["gemini"], env={"OPENROUTER_FOR_USERS": "1"})
    assert r["status"] == 200 and r["calls"][-1]["via"] == "or"
    assert r["calls"][-1]["provider"] == {"zdr": True, "data_collection": "deny"}


def test_an_eval_accounts_pinned_openrouter_call_works_with_the_switch_off(tmp_path):
    r = ev(tmp_path, "autopilot_decide", "openai/gpt-6-luna")
    assert r["status"] == 200 and r["pin"] == "applied: openai/gpt-6-luna"
    assert r["calls"] == [{"via": "or", "model": "openai/gpt-6-luna",
                           "provider": {"zdr": True, "data_collection": "deny"}}]
    assert r["counters"] == ["ai_or_screen"]


def test_a_normal_accounts_pin_header_is_ignored_and_never_reaches_openrouter(tmp_path):
    r = run(tmp_path, kind="autopilot_decide", headers={"x-oculiz-autopilot-model": "openai/gpt-6-luna"}, env=EVAL)
    assert r["pin"] == "ignored: account not listed" and not any(c["via"] == "or" for c in r["calls"])


# -- R8.2: priced per model --------------------------------------------------------------------------------------------
PRICES = {  # OpenRouter's public prices, USD per million tokens (in, out); Flash-Lite there is the reference
    "anthropic/claude-haiku-5.5": (0.10, 0.50), "openai/gpt-6-luna": (0.10, 0.50),
    "openai/gpt-6.1-terra": (1.00, 5.00), "openai/gpt-6.2-sol": (2.00, 10.00),
    "google/gemini-3.5-flash-lite": (0.30, 2.50),
}


def _mult(model: str) -> int:
    import math

    ref_in, ref_out = PRICES["google/gemini-3.5-flash-lite"]
    i, o = PRICES[model]
    return max(1, math.ceil(round(max(i / ref_in, o / ref_out), 6)))


def test_the_multipliers_follow_the_prices(tmp_path):
    table = run(tmp_path, kind="query")["mult"]
    assert {m: table[m] for m in PRICES} == {m: _mult(m) for m in PRICES}
    assert {m: table[m] for m in PRICES} == {"anthropic/claude-haiku-5.5": 1, "openai/gpt-6-luna": 1,
                                            "openai/gpt-6.1-terra": 4, "openai/gpt-6.2-sol": 7,
                                            "google/gemini-3.5-flash-lite": 1}
    assert (table["gemini-flash-lite-latest"], table["gemini-flash-latest"], table["gemini-3.8-flash"]) == (1, 2, 2)


def test_every_pinnable_model_has_a_price(tmp_path):
    table = run(tmp_path, kind="query")["mult"]
    for var in ("AI_MODELS_AUTOPILOT_PINNABLE", "AI_MODELS_FILES_PINNABLE"):
        for m in toml_var(var).split(","):
            assert m.strip() in table, (var, m)


@pytest.mark.parametrize("kind,model,credits", [
    ("autopilot_decide", "openai/gpt-6.1-terra", 4), ("autopilot_decide", "anthropic/claude-haiku-5.5", 1),
    ("autopilot_decide", "openai/gpt-6-luna", 1), ("autopilot_decide", "gemini-flash-latest", 2),
    ("autopilot_decide", "gemini-flash-lite-latest", 1), ("files", "openai/gpt-6.2-sol", 7),
    ("files", "gemini-3.8-flash", 2), ("files", "openai/gpt-6-luna", 1)])
def test_a_pinned_call_is_billed_at_its_models_price(tmp_path, kind, model, credits):
    r = ev(tmp_path, kind, model)
    assert r["status"] == 200 and r["model"] == model and r["credits"] == credits


def test_the_credit_check_uses_the_pinned_price_before_any_call(tmp_path):
    r = ev(tmp_path, "files", "openai/gpt-6.2-sol", usedDay=294)  # 6 left today, sol costs 7
    assert r["status"] == 429 and r["code"] == "daily_cap" and r["calls"] == []


@pytest.mark.parametrize("kind,var", [("autopilot_decide", "AI_MODELS_AUTOPILOT_PINNABLE"),
                                      ("files", "AI_MODELS_FILES_PINNABLE")])
def test_a_pinnable_model_with_no_price_is_refused_not_billed_at_flash(tmp_path, kind, var):
    r = ev(tmp_path, kind, "openai/gpt-unpriced", env={var: toml_var(var) + ",openai/gpt-unpriced"})
    assert r["pin"] == "ignored: no price"
    assert not any(c["model"] == "openai/gpt-unpriced" for c in r["calls"]) and r["credits"] == 1


# -- R8.3: the pinnable lists and Files' OpenRouter pin ------------------------------------------------------------------
def test_the_pinnable_lists_gain_the_candidates():
    ap = toml_var("AI_MODELS_AUTOPILOT_PINNABLE").split(",")
    fi = toml_var("AI_MODELS_FILES_PINNABLE").split(",")
    assert {"anthropic/claude-haiku-5.5", "openai/gpt-6-luna", "openai/gpt-6.1-terra"} <= set(ap)
    assert {"openai/gpt-6.2-sol", "openai/gpt-6-luna", "anthropic/claude-haiku-5.5"} <= set(fi)
    assert {"gemini-flash-lite-latest", "gemini-flash-latest"} <= set(ap)
    assert {"gemini-3.8-flash", "gemini-flash-lite-latest"} <= set(fi)


def test_a_files_pin_with_a_slash_goes_to_openrouter_paid_zero_retention_on_the_same_counter(tmp_path):
    r = ev(tmp_path, "files", "openai/gpt-6.2-sol")
    assert r["pin"] == "applied: openai/gpt-6.2-sol"
    assert r["calls"] == [{"via": "or", "model": "openai/gpt-6.2-sol",
                           "provider": {"zdr": True, "data_collection": "deny"}}]
    assert r["counters"] == ["ai_or_screen"]


def test_a_pinned_files_call_never_falls_back(tmp_path):
    r = ev(tmp_path, "files", "openai/gpt-6-luna", fail=["or"])
    assert r["code"] == "busy" and [c["model"] for c in r["calls"]] == ["openai/gpt-6-luna"]


def test_a_free_model_is_never_a_files_pin(tmp_path):
    r = ev(tmp_path, "files", "google/gemma-4-31b-it:free",
           env={"AI_MODELS_FILES_PINNABLE": toml_var("AI_MODELS_FILES_PINNABLE") + ",google/gemma-4-31b-it:free"})
    assert r["pin"] == "ignored: model not pinnable" and not any(c["via"] == "or" for c in r["calls"])


def test_the_openrouter_counter_caps_a_files_pin(tmp_path):
    r = ev(tmp_path, "files", "openai/gpt-6-luna", **{"global": {"ai_or_screen": 500}})
    assert r["code"] == "busy" and r["reason"] == "budget" and r["calls"] == []


def test_a_pinned_files_call_never_carries_a_picture(tmp_path):
    r = ev(tmp_path, "files", "openai/gpt-6-luna", image=True)
    assert r["code"] == "busy" and r["calls"] == []


def test_no_openrouter_key_means_no_pinned_openrouter_call(tmp_path):
    r = ev(tmp_path, "autopilot_decide", "openai/gpt-6-luna", unset=["OPENROUTER_API_KEY"])
    assert r["code"] == "busy" and r["calls"] == []


# -- R8.5: the eval daily cap ------------------------------------------------------------------------------------------
def test_the_eval_daily_cap_ships_off():
    assert toml_var("EVAL_DAILY_CAP") == ""


def test_off_an_eval_account_keeps_its_plans_cap(tmp_path):
    r = ev(tmp_path, "autopilot_decide", "gemini-flash-lite-latest", usedDay=300)
    assert r["credit"]["daily_cap"] == 300 and r["code"] == "daily_cap"


def test_set_an_eval_account_uses_it(tmp_path):
    r = ev(tmp_path, "autopilot_decide", "gemini-flash-lite-latest", usedDay=300, env={"EVAL_DAILY_CAP": "600"})
    assert r["credit"]["daily_cap"] == 600 and r["status"] == 200


@pytest.mark.parametrize("plan,cap", [("pro", 300), ("max", 800)])
def test_set_nobody_else_changes(tmp_path, plan, cap):
    r = run(tmp_path, kind="query", plan=plan, usedDay=cap, env={**EVAL, "EVAL_DAILY_CAP": "600"})
    assert r["credit"]["daily_cap"] == cap and r["code"] == "daily_cap"


def test_set_the_monthly_allowance_still_applies(tmp_path):
    r = ev(tmp_path, "autopilot_decide", "gemini-flash-lite-latest", usedDay=300, usedMonth=2000,
           env={"EVAL_DAILY_CAP": "600"})
    assert r["code"] == "credit_limit"
