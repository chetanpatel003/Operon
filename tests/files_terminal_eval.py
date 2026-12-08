"""Phase 8 (T7, T11): run the Files terminal eval set (tests/files_eval/prompts.yaml).

    .venv/bin/python tests/files_terminal_eval.py --mode replay                 (offline, both dialects)
    .venv/bin/python tests/files_terminal_eval.py --estimate                    (prompts, calls, credits: no call)
    .venv/bin/python tests/files_terminal_eval.py --mode live --max-credits 220 (by hand only, after an OK)

Live calls go to Oculiz AI only (kind=files), never the user's own keys, and stop cleanly at --max-credits.
Every live reply is saved (eval/files-terminal-replies/live-<label>/) so failures replay offline. Nothing is
opened, quit, installed or downloaded in any mode (files_terminal_harness.Recorders)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402

import files_terminal_harness as harness  # noqa: E402
import home_guard  # noqa: E402

SAVED = ROOT / "eval" / "files-terminal-replies"
CREDITS_PER_CALL = 1.0  # Oculiz AI's files route (Gemini Flash-Lite), as metered by the worker


def estimate(dialects) -> dict:
    budgets = {"rules": 0, "vague": 1, "find_then_decide": 2}
    runs = calls = 0
    for p in harness.load():
        for d in dialects:
            if d in (p.get("skip") or []):
                continue
            runs += 1
            calls += budgets.get(p.get("budget", ""), 1) if p.get("expect", {}).get("profile", "files") == "files" else 1
    return {"prompts": len(harness.load()), "runs": runs, "model": "Oculiz AI, files route (Gemini Flash-Lite)",
            "calls_expected": calls, "credits_expected": round(calls * CREDITS_PER_CALL, 1)}


def live_stream(token: str, budget: dict, label: str):
    def install(mp, calls, r):
        from backend import oculiz_account
        from backend.companion import brain

        mp.setattr(oculiz_account, "get_token", lambda: token)
        real = brain.stream

        async def resolve(choice="auto"):
            return "oculiz_ai", "oculiz-ai"  # never the user's own keys

        async def stream(tool, model, system, messages, image_b64, meter=None, kind=""):
            if tool != "oculiz_ai":
                raise RuntimeError("the Files terminal eval is pinned to Oculiz AI")
            if budget["spent"] >= budget["cap"]:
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
        mp.setattr(brain, "resolve", resolve)
        mp.setattr(brain, "stream", stream)
    return install


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["replay", "live"], default="replay")
    ap.add_argument("--ids", default="", help="comma-separated prompt ids")
    ap.add_argument("--dialect", choices=["both", "bash", "powershell"], default="both")
    ap.add_argument("--max-credits", type=float, default=0.0)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--label", default="run")
    ap.add_argument("--saved", default="", help="replay: a live run's saved replies (e.g. live-t11), no calls")
    a = ap.parse_args(argv)
    dialects = ("bash", "powershell") if a.dialect == "both" else (a.dialect,)
    if a.estimate:
        print(json.dumps(estimate(dialects), indent=1))
        return 0
    stream = None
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
        stream = live_stream(token, {"spent": 0.0, "cap": a.max_credits}, a.label)
        harness.SECRETS[:] = [token]  # every run's traces, logs and replies are scanned for it
    # The home guard (tests/home_guard.py), offline and live: a temp HOME, no real home folder, no opening,
    # speaking, keychain or app launch. The live token was read just above, once, before it went on.
    home_guard.install()
    ids = [x for x in a.ids.split(",") if x] or None
    saved = harness.load_saved(SAVED / a.saved) if a.saved and a.mode == "replay" else None
    results = harness.run_all(a.mode, ids, dialects, mp_factory=pytest.MonkeyPatch.context, model_stream=stream,
                              saved_replies=saved)
    if a.mode == "live":
        where = SAVED / f"live-{a.label}"
        where.mkdir(parents=True, exist_ok=True)
        for r in results:
            (where / f"{r.id}.{r.dialect}.json").write_text(json.dumps({"replies": r.replies}, indent=1) + "\n",
                                                           encoding="utf-8")
    s = harness.summary(results)
    if a.mode == "live":
        s["credits"]["counted_against_cap"] = round(sum(r.credits for r in results), 2)
        s["token_leaks"] = harness.secret_leaks([where, json.dumps(s)])  # the saved replies and this summary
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
