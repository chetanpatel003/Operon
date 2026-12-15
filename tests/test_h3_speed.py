"""H3 (speed): the verify's look is the next step's look when it is fresh; each step's trace carries its ms per
phase. Fakes only."""

from __future__ import annotations

from backend.companion.autopilot import loop as L
from tests.ui_executor.uix_loop_helpers import ScriptDecider, form_driver, make


def _observes(d):
    return sum(1 for c in d.calls if c[0] == "observe")


async def test_the_next_step_starts_from_the_verify_look():
    d = form_driver()
    ap, host, trace, did, clock = make(d, ScriptDecider(['type @1 "Delhi"', 'type @2 "Mumbai"', 'done "ok"']),
                                       goal='type "Delhi" in From and "Mumbai" in To')
    res = await ap.run()
    assert res.state == "done"
    # three steps: one look to start, one verify look after each type, and no second read before the next step
    assert _observes(d) == 3
    rows = [r for r in trace.rows if r.get("phases")]
    assert rows and rows[1]["phases"].get("reused") is True and rows[1]["phases"]["observe"] == 0


async def test_a_stale_verify_look_is_read_again():
    """Something slow between the verify and the next step (here the trace's write takes longer than REUSE_S): the
    next step reads the screen again."""
    from tests.ui_executor.uix_loop_helpers import Clock, Trace

    clock = Clock()

    class SlowTrace(Trace):
        def step(self, rec):
            super().step(rec)
            clock.advance(L.REUSE_S + 0.5)

    d = form_driver()
    ap, host, trace, did, _ = make(d, ScriptDecider(['type @1 "Delhi"', 'type @2 "Mumbai"', 'done "ok"']),
                                   goal='type "Delhi" in From and "Mumbai" in To', trace=SlowTrace(), clock=clock)
    await ap.run()
    assert _observes(d) == 5  # a look to start, the verify's after each type, and a fresh read before each next step
    assert not any((r.get("phases") or {}).get("reused") for r in trace.rows)


async def test_a_failed_step_is_never_reused():
    d = form_driver()
    # "Search" changes nothing in this run (verify says failed): the next step must read again
    from tests.ui_executor.uix_loop_helpers import verify_by_change  # noqa: F401
    fails = {"n": 0}

    def verify(cmd, before, after, result, **_):
        fails["n"] += 1
        return "failed" if fails["n"] == 1 else "done"

    ap, host, trace, did, clock = make(d, ScriptDecider(['type @1 "Delhi"', 'type @1 "Delhi"', 'done "ok"']),
                                       goal='type "Delhi" in From', verify=verify)
    await ap.run()
    reused = [r for r in trace.rows if (r.get("phases") or {}).get("reused")]
    assert len(reused) <= 1 and all(r["n"] != 2 for r in reused)


async def test_the_phases_are_numbers_only():
    d = form_driver()
    ap, host, trace, did, clock = make(d, ScriptDecider(['type @1 "Delhi"', 'done "ok"']), goal='type "Delhi" in From')
    await ap.run()
    for r in trace.rows:
        for k, v in (r.get("phases") or {}).items():
            assert k in ("observe", "decide", "verify", "reused") and isinstance(v, (int, bool)), (k, v)
