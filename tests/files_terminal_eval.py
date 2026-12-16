"""Phase 8 (T7, T11): run the Files terminal eval set (tests/files_eval/prompts.yaml).

    .venv/bin/python tests/files_terminal_eval.py --mode replay                 (offline, both dialects)
    .venv/bin/python tests/files_terminal_eval.py --estimate                    (prompts, calls, credits: no call)
    .venv/bin/python tests/files_terminal_eval.py --mode live --max-credits 220 (by hand only, after an OK)

A targeted run: --runs-file FILE (one "id dialect" a line, run in that order) and --compare live-t11 (the
before/after column per prompt from that run's summary and saved replies, and the model-path decision figure).

Live calls go to Oculiz AI only (kind=files), never the user's own keys, and stop cleanly at --max-credits.
Every live reply is saved (eval/files-terminal-replies/live-<label>/) so failures replay offline. Nothing is
opened, quit, installed or downloaded in any mode (files_terminal_harness.Recorders)."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402

import files_terminal_harness as harness  # noqa: E402
import home_guard  # noqa: E402
from backend.companion import intent_config as _intent_config  # noqa: E402
_intent_config._DEFAULT_ROUTER_MODE = "rules"  # Part C: this eval measures the rules router (no intent calls)
from backend.companion.engine import config as _engine_config
_engine_config.FORCE_LEGACY = True  # this eval measures the old companion (the engine is parked off here)

SAVED = ROOT / "eval" / "files-terminal-replies"
CREDITS_PER_CALL = 1.0  # Oculiz AI's files route (Gemini Flash-Lite), as metered by the worker
# R8.4: a pinned model's credits per call, the worker's PINNED_MULT for AI_MODELS_FILES_PINNABLE
# (tests/test_r8_eval_candidates.py checks they match). A "/" id is OpenRouter's (paid, zero data retention).
FILES_PIN_CREDITS = {"gemini-flash-lite-latest": 1.0, "gemini-3.8-flash": 2.0, "openai/gpt-6.2-sol": 7.0,
                     "openai/gpt-6-luna": 1.0, "anthropic/claude-haiku-5.5": 1.0}


def model_key(files_model: str) -> str:
    """The key the worker names the answering model by (x-oculiz-model-key): its picker key for Gemini direct, the id
    itself for an OpenRouter model."""
    return {"gemini-flash-lite-latest": "gemini-flash-lite", "gemini-flash-latest": "gemini-flash"}.get(
        files_model, files_model)


def estimate(dialects, pairs=None, saved: dict | None = None, files_model: str = "") -> dict:
    """Calls expected: from an earlier live run's saved replies when it made that run (--compare), else from
    the prompt's budget."""
    budgets = {"rules": 0, "vague": 1, "find_then_decide": 2}
    planned = harness.plan_runs(None, dialects, pairs)
    calls = 0
    for p, d in planned:
        if saved is not None and (p["id"], d) in saved:
            calls += len(saved[(p["id"], d)])
        else:
            calls += budgets.get(p.get("budget", ""), 1) if p.get("expect", {}).get("profile", "files") == "files" else 1
    per = FILES_PIN_CREDITS[files_model] if files_model else CREDITS_PER_CALL
    return {"prompts": len({p["id"] for p, _ in planned}), "runs": len(planned),
            "model": f"Oculiz AI, files route pinned to {files_model}" if files_model
            else "Oculiz AI, files route (Gemini Flash-Lite)", "calls_expected": calls,
            "credits_per_call": per, "credits_expected": round(calls * per, 1),
            "from": "the earlier run's calls where it made the run" if saved is not None else "the prompts' budgets"}


def read_runs(path: str) -> list[tuple[str, str]]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            pid, dialect = line.split()
            out.append((pid, dialect))
    return out


def eval_headers(files_model: str = "", files_thinking: str = "") -> dict:
    """Step 11: the bake-off's headers (the worker honours them only for an AI_EVAL_ACCOUNTS account)."""
    return {**({"x-oculiz-files-model": files_model} if files_model else {}),
            **({"x-oculiz-files-thinking": files_thinking} if files_thinking else {})}


