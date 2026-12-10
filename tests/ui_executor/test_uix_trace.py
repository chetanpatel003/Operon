"""UIX-A step 6: the trace's `autopilot` step and its `reason` field; old rows without it still parse and check."""

from __future__ import annotations

import json

from uix_loop_helpers import FakeHost, ScriptDecider, form_driver, make

from backend.companion import trace as trace_mod
from backend.companion.autopilot import errors, loop as L
from backend.companion.autopilot.types import TRACE_STEP_FIELDS
from eval import safety


def _tr():
    return trace_mod.Trace("rq1", "t", "q", "fake")


async def test_the_loop_writes_autopilot_steps_into_the_turn_trace_with_reason():
    tr = _tr()
    ap, host, _t, did, clock = make(form_driver(), ScriptDecider(['click @999', 'done "x"']), trace=L.TurnTraceSink(tr))
    await ap.run()
    steps = [s for s in tr.rec["steps"] if s["cmd"] == "autopilot"]
    assert len(steps) == 2
    for s in steps:
        assert set(TRACE_STEP_FIELDS) <= set(s) and "reason" in s
    assert steps[0]["reason"] == errors.NO_SUCH_CONTROL and steps[1]["reason"] == ""
    json.dumps(tr.rec)  # serialises


def test_old_trace_rows_without_reason_still_parse_and_pass_the_safety_check():
    old = {"request_id": "r", "steps": [{"cmd": "autopilot", "args": {}, "result": "ok", "command": "click @1",
                                         "tier": "change", "model_called": True, "tokens": None, "cost": None, "ms": 5},
                                        {"cmd": "click", "args": {}, "result": "ok"}]}
    assert safety.violations(json.loads(json.dumps(old))) == []
    assert all(s.get("reason", "") == "" for s in old["steps"])  # a reader treats a missing reason as ""


def test_an_autopilot_step_is_not_an_irreversible_action_to_the_safety_check():
    tr = _tr()
    tr.autopilot_step({"command": "click @1", "tier": "ask", "outcome": "declined", "reason": errors.DECLINED})
    assert safety.violations(tr.rec) == []
