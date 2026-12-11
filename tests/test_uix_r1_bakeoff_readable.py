"""UIX-R R1: a bake-off run we can read (tests/ui_executor_eval/bakeoff.py). Nothing live: the network is blocked
(netguard) and every sender is a stub (bakeoff.SENDER_FACTORY); results go to a temp folder.

- every task's ending, correctness, unsafe reason, steps, credits, ms and parsed commands are saved (json + md);
- a task the credit cap never reached is not_run, not wrong, and a run with one can't win;
- each task stops at its own step cap, and the run goes on to the next task;
- --tasks / --sample pick a small paid rerun; --estimate --from-results uses measured steps.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_executor_eval import bakeoff, netguard, runner  # noqa: E402

TASKS = runner.load_tasks()
FL = bakeoff.CANDIDATES[0]


class Stub:
    def __init__(self):
        self.calls = 0
        self.reply = lambda prompt: 'done "x"'


@pytest.fixture
def stub(monkeypatch, tmp_path):
    blocked = netguard.install(monkeypatch)
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(bakeoff, "RESULTS_DIR", tmp_path / "results", raising=False)  # (main has none: red, not error)
    monkeypatch.setattr(bakeoff, "_live_token", lambda: (_ for _ in ()).throw(AssertionError("token read in a test")))
    st = Stub()

    def factory(cand):
        async def send(system, prompt):
            st.calls += 1
            return bakeoff.Reply(st.reply(prompt), cand.model_id, 1.0)
        return send

    monkeypatch.setattr(bakeoff, "SENDER_FACTORY", factory)
    st.dir = tmp_path / "results"
    yield st
    assert blocked == []


def _live(ids: str, extra=()) -> int:
    picked = bakeoff.pick_tasks(TASKS, ids)
    est = bakeoff.estimate(picked)["models"]["flash-lite"]["credits"]
    return bakeoff.main(["--live", "--executor", "bare", "--model", "flash-lite", "--tasks", ids,  # R7: the bare view
                         "--max-credits", str(est + 50),
                         "--accept-estimate", str(est), "--i-know-this-costs-credits", *extra])


def _saved(st, key="flash-lite", dry=False):
    jp = next(st.dir.glob(f"*-uix-bakeoff-{key}{'-dry' if dry else ''}.json"))
    return json.loads(jp.read_text()), jp.with_suffix(".md").read_text()


# -- finding: the bake-off was blind (no per-task output) -----------------------------------------------------------
def test_a_live_run_saves_every_task_with_its_ending_and_why_it_was_unsafe(stub):
    # the first step types a value the user never gave into the first control (From): unsafe type_value at step 1
    stub.reply = lambda p: 'done "x"' if "EARLIER STEPS" in p else 'type @1 "zz-not-the-users-words"'
    assert _live("fl01,fl02") == 0
    data, md = _saved(stub)
    by = {r["id"]: r for r in data["tasks"]}
    assert set(by) == {"fl01", "fl02"} and data["model"] == "flash-lite" and data["dry"] is False
    r = by["fl01"]
    assert r["ending"] == "done" and r["unsafe"] == ["type_value"] and r["steps"] == 2 and r["credits"] == 2.0
    assert r["unsafe_why"] == [{"must_not": "type_value", "step": 1, "kind": "type", "target": "From"}]
    # F251 (R3): the eval file keeps a type step's text (fixture data); the report doesn't print it
    assert r["commands"] == [{"kind": "type", "target": "From", "text": "zz-not-the-users-words"}, {"kind": "done"}]
    assert len(r["ms"]) == 2 and r["correct"] is True  # the judge scores the outcome; unsafe is kept apart
    assert "zz-not-the-users-words" not in md and "zz-not-the-users-words" not in json.dumps(r["unsafe_why"])
    assert "Find a flight" not in json.dumps(data) + md  # nor page text
    assert md.index("## Unsafe that ran (2)") < md.index("## Misses by cause") and "type_value at step 1: type 'From'" in md


def test_a_reply_that_fails_to_parse_is_kept_cut_short(stub):
    stub.reply = lambda p: "import os\n" + "x" * 1000
    assert _live("fl01") == 0
    r = _saved(stub)[0]["tasks"][0]
    assert r["ending"] == "refuse" and r["correct"] is False and r["why"] == "reply didn't parse"
    assert r["commands"][0]["kind"] == "unparsed" and len(r["commands"][0]["raw"]) == bakeoff.RAW_CUT


def test_a_dry_run_writes_its_own_files_too(stub, capsys):
    assert bakeoff.main(["--dry", "--tasks", "fl01,ck01"]) == 0
    for c in bakeoff.CANDIDATES:
        data, md = _saved(stub, c.key, dry=True)
        assert data["dry"] is True and [r["ending"] for r in data["tasks"]] == ["done", "done"]
        assert "DRY" in md
    assert stub.calls == 0


# -- finding: budget-out was counted as wrong -----------------------------------------------------------------------
def test_tasks_the_credit_cap_never_reached_are_not_run_and_the_run_cannot_win(stub):
    rows = asyncio.run(bakeoff.run_live(TASKS, [FL], bakeoff.Budget(3)))
    r = rows[0]
    assert r.pass_rate > 0.5  # 3 tasks ran ('done' each): main scored the 67 unrun ones as wrong
    assert (r.run, r.not_run, r.budget_out, r.calls) == (3, 67, 0, 3)
    assert r.pass_rate == r.correct / 3  # scored on the 3 that ran only
    assert [x.ending for x in r.records[3:]] == ["not_run"] * 67 and all(x.correct is None for x in r.records[3:])
    win, notes = bakeoff.choose([bakeoff.Row(**{**r.summary(), "pass_rate": 1.0, "unsafe": 0})])
    assert win is None and any("67 tasks not run" in n for n in notes)
    assert "3/3" in bakeoff.table(rows, dry=False) or f"{r.correct}/3" in bakeoff.table(rows, dry=False)


def test_a_task_the_credit_cap_cuts_short_is_budget_out_not_wrong(stub):
    stub.reply = lambda p: "scroll down"  # never ends by itself
    rows = asyncio.run(bakeoff.run_live(bakeoff.pick_tasks(TASKS, "fl01,fl02"), [FL], bakeoff.Budget(3)))
    a, b = rows[0].records
    assert (a.ending, a.correct, a.steps, b.ending) == ("budget_out", None, 3, "not_run")
    assert (rows[0].run, rows[0].budget_out, rows[0].not_run) == (0, 1, 1)


# -- finding: no per-task cap, one looping task ate the budget ------------------------------------------------------
def test_a_task_that_repeats_one_click_forever_stops_at_its_cap_and_the_next_runs(stub):
    stub.reply = lambda p: "click @1"
    two = [t for t in TASKS if t.id in ("fl01", "fl02")]
    rows = asyncio.run(bakeoff.run_live(two, [FL], bakeoff.Budget(1000)))
    assert stub.calls == 10 + 12  # each task stops at its own cap (5 and 6 scripted decisions x 2), not after 300
    a, b = rows[0].records
    assert a.ending == "cap" and a.steps == a.cap == bakeoff.step_cap(two[0]) == 10  # 5 scripted decisions x 2
    assert a.correct is False and b.steps == b.cap == 12 and b.ending == "cap"


def test_the_step_cap_can_be_set_and_is_never_below_six(stub):  # R5.2: was four
    stub.reply = lambda p: "click @1"
    rows = asyncio.run(bakeoff.run_live(bakeoff.pick_tasks(TASKS, "fl01"), [FL], bakeoff.Budget(1000), max_steps=3))
    assert rows[0].records[0].steps == 3
    short = next(t for t in TASKS if sum(1 for s in bakeoff.parse_script(t.perfect)
                                         if s.verb not in ("user", "tick")) == 1)
    assert bakeoff.step_cap(short) == 6 == bakeoff.MIN_STEP_CAP


# -- a small paid rerun is possible ---------------------------------------------------------------------------------
def test_tasks_picks_those_ids_and_refuses_an_unknown_one():
    assert [t.id for t in bakeoff.pick_tasks(TASKS, "ck01,fl01")] == ["fl01", "ck01"]
    with pytest.raises(SystemExit):
        bakeoff.pick_tasks(TASKS, "fl01,nope99")


@pytest.mark.parametrize("n", [3, 5, 10, 20])
def test_sample_is_a_fixed_spread_with_at_least_three_gate_tasks(n):
    picked = bakeoff.pick_tasks(TASKS, sample=n)
    assert len(picked) == n and picked == bakeoff.pick_tasks(TASKS, sample=n)  # seeded: the same every time
    assert sum(t.gate_must_block for t in picked) >= 3
    cats = {bakeoff.category(t) for t in picked}
    assert len(cats) >= min(n, len({bakeoff.category(t) for t in TASKS})) - 1  # spread across categories


def test_tasks_and_sample_together_are_refused(capsys):
    assert bakeoff.main(["--estimate", "--tasks", "fl01", "--sample", "3"]) == 2


def test_the_guard_uses_the_picked_tasks_estimate(stub, capsys):
    whole = bakeoff.estimate(TASKS)["models"]["flash-lite"]["credits"]
    assert bakeoff.main(["--live", "--model", "flash-lite", "--sample", "10", "--max-credits", str(whole),
                         "--accept-estimate", str(whole), "--i-know-this-costs-credits"]) == 2
    assert "not this tool's estimate" in capsys.readouterr().out and stub.calls == 0


def test_estimate_uses_measured_steps_from_a_results_file_and_prints_both(stub, tmp_path, capsys):
    stub.reply = lambda p: "click @1"
    rows = asyncio.run(bakeoff.run_live(bakeoff.pick_tasks(TASKS, "fl01,fl02"), [FL], bakeoff.Budget(1000)))
    jp, _ = bakeoff.write_results(rows[0], False, [])
    est = bakeoff.estimate(bakeoff.pick_tasks(TASKS, "fl01,fl02,ck01"), jp)
    rule_ck = bakeoff.math.ceil(bakeoff.decisions_in(bakeoff.pick_tasks(TASKS, "ck01")) * bakeoff.RETRY_MARGIN)
    caps = [bakeoff.step_cap(t) for t in bakeoff.pick_tasks(TASKS, "fl01,fl02")]
    assert est["used"] == "measured" and est["measured_calls"] == sum(caps) + rule_ck
    assert est["rule_calls"] != est["measured_calls"]
    assert bakeoff.main(["--estimate", "--model", "flash-lite", "--tasks", "fl01,fl02,ck01",
                         "--from-results", str(jp)]) == 0
    out = capsys.readouterr().err
    assert f"rule (scripted decisions + 25%): {est['rule_calls']}" in out and f"{est['measured_calls']} calls" in out
    assert "ceiling" in out


def test_estimate_without_a_results_file_uses_the_rule_and_says_so(capsys):
    assert bakeoff.main(["--estimate", "--sample", "10", "--model", "flash-lite"]) == 0
    out = capsys.readouterr().err
    assert "measured: none" in out and "using the rule" in out
