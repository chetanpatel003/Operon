"""Autopilot's reply lines. Bug 54: a waiting line's control was checked by its number, role and name only, so with a row
gone the next row's identical button was pressed (bug 18, fixed for the engine; the rule is engine/refind.py). Bug 55: a
line with no newline ran after 1.5 s of quiet though it could still become another ("click @2" of "click @22").
Fakes only: no model, no screen."""

from __future__ import annotations

import asyncio
import time

import pytest

from backend.companion import brain
from backend.companion.autopilot import decide, errors, loop as L, translator
from backend.companion.autopilot.decide import DecideError, DecideRequest
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Lane, Observation
from tests.test_row_ref import SHAPES, flat, tree  # noqa: F401
from tests.ui_executor.uix_loop_helpers import ScriptDecider, make


# -- bug 54: the control a waiting line acts on -----------------------------------------------------------------------
def rows_driver(before, after, first="Open", **kw):
    return FakeDriver([Screen("before", before, title="Files", where="App", on={first: "after"}),
                       Screen("after", after, title="Files", where="App")], lane=Lane.DESKTOP, **kw)


def number(obs, name, row=0):
    return [c for c in obs.controls if c.name == name][row].ref


def acted(d):
    return [c[1] for c in d.calls if c[0] == "act"]


async def run(d, *script):
    dec = ScriptDecider([*script, 'done "ok"'])
    ap, host, trace, *_ = make(d, dec, goal="open a.txt in the list")
    return await ap.run(), dec, host


@SHAPES
@pytest.mark.parametrize("after", [(["b.txt"],), (["b.txt"], ["c.txt"])], ids=["row-gone", "another-came-in"])
async def test_a_waiting_line_never_presses_the_next_rows_button(rows, after):
    d = rows_driver(rows(["a.txt"], ["b.txt"], button="Open"), rows(*after, button="Open"))
    _, dec, _ = await run(d, lambda o: f"click @{number(o, 'Open')}\nclick @{number(o, 'Open')}")
    assert len(acted(d)) == 1 and dec.calls == 2  # the model looks again


@SHAPES
async def test_the_right_rows_button_is_followed_to_its_new_number(rows):
    d = rows_driver(rows(["a.txt"], ["b.txt"], ["c.txt"], button="Open"), rows(["b.txt"], ["c.txt"], button="Open"))
    _, dec, _ = await run(d, lambda o: f"click @{number(o, 'Open')}\nclick @{number(o, 'Open', 2)}")
    now = [c.ref for c, _ in d._visible() if c.name == "Open"]
    assert [c.ref for c in acted(d)][1:] == [now[1]]


async def test_a_control_that_moved_down_the_list_is_still_found():
    before = [FakeControl("button", "Next"), FakeControl("textbox", "City")]
    after = [FakeControl("button", "Next"), FakeControl("textbox", "Notes"), FakeControl("textbox", "City")]
    d = rows_driver(before, after, first="Next")
    ap, *_ = make(d, ScriptDecider([lambda o: f'click @{number(o, "Next")}\ntype @{number(o, "City")} "Delhi"', 'done "x"']),
                  goal='press Next, then type "Delhi" in City')
    await ap.run()
    assert [c.value for c in d.screens["after"].controls] == [None, None, "Delhi"]


async def test_a_control_that_turned_secure_is_not_typed_into():
    d = rows_driver([FakeControl("button", "Next"), FakeControl("textbox", "Code")],
                    [FakeControl("button", "Next"), FakeControl("heading", "x"), FakeControl("textbox", "Code", secure=True)],
                    first="Next")
    ap, *_ = make(d, ScriptDecider([lambda o: f'click @{number(o, "Next")}\ntype @{number(o, "Code")} "Delhi"', 'done "x"']),
                  goal='press Next, then type "Delhi" in Code')
    await ap.run()
    assert [c.kind.value for c in acted(d)] == ["click"]


