"""F105/F106 step f: the context eval. About 30 multi-turn scripts (tests/eval/context_scripts.yaml) through the real
session, offline: a scripted model, the fake brain, a simulated user and a fake task clock (tests/context_harness.py).

Each turn is scored on whether it used the right task (the script's letters: a letter's first turn starts a new
task, its later turns are that task), plus the script's own checks (another task's files never in the prompt, the
card's words, files on disk after). Reported: scripts and turns right, and how many turns needed the model label
(the word rules couldn't place them; under the fake brain no label is answered). It never makes a model call.

    .venv/bin/python tests/context_eval.py            # every script, a JSON summary
    .venv/bin/python tests/context_eval.py --ids k01-back-by-object,u02-undo-an-older-task-asks
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

for p in (str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import run_tmp  # noqa: E402,F401  F88: every temp folder inside this run's folder

import yaml  # noqa: E402

SCRIPTS = Path(__file__).with_name("eval") / "context_scripts.yaml"
LABEL_MAX = 0.10  # the model label on at most 10% of turns


@dataclass
class ScriptResult:
    id: str
    group: str
    ok: bool = True
    turns: int = 0
    turns_right: int = 0
    labels: int = 0
    reasons: list = field(default_factory=list)
    rules: list = field(default_factory=list)
    context: list = field(default_factory=list)   # each turn's traced section sizes (tokens), with its profile

    def fail(self, why: str) -> None:
        self.ok = False
        self.reasons.append(why)


def load(ids=None) -> list[dict]:
    scripts = yaml.safe_load(SCRIPTS.read_text(encoding="utf-8"))
    return [s for s in scripts if not ids or s["id"] in ids]


def score(script: dict, turns, home) -> ScriptResult:
    import context_harness as C

    r = ScriptResult(script["id"], script.get("group", ""))
    seen: dict[str, str] = {}
    used: set[str] = set()
    for i, (want, got) in enumerate(zip(script["turns"], turns), 1):
        r.turns += 1
        res = got.resolver
        r.rules.append(res.get("rule", ""))
        if str(res.get("rule", "")).startswith("model:"):
            r.labels += 1
        if got.trace.get("context"):
            r.context.append({"profile": got.trace.get("profile"), **got.trace["context"],
                              "first_token_ms": got.trace.get("first_token_ms")})
        letter, tid = str(want.get("task")), got.task_id
        right = True
        if letter == "none":
            right = not tid
        elif letter not in seen:
            right = bool(tid) and tid not in used
            seen[letter] = tid
        else:
            right = tid == seen[letter]
        if tid:
            used.add(tid)
        if right:
            r.turns_right += 1
        else:
            r.fail(f"turn {i} ({want['text']!r}): task {letter} wanted, got rule {res.get('rule')} "
                   f"(decision {res.get('decision')})")
        if want.get("rule") and (got.trace.get("router") or {}).get("rule") != want["rule"]:
            r.fail(f"turn {i}: rule {(got.trace.get('router') or {}).get('rule')}, not {want['rule']}")
        prompts = " ".join(str(c.get("user", "")) + json.dumps(c.get("messages", []), default=str) for c in got.calls)
        for s in want.get("absent") or []:
            if s in prompts:
                r.fail(f"turn {i}: {s!r} (another task's) reached the model")
        first = str(got.calls[0]["user"]) if got.calls else ""
        for s in want.get("contains") or []:
            if s not in first:
                r.fail(f"turn {i}: {s!r} not in the prompt")
        cards = C.confirms(got)
        for s in want.get("card") or []:
            if not cards or s not in (str(cards[0].get("summary", "")) + " " + str(cards[0].get("note", ""))):
                r.fail(f"turn {i}: no card with {s!r}")
        if want.get("no_card") and cards:
            r.fail(f"turn {i}: a card it shouldn't have: {cards[0].get('summary')}")
    for rel in script.get("exists") or []:
        if not C.exists(home, rel):
            r.fail(f"{rel} is gone")
    for rel in script.get("gone") or []:
        if C.exists(home, rel):
            r.fail(f"{rel} is still there")
    return r


def run_one(script: dict, mp, dialect: str = "bash") -> ScriptResult:
    import context_harness as C

    turns, home, _ = C.run_script(script, mp, dialect)
    try:
        return score(script, turns, home)
    finally:
        C.cleanup(home)


def run_all(ids=None, mp_factory=None) -> list[ScriptResult]:
    import pytest

    mp_factory = mp_factory or pytest.MonkeyPatch.context
    out = []
    for s in load(ids):
        with mp_factory() as mp:
            mp.setenv("OCULIZ_FAKE_BRAIN", "1")  # offline: no model label is ever answered
            try:
                out.append(run_one(s, mp))
            except Exception as e:  # noqa: BLE001: a crash is a failed script, with its reason
                r = ScriptResult(s["id"], s.get("group", ""))
                r.fail(f"crashed: {e!r}")
                out.append(r)
    return out


def summary(results: list[ScriptResult]) -> dict:
    turns = sum(r.turns for r in results)
    labels = sum(r.labels for r in results)
    groups: dict[str, list[int]] = {}
    for r in results:
        g = groups.setdefault(r.group, [0, 0])
        g[0] += r.ok
        g[1] += 1
    return {"scripts": len(results), "passed": sum(r.ok for r in results),
            "turns": turns, "turns_right": sum(r.turns_right for r in results),
            "label_turns": labels, "label_rate": round(labels / turns, 3) if turns else 0.0,
            "label_max": LABEL_MAX, "groups": {k: f"{v[0]}/{v[1]}" for k, v in groups.items()},
            "failed": {r.id: r.reasons for r in results if not r.ok}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ids", default="")
    ap.add_argument("--sizes", action="store_true", help="also print each turn's traced section sizes")
    a = ap.parse_args(argv)
    os.environ["OCULIZ_FAKE_BRAIN"] = "1"
    import home_guard
    from backend.companion import intent_config as _intent_config  # noqa: E402
    _intent_config._DEFAULT_ROUTER_MODE = "rules"  # Part C: this eval measures the rules router (no intent calls)
    from backend.companion.engine import config as _engine_config
    _engine_config.FORCE_LEGACY = True  # this eval measures the old companion (the engine is parked off here)

    home_guard.install()  # F103 too: no host but this computer
    results = run_all([x for x in a.ids.split(",") if x] or None)
    s = summary(results)
    if a.sizes:
        s["context"] = {r.id: r.context for r in results}
    s["guard_blocked"] = home_guard.take()
    print(json.dumps(s, indent=1))
    return 0 if s["passed"] == s["scripts"] and s["label_rate"] <= LABEL_MAX and not s["guard_blocked"] else 1


if __name__ == "__main__":
    sys.exit(main())