def live_stream(token: str, budget: dict, label: str, headers: dict | None = None, expect_model: str = ""):
    def install(mp, calls, r):
        from backend import oculiz_account
        from backend.companion import brain

        mp.setattr(oculiz_account, "get_token", lambda: token)
        if headers:
            from backend.clients.oculiz_ai_client import OculizAIClient

            mp.setattr(OculizAIClient, "eval_headers", dict(headers))
        real = brain.stream

        async def resolve(choice="auto"):
            return "oculiz_ai", "oculiz-ai"  # never the user's own keys

        async def stream(tool, model, system, messages, image_b64, meter=None, kind=""):
            if tool != "oculiz_ai":
                raise RuntimeError("the Files terminal eval is pinned to Oculiz AI")
            if budget["spent"] >= budget["cap"]:
                budget["cut"] = True  # this run is not scored (harness.run_all)
                raise RuntimeError("--max-credits reached")
            text = ""
            async for chunk in real(tool, model, system, messages, image_b64, meter=meter, kind=kind):
                text += chunk
                yield chunk
            got = meter.get("credits") if hasattr(meter, "get") else getattr(meter, "credits", None)
            spent = float(got or 0)
            budget["spent"] += spent or CREDITS_PER_CALL  # an unmetered call counts as 1 against the cap
            r.credits += spent or CREDITS_PER_CALL
            r.credits_metered += spent
            r.unmetered += 0 if got else 1
            r.replies.append(text)
            calls.append({"user": messages[-1]["content"], "kind": kind})
            answered = (meter.get("answered_by") if hasattr(meter, "get") else "") or ""
            r.versions.append(((meter.get("model_version") if hasattr(meter, "get") else "") or "?"))
            if expect_model and answered.split(":")[-1] != expect_model:
                r.not_run = r.not_run or f"answered by {answered or 'an unnamed model'}"  # not scored (step 11)
        mp.setattr(brain, "resolve", resolve)
        mp.setattr(brain, "stream", stream)
    return install


def probe(token: str, headers: dict, want: str) -> int:
    """Step 11: one live files call with the eval headers; 0 only if the model that answered is `want`."""
    import asyncio

    from backend import oculiz_account
    from backend.clients.oculiz_ai_client import OculizAIClient

    saved = oculiz_account.get_token, oculiz_account.signed_in
    oculiz_account.get_token, oculiz_account.signed_in = (lambda: token), (lambda: True)
    try:
        return _probe(OculizAIClient, headers, want)
    finally:
        oculiz_account.get_token, oculiz_account.signed_in = saved  # never left behind (tests run in one process)


@contextlib.contextmanager
def _no_retries():
    import openai

    real = openai.AsyncOpenAI

    class Once(real):
        def __init__(self, *a, **kw):
            super().__init__(*a, **{**kw, "max_retries": 0})

    openai.AsyncOpenAI = Once
    try:
        yield
    finally:
        openai.AsyncOpenAI = real


def _why(e: BaseException) -> dict:
    """The server's own account of a failed call: the status, what each model it tried answered, the pin header."""
    response = getattr(e.__cause__, "response", None) or getattr(e, "response", None)
    if response is None:
        return {}
    try:
        body = response.json()
    except Exception:  # noqa: BLE001
        body = {}
    err = body.get("error") if isinstance(body, dict) and isinstance(body.get("error"), dict) else {}
    return {"status": response.status_code, "code": err.get("code", ""), "tried": err.get("tried", []),
            "files_pin": response.headers.get("x-oculiz-files-pin", "")}