@SHAPES
async def test_the_second_try_never_presses_enter_on_another_rows_button(rows):
    """The click never went through and the row went: the button with its number, holding focus, is the next row's."""
    after = rows(["b.txt"], button="Open")
    after[-1].state = frozenset({"focused"})
    d = rows_driver(rows(["a.txt"], ["b.txt"], button="Open"), after)
    act = d.act

    async def gone(cmd):
        if d.current == "before":
            d.calls.append(("act", cmd))
            d._go("after")
            return ActResult(ok=False, reason=errors.NO_SUCH_CONTROL)
        return await act(cmd)
    d.act = gone
    res, _, host = await run(d, lambda o: f"click @{number(o, 'Open')}")
    assert [c.kind.value for c in acted(d)] == ["click"] and res.state == L.TO_GUIDE


# -- bug 55: a line that may still become another ---------------------------------------------------------------------
OPEN = ["click @2", "click @2 right", "scroll down", "scroll down 1", "back", "key a", "key Enter", 'ask "Which one?"',
        'click_at 9,9 "Report"', "ask"]
SETTLED = ['type @3 "lofi"', 'type "hello"', 'key "Enter"', 'done "All set."', 'say "Hi"', 'wait_for "Results"',
           'open url "https://a.test/"', 'select @4 "Two"', 'ask "Which?" ["a", "b"]', "click @2 \u2014 the panel opens"]


@pytest.mark.parametrize("line", OPEN)
def test_a_line_that_may_become_another_waits_for_its_end(line):
    assert translator.translate(line).ok and decide.quiet_limit(line) is None
    assert decide.quiet_limit(line + "\n") == decide.IDLE_STOP_S


@pytest.mark.parametrize("line", SETTLED)
def test_a_line_that_cannot_keeps_its_speed(line):
    assert translator.translate(line).ok and decide.quiet_limit(line) == decide.IDLE_UNENDED_S


async def _decide(monkeypatch, *pieces, ended=""):
    """pieces: words, or seconds of quiet."""
    async def pick():
        return "oculiz_ai", ""

    async def stream(tool, model, system, messages, image, meter, kind=""):
        for p in pieces:
            if isinstance(p, str):
                yield p
            else:
                await asyncio.sleep(p)
        if ended:
            meter["ended"] = ended
    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "stream", stream)
    monkeypatch.setattr(decide, "IDLE_STOP_S", 0.05)
    monkeypatch.setattr(decide, "IDLE_UNENDED_S", 0.1)
    t0 = time.monotonic()
    r = await decide.BrainDecider().decide(DecideRequest("g", Observation(Lane.WEB, ())))
    return [p.command for p in translator.translate_many(r.text)], time.monotonic() - t0


async def test_a_long_pause_inside_a_number(monkeypatch):
    (cmd,), _ = await _decide(monkeypatch, "click @2", 0.4, "2")
    assert cmd.ref == 22


async def test_a_long_pause_before_an_option(monkeypatch):
    (cmd,), _ = await _decide(monkeypatch, "click @2", 0.4, " right")
    assert (cmd.ref, cmd.button) == (2, "right")


async def test_a_number_at_the_replys_own_end_runs_at_once(monkeypatch):
    (cmd,), took = await _decide(monkeypatch, "click @", "22")
    assert cmd.ref == 22 and took < 0.1


async def test_a_settled_line_doesnt_wait_for_a_stream_that_stays_open(monkeypatch):
    (cmd,), took = await _decide(monkeypatch, 'type @3 "lofi"', 30)
    assert cmd.text == "lofi" and took < 2


@pytest.mark.parametrize("ended", ["closed", "length"])
async def test_a_reply_that_was_cut_off_never_runs_its_half_line(monkeypatch, ended):
    with pytest.raises(DecideError):  # the loop asks once more
        await _decide(monkeypatch, "click @2", ended=ended)
    (cmd,), _ = await _decide(monkeypatch, 'type @3 "lofi"\nclick @2', ended=ended)
    assert cmd.text == "lofi"
    (cmd,), _ = await _decide(monkeypatch, 'type @3 "lofi"', ended=ended)
    assert cmd.text == "lofi"
