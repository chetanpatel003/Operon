"""R5.4 (UIX-R R5): why a pinned eval call came back "busy", as x-oculiz-busy-reason, for eval accounts only.

The live Flash (flash-min) bake-off got 503 "Oculiz AI is busy" on its first calls. A pinned autopilot_decide call has
no fallback, and a routed kind turns ANY failed upstream reply (400, 404, 429, 5xx, network) into busy, so the
message alone can't say which. Only a pinned call (and only an eval account can pin) now carries the reason:

    upstream_429   the provider's rate limit or quota
    upstream_5xx   the provider failed
    upstream_4xx   the provider refused the request (a model id or a parameter, e.g. a thinking level it won't take)
    network        no answer from the provider
    budget         the service's daily counter for that provider is used up (no call made)
    other          anything else (no provider key)

Never message text. A normal account's busy carries no such header. Run in node with fetch stubbed; offline."""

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
const W = new Function(src + "\nreturn { runPlan, markBusy, busyReason, errorResponse, HttpError };")();
const sc = JSON.parse(process.argv[3]);
const env = { GEMINI_API_KEY: "g" };
globalThis.fetch = async () => {
  if (sc.status === "network") throw new Error("connect failed");
  return new Response("upstream says no", { status: sc.status });
};
(async () => {
  const pin = sc.pinned ? { model: "gemini-flash-latest", thinking: "minimal" } : null;
  let e;
  if (sc.planEmpty) {
    e = W.markBusy(new W.HttpError(503, "Oculiz AI is busy; try again in a bit.", "busy"), pin, sc.planEmpty);
  } else {
    try {
      await W.runPlan(env, [{ model: "gemini-flash-latest", via: "gemini", paid: true, pinned: true }],
                      { messages: [{ role: "user", content: "hi" }] }, { kind: "autopilot_decide", image: false });
    } catch (x) { e = W.markBusy(x, pin); }
  }
  const r = W.errorResponse(e, { url: "https://w.example/ai/v1/chat/completions" });
  console.log(JSON.stringify({ status: r.status, reason: r.headers.get("x-oculiz-busy-reason"), body: await r.json() }));
})();
"""


def run(tmp_path, **sc) -> dict:
    h = tmp_path / "busy.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js"), json.dumps(sc)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("status,reason", [(429, "upstream_429"), (500, "upstream_5xx"), (503, "upstream_5xx"),
                                           (400, "upstream_4xx"), (404, "upstream_4xx"), ("network", "network")])
def test_a_pinned_eval_call_says_why_it_was_busy(tmp_path, status, reason):
    r = run(tmp_path, pinned=True, status=status)
    assert r["status"] == 503 and r["body"]["error"]["code"] == "busy" and r["reason"] == reason
    assert "upstream says no" not in json.dumps(r)  # never the provider's text


@pytest.mark.parametrize("empty", ["budget", "other"])
def test_a_pinned_call_with_no_plan_says_budget_or_other(tmp_path, empty):
    assert run(tmp_path, pinned=True, planEmpty=empty)["reason"] == empty


@pytest.mark.parametrize("status", [429, 400, "network"])
def test_a_normal_accounts_busy_has_no_reason_header(tmp_path, status):
    r = run(tmp_path, pinned=False, status=status)
    assert r["status"] == 503 and r["reason"] is None


def test_the_worker_only_marks_a_pinned_call():
    src = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    calls = [line.strip() for line in src.splitlines() if "markBusy(" in line and "function markBusy" not in line]
    assert calls and all("pin && pin.model ? pin : null" in c for c in calls), calls