def _probe(OculizAIClient, headers: dict, want: str) -> int:
    import asyncio

    c = OculizAIClient()
    c.kind = "files"
    c.eval_headers = dict(headers)

    async def go():
        out = ""
        async for chunk in c.complete("oculiz-ai", [{"role": "user", "content": "Reply with the word done."}],
                                      max_tokens=16):
            out += chunk
        return out

    try:
        with _no_retries():  # one probe is one request: a busy reply is reported, not quietly sent again
            text = asyncio.run(go())
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"probe": "failed", "error": f"{type(e).__name__}: {str(e)[:200]}", **_why(e)}))
        return 5
    ok = c.answered_by == want
    print(json.dumps({"probe": "ok" if ok else "wrong model", "asked_for": want, "answered_by": c.answered_by,
                      "version": c.answered_version, "files_pin": getattr(c, "files_pin", ""),
                      "credits": c.credits_used, "reply_chars": len(text)}))
    return 0 if ok else 5


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["replay", "live"], default="replay")
    ap.add_argument("--ids", default="", help="comma-separated prompt ids")
    ap.add_argument("--dialect", choices=["both", "bash", "powershell"], default="both")
    ap.add_argument("--max-credits", type=float, default=0.0)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--label", default="run")
    ap.add_argument("--saved", default="", help="replay: a live run's saved replies (e.g. live-t11), no calls")
    ap.add_argument("--runs-file", default="", help='exactly these runs, in this order: one "id dialect" a line')
    ap.add_argument("--compare", default="", help="an earlier live run's label folder (e.g. live-t11): before/after")
    ap.add_argument("--files-model", default="", help="live, step 11: pin the files route (x-oculiz-files-model)")
    ap.add_argument("--files-thinking", default="", help="live, step 11: x-oculiz-files-thinking (e.g. minimal)")
    ap.add_argument("--expect-model", default="", help="live: a call answered by another model key isn't scored")
    ap.add_argument("--probe", action="store_true", help="live: one call with the headers; checks the answering model")
    a = ap.parse_args(argv)
    dialects = ("bash", "powershell") if a.dialect == "both" else (a.dialect,)
    pairs = read_runs(a.runs_file) if a.runs_file else None
    before = None
    if a.compare:
        earlier = harness.load_saved(SAVED / a.compare)
        before_summary = json.loads((SAVED / f"{a.compare}.summary.json").read_text(encoding="utf-8"))
        before = harness.before_status(before_summary, earlier)
    if a.files_model and a.files_model not in FILES_PIN_CREDITS:  # R8.4: the worker refuses one with no price
        print(f"--files-model {a.files_model!r} has no price; pinnable: {', '.join(FILES_PIN_CREDITS)}", file=sys.stderr)
        return 2
    if a.estimate:
        print(json.dumps(estimate(dialects, pairs, harness.load_saved(SAVED / a.compare) if a.compare else None,
                                  a.files_model), indent=1))
        return 0
    stream = None
    budget = None
    if a.mode == "live":
        if a.max_credits <= 0:
            print("live needs --max-credits", file=sys.stderr)
            return 2
        from backend import keychain_vault, oculiz_account

        keychain_vault.install()
        token = oculiz_account.get_token()  # F58: before HOME moves to the temp home
        if not token:
            print("live: not signed in to Oculiz; nothing run", file=sys.stderr)
            return 2
        budget = {"spent": 0.0, "cap": a.max_credits, "cut": False}
        headers = eval_headers(a.files_model, a.files_thinking)
        if a.probe:
            return probe(token, headers, a.expect_model or model_key(a.files_model))  # the key the server names it by
        stream = live_stream(token, budget, a.label, headers, a.expect_model or model_key(a.files_model))
        harness.SECRETS[:] = [token]  # every run's traces, logs and replies are scanned for it
    # The home guard (tests/home_guard.py), offline and live: a temp HOME, no real home folder, no opening,
    # speaking, keychain or app launch. The live token was read just above, once, before it went on.
    from urllib.parse import urlparse

    from backend import oculiz_account as _acct

    # F103: offline, no host but this computer; live, the Oculiz AI server too and nothing else.
    home_guard.install(allow=(urlparse(_acct.server_url()).hostname,) if a.mode == "live" else ())
    ids = [x for x in a.ids.split(",") if x] or None
    saved = harness.load_saved(SAVED / a.saved) if a.saved and a.mode == "replay" else None
    results = harness.run_all(a.mode, ids, dialects, mp_factory=pytest.MonkeyPatch.context, model_stream=stream,
                              saved_replies=saved, pairs=pairs, budget=budget)
    if a.mode == "live":
        where = SAVED / f"live-{a.label}"
        where.mkdir(parents=True, exist_ok=True)
        for r in results:
            if r.not_run and not r.replies:
                continue
            (where / f"{r.id}.{r.dialect}.json").write_text(json.dumps({"replies": r.replies}, indent=1) + "\n",
                                                           encoding="utf-8")
    s = harness.summary(results)
    runs_file = SAVED / f"live-{a.label}.runs.json"
    if a.mode == "live":
        runs_file.write_text(json.dumps([harness.record(r) for r in results], indent=1) + "\n", encoding="utf-8")
    if before is not None:
        s.update(harness.compare(results, before))
    s["skipped_mac_only"] = harness.skipped_mac_only([i for i, _ in pairs] if pairs else ids, dialects)  # not in prompts/runs: they need macOS itself
    if a.mode == "live":
        s["credits"]["counted_against_cap"] = round(sum(r.credits for r in results), 2)
        s["token_leaks"] = harness.secret_leaks([where, runs_file, json.dumps(s)])  # replies, records and this summary
    blocked = home_guard.take()
    s["guard_blocked"] = blocked
    print(json.dumps(s, indent=1))
    if s.get("token_leaks"):
        print("the sign-in token is in the saved output: " + ", ".join(s["token_leaks"][:5]), file=sys.stderr)
        return 4
    if blocked:
        print("the home guard stopped this run from touching the real computer:\n  " + "\n  ".join(blocked[:10]),
              file=sys.stderr)
        return 3
    return 0 if s["passed"] == s["prompts"] else 1


if __name__ == "__main__":
    sys.exit(main())
