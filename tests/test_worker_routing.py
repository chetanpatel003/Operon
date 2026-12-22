"""F46/F47: Oculiz AI's routes in the worker (routePlan, runPlan in
worker/src/index.js), run in node with fetch and Workers AI stubbed.

  guide (screen)  Gemini direct (Flash-Lite, then Flash) -> OpenRouter paid
                  vision models with zero data retention -> busy
  look (screen)   the same, then Workers AI vision
  query (text)    Workers AI Llama 3.3 70B -> Gemini
  job (tools)     Gemini -> OpenRouter paid (ZDR) -> busy, never Workers AI
  search (F57)    a job's web search: OpenRouter's web plugin, paid, ZDR -> busy
OpenRouter's free models never see a screen. Offline."""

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
const W = new Function(src + "\nreturn { routePlan, runPlan, isFreeModel, BUSY_MESSAGE, DAILY_LIMIT_MESSAGE, HttpError };")();
const toml = require("fs").readFileSync(process.argv[3], "utf8");
const vars = {};
for (const m of toml.matchAll(/^([A-Z_]+)\s*=\s*"([^"]*)"/gm)) vars[m[1]] = m[2];
// the routes' own lists, with the users' switch and Haiku first off unless a scenario sets them (wrangler.toml has both on)
vars.TEAM_DAILY_LIMIT = ""; vars.OPENROUTER_FOR_USERS = "0"; vars.AI_MODELS_FIRST = ""; vars.AI_MODELS_FILES_FIRST = ""; vars.GLOBAL_DAILY_PLAY_SEARCH_ASKS = "0";
const scenario = JSON.parse(process.argv[4]);
// R8.1: these tests check the designed routes, i.e. OPENROUTER_FOR_USERS = "1"; scenario.toml_users keeps
// wrangler.toml's own value (its default, "0": users never reach OpenRouter), tests/test_worker_openrouter_pins.py
const env = { ...vars, ...(scenario.toml_users ? {} : { OPENROUTER_FOR_USERS: "1" }), GEMINI_API_KEY: "g", OPENROUTER_API_KEY: "o", AI: { async run(model) {
  calls.push({ via: "cf", model });
  if ((scenario.fail || []).includes("cf")) throw new Error("4006: daily free allocation used");
  return "data: {\"response\":\"ok\"}\n\n";
} }, ...(scenario.env || {}) };
for (const k of scenario.unset || []) delete env[k];
const calls = [];
globalThis.fetch = async (url, init) => {
  const body = JSON.parse(init.body);
  const via = url.includes("openrouter") ? "or" : "gemini";
  calls.push({ via, model: body.model, provider: body.provider || null, plugins: body.plugins || null });
  const fail = (scenario.fail || []).includes(via) || (scenario.fail || []).includes(body.model);
  return fail ? new Response("quota", { status: scenario.status || 429 }) : new Response("data: ok\n\n", { status: 200 });
};
const image = { messages: [{ role: "user", content: [{ type: "text", text: "x" }, { type: "image_url", image_url: { url: "d" } }] }] };
const text = { messages: [{ role: "user", content: "hi" }] };
const opts = { kind: scenario.kind, image: !!scenario.image, pro: false, wanted: scenario.wanted || null,
  geminiLeft: scenario.geminiLeft !== false, orScreenLeft: scenario.orScreenLeft !== false, freeLeft: true, paidLeft: true,
  searchLeft: scenario.searchLeft !== false };
