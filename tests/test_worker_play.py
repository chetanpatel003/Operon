"""PR D1: the worker's POST /ai/play (worker/src/index.js aiPlay), run in node with fetch and D1 stubbed. No network."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")

HARNESS = r"""
const src = require("fs").readFileSync(process.argv[2], "utf8").replace("export default {", "const __default = {")
  // the welcome-email module (./mail.js) is not under test here: stand-ins for what index.js imports from it
  .replace(/^import .*from "\.\/mail\.js";/m, "const sendWelcome = async () => {}, sendPendingWelcomes = async () => {};");
const W = new Function(src + "\nreturn { aiPlay, sha256, day, month };")();
const toml = require("fs").readFileSync(process.argv[3], "utf8");
const vars = {};
for (const m of toml.matchAll(/^([A-Z_]+)\s*=\s*"([^"]*)"/gm)) vars[m[1]] = m[2];
// the routes' own lists, with the users' switch and Haiku first off unless a scenario sets them (wrangler.toml has both on)
vars.TEAM_DAILY_LIMIT = ""; vars.OPENROUTER_FOR_USERS = "0"; vars.AI_MODELS_FIRST = ""; vars.GLOBAL_DAILY_PLAY_SEARCH_ASKS = "0";
const sc = JSON.parse(process.argv[4]);
const calls = [], bumps = [];
(async () => {
  const good = await W.sha256("good-token");
  const answer = (sql, args) => {
    if (sql.includes("FROM tokens t JOIN accounts")) return args[0] === good ? [{ id: "acc1", plan: "pro", email: "x" }] : [];
    if (sql.includes("FROM usage") && sql.includes("'credits'")) return [{ period: W.day(), count: sc.usedDay || 0 }];
    if (sql.includes("FROM global_usage")) return Object.entries(sc.global || {}).map(([kind, count]) => ({ kind, count }));
    if (sql.includes("FROM usage WHERE account_id = ? AND period = ? AND kind = ?")) return args[2] === "play" ? [{ count: sc.playUsed || 0 }] : [];
    return [];
  };
  const stmt = (sql) => ({ sql, args: [], bind(...a) { this.args = a; return this; },
    async first() { return answer(this.sql, this.args)[0] || null; },
    async all() { return { results: answer(this.sql, this.args) }; }, async run() { return {}; } });
  const DB = { prepare: stmt, async batch(ss) {
    for (const s of ss) if (/^\s*INSERT/i.test(s.sql)) bumps.push([s.args[0], s.args[2], s.args[3], s.args[1]]);
    return ss.map((s) => ({ results: answer(s.sql, s.args) }));
  } };
  const J = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
  globalThis.fetch = async (url, init) => {
    url = String(url);
    if (url.includes("googleapis")) { calls.push("yt"); return sc.yt === "quota"
      ? J({ error: { errors: [{ reason: "quotaExceeded" }] } }, 403) : J({ items: sc.yt ? [{ id: { videoId: sc.yt } }] : [] }); }
    if (url.includes("accounts.spotify")) { calls.push("sp_token"); return J({ access_token: "t", expires_in: 3600 }); }
    if (url.includes("api.spotify")) { calls.push("sp"); return J({ tracks: { items: sc.sp ? [{ id: sc.sp }] : [] } }); }
    if (url.includes("openrouter")) {
      const b = JSON.parse(init.body); calls.push("or:" + JSON.stringify(b.plugins) + ":" + JSON.stringify(b.provider || {}));
      return J({ choices: [{ message: { content: sc.prose || "", annotations: (sc.cites || []).map((u) => ({ type: "url_citation", url_citation: { url: u } })) } }] });
    }
    calls.push("other:" + url); return J({}, 500);
  };
  const env = Object.create({ ...vars, ...(sc.vars || {}), DB, OPENROUTER_API_KEY: "o", ...(sc.secrets || {}) });
  const waits = [];
  env.ctx = { waitUntil(p) { waits.push(p); } };
  const out = {};
  try {
    const r = await W.aiPlay(new Request("https://w/ai/play", { method: "POST",
      headers: { authorization: "Bearer " + (sc.token || "good-token") }, body: JSON.stringify(sc.body) }), env);
    out.status = r.status; out.body = await r.json();
  } catch (e) { out.status = e.status; out.code = e.code; }
  await Promise.all(waits);
  out.calls = calls; out.bumps = bumps;
  console.log(JSON.stringify(out));
})();
"""

YT = {"YOUTUBE_API_KEY": "k"}
SP = {"SPOTIFY_CLIENT_ID": "i", "SPOTIFY_CLIENT_SECRET": "s"}
VID = "dQw4w9WgXcQ"
TRACK = "4uLU6hMCjMI75M1A2tKUQC"


def run(tmp_path, **sc) -> dict:
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    sc.setdefault("body", {"site": "youtube", "q": "spider man trailer"})
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), str(ROOT / "worker" / "wrangler.toml"),
                          json.dumps(sc)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def credits_spent(r):
    """Credits taken today (a monthly plan also counts them against the month: the same credits)."""
    return sum(b[2] for b in r["bumps"] if b[1] == "credits" and len(str(b[3])) == 10)


def test_youtube_api_first_costs_nothing(tmp_path):
    r = run(tmp_path, secrets=YT, yt=VID)
    assert r["status"] == 200 and r["body"] == {"url": f"https://www.youtube.com/watch?v={VID}", "via": "yt_api", "credits": 0}
    assert r["calls"] == ["yt"] and credits_spent(r) == 0
    assert ["_service", "yt_api", 1] in [b[:3] for b in r["bumps"]]


def test_spotify_api_with_client_credentials(tmp_path):
    r = run(tmp_path, secrets=SP, sp=TRACK, body={"site": "spotify", "q": "blinding lights"})
    assert r["status"] == 200 and r["body"]["url"] == f"https://open.spotify.com/track/{TRACK}" and r["body"]["via"] == "sp_api"
    assert r["calls"] == ["sp_token", "sp"] and credits_spent(r) == 0


def test_all_off_by_default_no_call_at_all(tmp_path):
    """No API keys and the play search cap "0" (wrangler.toml): nothing is called, 404 "off"; the app opens results."""
    r = run(tmp_path)
    assert r["status"] == 404 and r["body"]["reason"] == "off" and r["calls"] == [] and credits_spent(r) == 0


def test_openrouter_for_users_doesnt_switch_play_search_on(tmp_path):
    r = run(tmp_path, vars={"OPENROUTER_FOR_USERS": "1"})
    assert r["status"] == 404 and r["calls"] == []


def test_the_paid_search_takes_a_cited_playable_link_only_and_charges_3(tmp_path):
    r = run(tmp_path, vars={"GLOBAL_DAILY_PLAY_SEARCH_ASKS": "50"},
            prose=f"Here: https://www.youtube.com/watch?v=AAAAAAAAAAA",  # the model's own words: never used
            cites=["https://www.imdb.com/title/x", f"https://youtu.be/{VID}"])
    assert r["status"] == 200 and r["body"] == {"url": f"https://youtu.be/{VID}", "via": "search", "credits": 3}
    assert r["calls"] == ['or:[{"id":"web","max_results":3}]:{"zdr":true,"data_collection":"deny"}']
    assert credits_spent(r) == 3 and ["_service", "ai_play", 1] in [b[:3] for b in r["bumps"]]


def test_a_paid_search_with_no_playable_citation_charges_nothing(tmp_path):
    r = run(tmp_path, vars={"GLOBAL_DAILY_PLAY_SEARCH_ASKS": "50"},
            prose=f"https://www.youtube.com/watch?v={VID}", cites=["https://www.youtube.com/results?search_query=x"])
    assert r["status"] == 404 and r["body"]["reason"] == "none" and credits_spent(r) == 0


def test_youtube_quota_closes_its_step_for_the_day_and_falls_back(tmp_path):
    r = run(tmp_path, secrets=YT, yt="quota", vars={"GLOBAL_DAILY_PLAY_SEARCH_ASKS": "50"}, cites=[f"https://youtu.be/{VID}"])
    assert r["body"]["via"] == "search" and ["_service", "yt_api", 95] in [b[:3] for b in r["bumps"]]


def test_caps_are_respected(tmp_path):
    r = run(tmp_path, secrets=YT, yt=VID, **{"global": {"yt_api": 95}})
    assert r["status"] == 404 and r["calls"] == []
    r = run(tmp_path, vars={"GLOBAL_DAILY_PLAY_SEARCH_ASKS": "50"}, cites=[f"https://youtu.be/{VID}"],
            **{"global": {"ai_play": 50}})
    assert r["status"] == 404 and r["calls"] == []


def test_signed_out_and_bad_requests(tmp_path):
    assert run(tmp_path, token="nope", secrets=YT, yt=VID)["status"] == 401
    assert run(tmp_path, secrets=YT, body={"site": "netflix", "q": "x"})["status"] == 400
    assert run(tmp_path, secrets=YT, body={"site": "youtube", "q": "  "})["status"] == 400


def test_no_credits_left_blocks_the_paid_search_only(tmp_path):
    r = run(tmp_path, vars={"GLOBAL_DAILY_PLAY_SEARCH_ASKS": "50"}, usedDay=10**6, cites=[f"https://youtu.be/{VID}"])
    assert r["status"] == 429 and r["calls"] == []
    r = run(tmp_path, secrets=YT, yt=VID, usedDay=10**6)  # the free API step still works
    assert r["status"] == 200 and r["body"]["via"] == "yt_api"


# -- review of #57: a per-account daily limit, a miss counts --------------------------------------------------------
def plays_counted(r):
    return sum(b[2] for b in r["bumps"] if b[0] == "acc1" and b[1] == "play")


def test_the_31st_request_of_the_day_is_refused_with_no_upstream_call(tmp_path):
    r = run(tmp_path, secrets=YT, yt=VID, playUsed=30)
    assert r["status"] == 429 and r["body"]["reason"] == "limit" and r["calls"] == [] and plays_counted(r) == 0
    r = run(tmp_path, secrets=YT, yt=VID, playUsed=29)
    assert r["status"] == 200 and plays_counted(r) == 1


def test_a_miss_counts_and_nothing_tried_doesnt(tmp_path):
    r = run(tmp_path, secrets=YT)  # the API found nothing
    assert r["status"] == 404 and r["body"]["reason"] == "none" and plays_counted(r) == 1
    r = run(tmp_path, secrets=YT, yt=VID, vars={"GLOBAL_DAILY_PLAY_SEARCH_ASKS": "50"})  # a hit: one count, not two
    assert plays_counted(r) == 1
    r = run(tmp_path)  # every step off: no lookup reached
    assert r["status"] == 404 and plays_counted(r) == 0


def test_the_limit_is_a_var(tmp_path):
    r = run(tmp_path, secrets=YT, yt=VID, playUsed=30, vars={"PLAY_PER_ACCOUNT_PER_DAY": "100"})
    assert r["status"] == 200
