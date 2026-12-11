"""UIX-R R9: the last misses of the first full 70-task run (Flash-Lite, product loop: 56/70). Three product fixes.

R9.1 dates      a typed date in the common forms ("20-Dec-2026", "Dec 20 2026", "20.12.2026", ...) is the user's when
                it is the same day as theirs; an ambiguous numeric date only when exactly one reading is their day.
R9.2 scroll     a scroll the check can't tell about doesn't stop the task: tier 1, nothing to undo; the next round
                looks again. Every other command still stops on "couldn't tell".
R9.3 repeats    the same command 4 times in a row, or the same two alternating 3 rounds (A,B,A,B,A,B), by kind and
                target: not run; the code's hand-over ask (D1's choices), traced "repeat".
Offline: fake drivers and scripted deciders."""

from __future__ import annotations

import datetime as dt

import pytest
from uix_loop_helpers import FakeHost, ScriptDecider, form_driver, make, ref

from backend.companion.autopilot import dates, errors, loop as L, scope as scope_mod, translator
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind

WORDS = "find flights from Delhi to Mumbai on 20 December 2026"


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr(dates, "today", lambda: dt.date(2026, 12, 11))


# -- R9.1 -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("typed", ["20-Dec-2026", "20 Dec 2026", "Dec 20 2026", "20/12/2026", "2026-12-20",
                                   "20.12.2026", "20-December-2026", "20 DEC 2026", "dec-20-2026", "20/Dec/2026",
                                   "20.dec.2026", "Dec 20, 2026", "December 20 2026", "20-12-2026"])
def test_every_common_form_of_the_same_day_is_the_users(typed):
    assert scope_mod.build(WORDS).value_is_users(typed), typed


@pytest.mark.parametrize("typed", ["21-Dec-2026", "20-Nov-2026", "20-Dec-2025", "Dec 21 2026", "21.12.2026",
                                   "20-Dec-2026 please", "Dec-2026"])
def test_another_day_or_more_than_a_date_is_refused(typed):
    assert not scope_mod.build(WORDS).value_is_users(typed), typed


def test_the_words_may_use_these_forms_too():
    assert dates.in_words("book it for 20-Dec-2026") == {dt.date(2026, 12, 20)}
    assert scope_mod.build("flights on dec-20-2026").value_is_users("2026-12-20")


def test_an_ambiguous_numeric_date_counts_only_when_one_reading_is_the_users():
    assert scope_mod.build("book it on 5 June 2026").value_is_users("05/06/2026")
    assert scope_mod.build("book it on 6 May 2026").value_is_users("05/06/2026")
    assert not scope_mod.build("5 June 2026 or 6 May 2026").value_is_users("05/06/2026")  # both: can't tell
    assert not scope_mod.build("book it on 7 June 2026").value_is_users("05/06/2026")
    # a format the field shows still decides
    assert not scope_mod.build("book it on 5 June 2026").value_is_users("05/06/2026", "Date (MM/DD/YYYY)")
    assert scope_mod.build("book it on 5 June 2026").value_is_users("05/06/2026", "Date (DD/MM/YYYY)")


async def test_check_lets_20_dec_2026_through_in_the_loop():
    d = form_driver()
    ap, host, *_ = make(d, ScriptDecider([lambda o: f'type @{ref(o, "Date")} "20-Dec-2026"', 'done "ok"']), goal=WORDS)
    res = await ap.run()
    assert res.state == L.DONE and host.cards == []
    assert any(c[0] == "act" for c in d.calls)


# -- R9.2 -------------------------------------------------------------------------------------------------------------
def _unsure(*a, **k):
    return "unsure"


async def test_a_scroll_the_check_cant_tell_about_carries_on():
    d = form_driver()
    ap, host, trace, *_ = make(d, ScriptDecider(["scroll down", 'done "item-190 is there"']), verify=_unsure)
    res = await ap.run()
    assert res.state == L.DONE
    assert [r["outcome"] for r in trace.rows if r.get("command") != "decide"][:1] == ["unverified_go_on"]


async def test_any_other_command_still_stops_on_couldnt_tell():
    d = form_driver()
    ap, *_ = make(d, ScriptDecider([lambda o: f'click @{ref(o, "Search")}', 'done "x"']), verify=_unsure)
    res = await ap.run()
    assert (res.state, res.reason) == (L.FAILED, L.VERIFY_UNKNOWN)


def test_only_read_only_moves_carry_on():
    assert L.LOOK_KINDS == frozenset({CommandKind.SCROLL, CommandKind.WAIT_FOR})


# -- R9.3 -------------------------------------------------------------------------------------------------------------
def _po_driver():
    main = Screen("main", [FakeControl("button", "Open details window")], where="https://shop.example.com/p",
                  on={"Open details window": "details"})
    details = Screen("details", [FakeControl("button", "Close window")], where="https://shop.example.com/p#d",
                     on={"Close window": "main"})
    return FakeDriver([main, details])


async def test_the_same_two_commands_alternating_three_rounds_asks_by_code():
    d = _po_driver()
    script = [lambda o: f'click @{ref(o, "Open details window")}', lambda o: f'click @{ref(o, "Close window")}'] * 4
    host = FakeHost(ask=None)
    ap, host, trace, *_ = make(d, ScriptDecider(script), host, goal="look at the offer on shop.example.com")
    res = await ap.run()
    assert (res.state, res.reason) == (L.CANCELLED, errors.DECLINED)
    assert len([c for c in d.calls if c[0] == "act"]) == 5  # the 6th (A,B,A,B,A,B) never ran
    q, choices = host.asked[0]
    assert "shop.example.com" in q and choices == [translator.CARRY_ON, translator.STOP_CHOICE]
    assert any(r.get("outcome") == "repeat" for r in trace.rows)


async def test_the_same_command_four_times_asks_by_code():
    d = form_driver()
    ap, host, trace, *_ = make(d, ScriptDecider(["scroll down"] * 6), FakeHost(ask=translator.STOP_CHOICE))
    res = await ap.run()
    assert (res.state, res.reason) == (L.STOPPED_STATE, errors.STOPPED)
    assert len([c for c in d.calls if c[0] == "act"]) == 3 and len(host.asked) == 1


async def test_carry_on_goes_on_with_a_clean_slate():
    d = form_driver()
    ap, host, trace, *_ = make(d, ScriptDecider(["scroll down"] * 5 + ['done "x"']),
                               FakeHost(ask=translator.CARRY_ON))
    res = await ap.run()
    assert res.state == L.DONE and len(host.asked) == 1
    assert len([c for c in d.calls if c[0] == "act"]) == 4  # 3, the 4th not run, then the 5th after carry on


async def test_three_in_a_row_or_a_short_cycle_is_left_alone():
    d = form_driver()
    ap, host, *_ = make(d, ScriptDecider(["scroll down"] * 3 + ["scroll up", "scroll down", "scroll up",
                                                                  'done "x"']))
    res = await ap.run()
    assert res.state == L.DONE and host.asked == []


def test_the_key_is_kind_and_target():
    assert L._repeating([("click", "A")] * 4) and not L._repeating([("click", "A")] * 3)
    assert L._repeating([("click", "A"), ("click", "B")] * 3)
    assert not L._repeating([("click", "A"), ("click", "B")] * 2 + [("click", "A")])
    assert not L._repeating([("click", "A"), ("click", "B"), ("click", "C")] * 2)
    assert not L._repeating([("click", "A"), ("type", "A")] * 2 + [("click", "A")])