const plan = scenario.plan || W.routePlan(env, opts);
(async () => {
  let out = { plan: plan.map((p) => `${p.via}:${p.model}`) };
  try {
    const hit = await W.runPlan(env, plan, scenario.image ? image : text, { kind: scenario.kind, image: !!scenario.image });
    out.answered = `${hit.via}:${hit.model}`;
  } catch (e) { out.error = { status: e.status, code: e.code, message: e.message }; }
  out.calls = calls;
  out.free = ["google/gemma-4-31b-it:free", "openrouter/free", "google/gemini-3.5-flash-lite"].map(W.isFreeModel);
  out.busy = W.BUSY_MESSAGE;
  console.log(JSON.stringify(out));
})();
"""


def run(tmp_path, **scenario) -> dict:
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), str(ROOT / "worker" / "wrangler.toml"),
                          json.dumps(scenario)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])  # runPlan logs its failures first


LITE, FLASH = "gemini:gemini-flash-lite-latest", "gemini:gemini-flash-latest"
OR_LITE, OR_FLASH = "or:google/gemini-3.5-flash-lite", "or:google/gemini-3.8-flash"


# -- guide -------------------------------------------------------------------------------
def test_guide_goes_gemini_flash_lite_then_flash_then_openrouter(tmp_path):
    r = run(tmp_path, kind="guide", image=True)
    assert r["plan"] == [LITE, FLASH, OR_LITE, OR_FLASH] and r["answered"] == LITE


def test_guide_falls_back_to_flash_when_flash_lite_is_out_of_quota(tmp_path):
    r = run(tmp_path, kind="guide", image=True, fail=["gemini-flash-lite-latest"])
    assert r["answered"] == FLASH


@pytest.mark.parametrize("status", [429, 400, 500])
def test_guide_falls_back_to_openrouter_with_zero_data_retention(tmp_path, status):
    r = run(tmp_path, kind="guide", image=True, fail=["gemini"], status=status)
    assert r["answered"] == OR_LITE
    or_calls = [c for c in r["calls"] if c["via"] == "or"]
    assert or_calls and all(c["provider"] == {"zdr": True, "data_collection": "deny"} for c in or_calls)


def test_guide_never_uses_workers_ai_and_says_busy_when_both_fail(tmp_path):
    r = run(tmp_path, kind="guide", image=True, fail=["gemini", "or"])
    assert not any(c["via"] == "cf" for c in r["calls"])
    assert r["error"]["status"] == 503 and r["error"]["code"] == "busy"
    assert r["error"]["message"] == "Oculiz AI is busy; try again in a bit."


def test_guide_without_gemini_or_budget_goes_straight_to_openrouter_or_busy(tmp_path):
    assert run(tmp_path, kind="guide", image=True, unset=["GEMINI_API_KEY"])["plan"] == [OR_LITE, OR_FLASH]
    assert run(tmp_path, kind="guide", image=True, geminiLeft=False)["plan"] == [OR_LITE, OR_FLASH]
    r = run(tmp_path, kind="guide", image=True, geminiLeft=False, orScreenLeft=False)
    assert r["plan"] == [] and r["error"]["code"] == "busy"


# -- look ------------------------------------------------------------------------------------
def test_look_goes_gemini_then_openrouter_then_workers_ai_vision(tmp_path):
    r = run(tmp_path, kind="look", image=True)
    assert r["plan"][:4] == [LITE, FLASH, OR_LITE, OR_FLASH]
    assert r["plan"][4] == "cf:@cf/meta/llama-4-scout-17b-16e-instruct"
    r = run(tmp_path, kind="look", image=True, fail=["gemini", "or"])
    assert r["answered"] == "cf:@cf/meta/llama-4-scout-17b-16e-instruct"


def test_an_old_app_screen_call_without_a_kind_routes_as_look(tmp_path):
    r = run(tmp_path, kind="ask", image=True)
    assert r["plan"][:4] == [LITE, FLASH, OR_LITE, OR_FLASH] and r["plan"][4].startswith("cf:")


# -- query -----------------------------------------------------------------------------------
def test_query_goes_workers_ai_llama_then_gemini(tmp_path):
    r = run(tmp_path, kind="query")
    assert r["plan"] == ["cf:@cf/meta/llama-3.3-70b-instruct-fp8-fast", LITE]
    assert r["answered"] == "cf:@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    r = run(tmp_path, kind="query", fail=["cf"])
    assert r["answered"] == LITE


def test_files_turns_go_gemini_flash_lite_then_openrouter_then_busy(tmp_path):
    r = run(tmp_path, kind="files")
    assert r["plan"] == [LITE, OR_LITE, OR_FLASH] and r["answered"] == LITE  # never Workers AI
    r = run(tmp_path, kind="files", fail=["gemini"])
    assert r["answered"] == OR_LITE and r["calls"][-1]["provider"] == {"zdr": True, "data_collection": "deny"}
    r = run(tmp_path, kind="files", fail=["gemini", "or"])
    assert r["error"]["code"] == "busy" and not any(c["via"] == "cf" for c in r["calls"])
    assert run(tmp_path, kind="files", geminiLeft=False, orScreenLeft=False)["plan"] == []


def test_a_picked_model_never_jumps_the_files_route(tmp_path):
    llama = {"via": "cf", "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "mult": 1}
    assert run(tmp_path, kind="files", wanted=llama)["plan"] == [LITE, OR_LITE, OR_FLASH]


# -- job ----------------------------------------------------------------------------------------
def test_jobs_use_tool_capable_models_only(tmp_path):
    r = run(tmp_path, kind="job")
    assert r["plan"] == [LITE, FLASH, OR_LITE, OR_FLASH]  # never Workers AI: it can't call tools
    r = run(tmp_path, kind="job", fail=["gemini"])
    assert r["answered"] == OR_LITE and r["calls"][-1]["provider"]["zdr"] is True


# -- search (F57) -------------------------------------------------------------------------------
def test_a_jobs_web_search_uses_the_openrouter_web_plugin_with_zero_data_retention(tmp_path):
    r = run(tmp_path, kind="search")
    assert r["plan"] == ["or:anthropic/claude-haiku-5.5", OR_LITE] and r["answered"] == r["plan"][0]
    [call] = r["calls"]
    assert call["plugins"] == [{"id": "web", "max_results": 6}]
    assert call["provider"] == {"zdr": True, "data_collection": "deny"}


def test_search_without_a_budget_or_key_is_busy_and_other_routes_never_search(tmp_path):
    for r in (run(tmp_path, kind="search", searchLeft=False), run(tmp_path, kind="search", unset=["OPENROUTER_API_KEY"])):
        assert r["plan"] == [] and r["error"]["code"] == "busy"
    for kind in ("job", "query", "ask"):
        assert all(c.get("plugins") is None for c in run(tmp_path, kind=kind)["calls"])
    r = run(tmp_path, kind="job", fail=["gemini"])
    assert r["calls"][-1]["plugins"] is None


def test_search_has_its_own_switch_and_never_turns_on_the_other_fallbacks(tmp_path):
    r = run(tmp_path, kind="search", toml_users=True)  # wrangler.toml's own "0"
    assert r["plan"] == ["or:anthropic/claude-haiku-5.5", OR_LITE]
    r = run(tmp_path, kind="job", fail=["gemini"], toml_users=True)
    assert all(c["via"] != "or" for c in r["calls"])


def test_the_worker_drops_an_apps_own_plugins_and_marks_a_search():
    src = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    chat = src[src.index("async function aiChat"):src.index("async function runPlan")]
    assert chat.index("delete body.plugins;") < chat.index("runPlan(")
    assert 'if (hit.web) res.headers.set("x-oculiz-search", "web");' in chat
    assert "search: 3," in src  # credits: a search costs more than a question


# -- free models -----------------------------------------------------------------------------
def test_free_openrouter_models_are_refused_for_screens(tmp_path):
    # Even if a free model were configured for screens, it is skipped, never called.
    r = run(tmp_path, kind="guide", image=True, fail=["gemini"],
            env={"AI_MODELS_OR_SCREEN": "google/gemma-4-31b-it:free,google/gemini-3.5-flash-lite"})
    assert r["plan"] == [LITE, FLASH, OR_LITE]
    hand = [{"model": "google/gemma-4-31b-it:free", "via": "or", "paid": False}]
    r = run(tmp_path, kind="look", image=True, plan=hand)
    assert r["calls"] == [] and r["error"]["code"] == "busy"
    assert r["free"] == [True, True, False]


def test_a_picked_model_never_jumps_a_screen_route_unless_it_is_gemini(tmp_path):
    scout = {"via": "cf", "model": "@cf/meta/llama-4-scout-17b-16e-instruct", "mult": 1, "vision": True}
    assert run(tmp_path, kind="look", image=True, wanted=scout)["plan"][0] == LITE
    flash = {"via": "gemini", "model": "gemini-flash-latest", "mult": 2, "vision": True}
    assert run(tmp_path, kind="guide", image=True, wanted=flash)["plan"][:2] == [FLASH, LITE]


def test_main_chat_text_keeps_its_old_line_up(tmp_path):
    r = run(tmp_path, kind="ask")
    assert r["plan"][0].startswith("or:") and r["plan"][0].endswith(":free")  # free models, text only


def test_the_app_names_its_turns_for_the_worker():
    from backend.companion import brain

    assert brain.TURN_KINDS == ("guide", "look", "query", "files")
    loop = (ROOT / "backend" / "companion" / "loop.py").read_text(encoding="utf-8")
    # Part D: the turn's kind comes from its profile, with the Answer lane sent as Look's route
    assert "kind=_kind(tr)" in loop and 'return "look" if name == "answer" else name' in loop


# -- intent (Part C of intent-first routing) ----------------------------------------------------
@pytest.mark.parametrize("image", [True, False])
def test_the_intent_call_goes_gemini_then_paid_zero_retention_openrouter_then_busy(tmp_path, image):
    """x-oculiz-kind: intent, with or without a screenshot: Gemini, then OpenRouter paid with zero data retention, then
    busy. Never Workers AI, never a free model, and a picked model never jumps it."""
    r = run(tmp_path, kind="intent", image=image)
    assert r["plan"] == [LITE, FLASH, OR_LITE, OR_FLASH] and r["answered"] == LITE
    r = run(tmp_path, kind="intent", image=image, fail=["gemini"])
    assert r["answered"] == OR_LITE and r["calls"][-1]["provider"] == {"zdr": True, "data_collection": "deny"}
    r = run(tmp_path, kind="intent", image=image, fail=["gemini", "or"])
    assert r["error"]["code"] == "busy" and not any(c["via"] == "cf" for c in r["calls"])
    llama = {"via": "cf", "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "mult": 1}
    assert run(tmp_path, kind="intent", image=image, wanted=llama)["plan"] == [LITE, FLASH, OR_LITE, OR_FLASH]


def test_the_intent_call_never_reaches_a_free_model_or_workers_ai_even_when_handed_one(tmp_path):
    for plan in ([{"model": "google/gemma-4-31b-it:free", "via": "or", "paid": False}],
                 [{"model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "via": "cf", "paid": False}]):
        r = run(tmp_path, kind="intent", image=True, plan=plan)
        assert "answered" not in r and r["calls"] == []


def test_users_never_reach_openrouter_for_intent_without_the_switch(tmp_path):
    r = run(tmp_path, kind="intent", image=True, toml_users=True)
    assert r["plan"] == [LITE, FLASH]


def test_the_cloud_mirror_counts_an_intent_call_as_one_ask():
    from cloud import ai

    assert ai.WEIGHTS["intent"] == 1.0


# -- Haiku first (Shahbaz, 18 Dec 2026) --------------------------------------------------------------------------------
HAIKU = "or:anthropic/claude-haiku-5.5"
FIRST = {"AI_MODELS_FIRST": "or:anthropic/claude-haiku-5.5,gemini:gemini-flash-lite-latest"}


@pytest.mark.parametrize("kind,image", [("guide", True), ("look", True), ("ask", True), ("ask", False), ("query", False),
                                        ("files", False), ("job", False), ("intent", True), ("autopilot_decide", False),
                                        ("website", False), ("slides", False)])
def test_haiku_goes_first_on_every_route_then_gemini(tmp_path, kind, image):
    r = run(tmp_path, kind=kind, image=image, env=FIRST)
    assert r["plan"][:2] == [HAIKU, LITE] and r["answered"] == HAIKU and len(r["plan"]) == len(set(r["plan"]))
    assert r["calls"][0]["provider"] == {"zdr": True, "data_collection": "deny"}


@pytest.mark.parametrize("kind", ["ask", "query", "files", "job", "website"])
@pytest.mark.parametrize("status", [400, 402, 429, 500])
def test_gemini_answers_when_haiku_fails_whatever_the_error(tmp_path, kind, status):
    assert run(tmp_path, kind=kind, env=FIRST, fail=["or"], status=status)["answered"] == LITE


def test_haiku_first_needs_the_key_the_switch_and_budget(tmp_path):
    plain = run(tmp_path, kind="query")["plan"]
    assert run(tmp_path, kind="query", env=FIRST, toml_users=True)["plan"] == plain
    assert run(tmp_path, kind="query", env=FIRST, orScreenLeft=False)["plan"] == plain
    assert run(tmp_path, kind="query", env=FIRST, unset=["OPENROUTER_API_KEY"])["plan"] == plain


def test_a_model_the_user_picked_still_goes_first(tmp_path):
    r = run(tmp_path, kind="ask", env=FIRST, wanted={"via": "gemini", "model": "gemini-flash-latest", "mult": 2})
    assert r["plan"][0] == FLASH


def test_an_anthropic_model_gets_no_sampling_settings_and_room_to_answer():
    js = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    fn = js[js.index("function forModel"):js.index("async function callModel")]
    assert "const { temperature, top_p, top_k, ...rest } = body" in fn and "max_tokens: body.max_tokens + 1000" in fn
    assert 'request.headers.get("x-oculiz-picked") !== "1"' in js


def test_web_search_is_on():
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    assert 'GLOBAL_DAILY_SEARCH_ASKS = "300"' in toml and 'AI_MODELS_OR_SEARCH = "anthropic/claude-haiku-5.5,' in toml


def test_only_the_team_gets_the_team_limit(tmp_path):
    """Shahbaz, 18 Dec 2026: the founders test with more; everyone else keeps their plan's limits."""
    import subprocess

    js = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    cut = lambda a, b: js[js.index(a):js.index(b, js.index(a))]  # noqa: E731
    code = ("const num = (v, d) => (v === undefined || v === '' || isNaN(Number(v)) ? d : Number(v));\n"
            "const day = () => 'd', month = () => 'm', nextReset = () => '';\n"
            + cut("const PLAN_CREDITS", "const CREDIT_COSTS") + cut("function planOf", "\n}\n") + "\n}\n"
            + cut("function isEvalAccount", "\n}\n") + "\n}\n" + cut("function teamLimit", "\n}\n") + "\n}\n"
            + cut("function creditFrom", "\n}\n") + "\n}\n" + """
const env = { TEAM_EMAILS: "Boss@x.test, two@x.test", TEAM_DAILY_LIMIT: "3000", PRO_MONTHLY_CREDITS: "2000", PRO_DAILY_CAP: "300" };
const of = (email, e = env) => { const c = creditFrom(e, { id: "1", email, plan: "pro" }, {}); return [teamLimit(e, { email }), c.credits_limit, c.daily_cap]; };
console.log(JSON.stringify([of("boss@x.test"), of("user@x.test"), of(""), of("boss@x.test", { ...env, TEAM_DAILY_LIMIT: "" })]));
""")
    f = tmp_path / "t.mjs"
    f.write_text(code, encoding="utf-8")
    out = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    plan = [0, 2000, 300]
    assert json.loads(out.stdout) == [[3000, 90000, 3000], plan, plan, plan]


