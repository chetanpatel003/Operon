"""22 Dec 2026: Oculiz listens through Deepgram (POST /ai/listen on the worker), in node with D1 and fetch stubbed.
The key stays on the server, Deepgram is told not to train on the audio, the limits hold, and key terms go along.
Offline: nothing is called."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
const src = require("fs").readFileSync(process.argv[2], "utf8").replace("export default {", "const __default = {")
  .replace(/^import .*from "\.\/mail\.js";/m, "const sendWelcome = async () => {}, sendPendingWelcomes = async () => {};");
const W = new Function(src + "\nreturn { route, sha256, day };")();
const toml = require("fs").readFileSync(process.argv[3], "utf8");
const vars = {};
for (const m of toml.matchAll(/^([A-Z_]+)\s*=\s*"([^"]*)"/gm)) vars[m[1]] = m[2];
const sc = JSON.parse(process.argv[4]);
(async () => {
  const good = await W.sha256("good-token");
  const answer = (sql, args) => {
    if (sql.includes("FROM tokens t JOIN accounts")) return args[0] === good ? [{ id: "acc1", plan: "pro", email: "x" }] : [];
    if (sql.includes("FROM global_usage")) return [{ kind: "listen_s", count: sc.globalS || 0 }];
    if (sql.includes("FROM usage") && sql.includes("kind IN")) return [{ kind: "listen_s", count: sc.ownS || 0 }];
    return [];
  };
  const bumped = [];
  const stmt = (sql) => ({ sql, args: [], bind(...a) { this.args = a; return this; },
    async first() { return answer(this.sql, this.args)[0] || null; }, async all() { return { results: answer(this.sql, this.args) }; },
    async run() { return {}; } });
  const DB = { prepare: stmt, async batch(ss) {
    for (const s of ss) if (s.sql.startsWith("INSERT INTO usage")) bumped.push(s.args);
    return ss.map((s) => ({ results: answer(s.sql, s.args) })); } };
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), auth: init.headers.Authorization });
    if (sc.fail) throw new Error("down");
    if (sc.rejectTerms && String(url).includes("keyterm")) return new Response("{}", { status: 400 });
    return new Response(JSON.stringify({ results: { channels: [{ alternatives: [{ transcript: "send it to Bitchless Bros", confidence: 0.97 }] }] } }), { status: 200 });
  };
  const env = Object.create({ ...vars, DB, ...(sc.key === false ? {} : { DEEPGRAM_API_KEY: "dg-secret" }) });
  const waits = [];
  env.ctx = { waitUntil(p) { waits.push(p); } };
  const body = new Uint8Array(sc.bytes ?? (44 + 32000 * 2));
  const req = new Request("https://w/ai/listen?language=" + (sc.lang || "multi") + "&keyterm=Bitchless%20Bros&keyterm=WhatsApp",
    { method: "POST", body, headers: sc.token === false ? {} : { authorization: "Bearer good-token" } });
  let status, out;
  try { const r = await W.route(req, env); status = r.status; out = await r.json(); }
  catch (e) { status = e.status; out = { code: e.code }; }
  await Promise.all(waits);
  console.log(JSON.stringify({ status, out, calls, bumped }));
})();
"""


def run(tmp_path, **sc):
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    p = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), str(ROOT / "worker" / "wrangler.toml"),
                        json.dumps(sc)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_a_clip_is_heard_by_deepgram_with_the_key_terms(tmp_path):
    r = run(tmp_path)
    assert r["status"] == 200 and r["out"] == {"text": "send it to Bitchless Bros", "confidence": 0.97, "seconds": 2}
    (call,) = r["calls"]
    assert call["url"].startswith("https://api.deepgram.com/v1/listen?") and call["auth"] == "Token dg-secret"
    for part in ("model=nova-3", "mip_opt_out=true", "smart_format=true", "language=multi", "keyterm=Bitchless+Bros",
                 "keyterm=WhatsApp"):
        assert part in call["url"]
    assert r["bumped"] and r["bumped"][0][2:] == ["listen_s", 2]  # the account's seconds today


def test_the_key_never_goes_back_to_the_app(tmp_path):
    assert "dg-secret" not in json.dumps(run(tmp_path)["out"])


def test_a_model_that_refuses_key_terms_is_asked_again_without_them(tmp_path):
    r = run(tmp_path, rejectTerms=True)
    assert r["status"] == 200 and len(r["calls"]) == 2 and "keyterm" not in r["calls"][1]["url"]


@pytest.mark.parametrize("sc,status,code", [({"key": False}, 503, "off"), ({"token": False}, 401, "signed_out"),
                                            ({"ownS": 3600}, 429, "limit"), ({"globalS": 72000}, 503, "busy"),
                                            ({"bytes": 100}, 400, "bad_audio"), ({"fail": True}, 503, "busy")])
def test_limits_and_failures_say_so_and_the_app_uses_whisper(tmp_path, sc, status, code):
    r = run(tmp_path, **sc)
    assert (r["status"], r["out"].get("code") or r["out"].get("error", {}).get("code")) == (status, code)


def test_an_odd_language_becomes_multi(tmp_path):
    assert "language=multi" in run(tmp_path, lang="en%3Bdrop%20table")["calls"][0]["url"]


def test_the_cloudflare_limit_still_fits_the_new_secret():
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    n = sum(1 for line in toml.splitlines() if line[:1].isupper() and " = " in line)
    assert n <= 55  # + 9 secrets (DEEPGRAM_API_KEY the ninth) = 64, Cloudflare's limit
