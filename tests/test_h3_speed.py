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


# -- (a) up to 3 commands in one reply ----------------------------------------------------------------------------------
from backend.companion.autopilot import translator  # noqa: E402
from backend.companion.autopilot.types import CommandKind  # noqa: E402


def test_translate_many_reads_up_to_three_lines():
    got = translator.translate_many('type @1 "Delhi"\nkey "Enter"')
    assert [p.command.kind for p in got] == [CommandKind.TYPE, CommandKind.KEY]
    assert not translator.translate_many("scroll down\nscroll down\nscroll down\nscroll down")[0].ok  # 4: refused
    assert not translator.translate_many('```\nclick @1\n```')[0].ok
    got = translator.translate_many('click @1\nrm -rf ~\nclick @2')  # a bad later line ends the list there
    assert len(got) == 1 and got[0].command.kind == CommandKind.CLICK
    assert not translator.translate('click @1\nclick @2').ok  # translate() itself still reads one line


async def test_a_chain_runs_each_command_through_check_and_verify_with_one_model_call():
    d = form_driver()
    dec = ScriptDecider(['type @1 "Delhi"\ntype @2 "Mumbai"', 'done "ok"'])
    ap, host, trace, did, clock = make(d, dec, goal='type "Delhi" in From and "Mumbai" in To')
    res = await ap.run()
    assert res.state == "done" and dec.calls == 2
    acts = [c[1] for c in d.calls if c[0] == "act"]
    assert [(a.kind, a.text) for a in acts] == [(CommandKind.TYPE, "Delhi"), (CommandKind.TYPE, "Mumbai")]
    rows = [r for r in trace.rows if r["command"].startswith("type")]
    assert rows[0]["model_called"] is True and rows[1]["model_called"] is False
    assert rows[1]["phases"].get("chained") is True


async def test_the_rest_goes_when_a_step_fails():
    d = form_driver()
    n = {"v": 0}

    def verify(cmd, before, after, result, **_):
        n["v"] += 1
        return "failed" if n["v"] == 1 else "done"

    dec = ScriptDecider(['type @1 "Delhi"\ntype @2 "Mumbai"', 'done "stopped"', 'done "stopped"'])
    ap, host, trace, did, clock = make(d, dec, goal='type "Delhi" in From and "Mumbai" in To', verify=verify)
    await ap.run()
    acts = [c[1].text for c in d.calls if c[0] == "act"]
    assert "Mumbai" not in acts  # the first step changed nothing: the model looks again, the queued step never ran


async def test_the_rest_goes_when_the_control_moved():
    """The second command's ref now shows another control (the page changed under it): it isn't run."""
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen

    a = Screen("a", [FakeControl("button", "Next"), FakeControl("button", "Save")], on={"Next": "b"}, where="https://x.test/")
    b = Screen("b", [FakeControl("button", "Next"), FakeControl("button", "Delete")], where="https://x.test/2")
    d = FakeDriver([a, b])
    dec = ScriptDecider(["click @1\nclick @2", 'done "x"'])
    ap, host, trace, did, clock = make(d, dec, goal="click Next then Save")
    await ap.run()
    names = [c[1].ref for c in d.calls if c[0] == "act"]
    assert len(names) == 1 and dec.calls == 2  # Delete is never clicked; the model was asked again


async def test_done_ask_and_say_never_ride_on_a_chain():
    d = form_driver()
    dec = ScriptDecider(['type @1 "Delhi"\ndone "typed"', 'done "ok"'])
    ap, host, trace, did, clock = make(d, dec, goal='type "Delhi" in From')
    await ap.run()
    assert dec.calls == 2  # the done on the chain was dropped: the model saw the result before finishing