# -- Files first (model test, 22 Dec 2026) ------------------------------------------------------------------------------
G38 = "or:google/gemini-3.8-flash"
FILES_FIRST = {**FIRST, "AI_MODELS_FILES_FIRST": "or:google/gemini-3.8-flash,or:anthropic/claude-haiku-5.5,gemini:gemini-flash-lite-latest"}


def test_files_puts_gemini_3_8_flash_first_then_haiku(tmp_path):
    r = run(tmp_path, kind="files", env=FILES_FIRST)
    assert r["plan"][:3] == [G38, HAIKU, LITE] and r["answered"] == G38 and len(r["plan"]) == len(set(r["plan"]))
    assert run(tmp_path, kind="files", env=FILES_FIRST, fail=["or"])["answered"] == LITE


@pytest.mark.parametrize("kind,image", [("query", False), ("job", False), ("intent", True), ("look", True)])
def test_only_files_reads_the_files_first_list(tmp_path, kind, image):
    assert run(tmp_path, kind=kind, image=image, env=FILES_FIRST)["plan"][:2] == [HAIKU, LITE]


def test_wrangler_files_first_and_the_stronger_planner():
    import re

    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    v = dict(re.findall(r'^([A-Z_]+)\s*=\s*"([^"]*)"', toml, re.M))
    assert v["AI_MODELS_FILES_FIRST"].split(",")[:2] == ["or:google/gemini-3.8-flash", "or:anthropic/claude-haiku-5.5"]
    assert v["AI_MODELS_ENGINE_HARD_CHAIN"].split(",")[0] == "or:anthropic/claude-sonnet-5.5"
    mult = dict(x.split("=") for x in v["AI_MODEL_MULT"].split(","))
    assert mult["anthropic/claude-sonnet-5.5"] == "7" and mult["google/gemini-3.8-flash"] == "3"
