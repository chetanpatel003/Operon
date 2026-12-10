"""F225: the executor's verify is strict. An action is done only when F120's rule says the change happened.
"Can't tell", a check past F120's time limit, or an error is not done: one more look, then stop (verify_unknown).
Offline, FakeDriver, the real default verify. (Guide keeps its own, lenient rule: guide_advance is not changed.)"""

from __future__ import annotations

import time

import pytest
from uix_loop_helpers import FakeHost, ScriptDecider, Trace, ref

from backend.companion import guide_advance, guide_check
from backend.companion.autopilot import errors, loop as L, verify as V
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Command, CommandKind

HERE, THERE = "https://a.test/", "https://a.test/saved"
GOAL = "click Refresh, then type Asha in Name on a.test"
UNKNOWN = "verify_unknown"


class Page(FakeDriver):
    """One page. `after_click`: what each look after a click shows, as (page text, address); the last one stays."""

    def __init__(self, *after_click, typing_takes=True):
        super().__init__([Screen("a", [FakeControl("button", "Refresh"), FakeControl("button", "Book now"),
                                       FakeControl("textbox", "Name", value="")], data_text="Ready", where=HERE)])
        self.after_click, self.queue, self.typing_takes = list(after_click), [], typing_takes

    async def act(self, command):
        if command.kind == CommandKind.TYPE and not self.typing_takes:
            self.calls.append(("act", command))
            return ActResult(True)
        res = await super().act(command)
        if command.kind == CommandKind.CLICK:
            self.queue = list(self.after_click)
        return ActResult(res.ok, reason=res.reason)

    async def observe(self):
        if self.queue:
            screen = self.screens["a"]
            screen.data_text, screen.where = self.queue.pop(0)
        return await super().observe()

    def acts(self):
        return [c[1].kind.value for c in self.calls if c[0] == "act"]


def click(name):
    return lambda obs: f"click @{ref(obs, name)}"


def type_name(obs):
    return f'type @{ref(obs, "Name")} "Asha"'


async def run(driver, *replies, goal=GOAL, host=None):
    host, trace = host or FakeHost(), Trace()
    ap = L.Autopilot(goal=goal, driver=driver, decider=ScriptDecider([*replies, 'done "Finished"']), host=host,
                     trace=trace, enabled=lambda: True)
    return await ap.run(), host, trace


# -- the five --------------------------------------------------------------------------------------------------------
async def test_cant_tell_then_done_on_the_second_look_continues():
    d = Page(("Saving", HERE), ("Saved", THERE))
    res, host, trace = await run(d, click("Refresh"), type_name)
    assert res.state == L.DONE and d.acts() == ["click", "type"]
    assert not [r for r in trace.rows if r["reason"] == UNKNOWN]


async def test_cant_tell_twice_stops_with_verify_unknown_and_says_so():
    d = Page(("Saving", HERE), ("Still saving", HERE))
    res, host, trace = await run(d, click("Refresh"), type_name)
    assert (res.state, res.reason) == (L.FAILED, UNKNOWN)
    assert d.acts() == ["click"]  # never clicked again
    assert host.said == [res.line] and "Refresh" in res.line and "couldn't tell" in res.line
    assert trace.rows[-1]["reason"] == UNKNOWN
    assert UNKNOWN not in errors.ALL  # a loop-level string, like decide_failed: the contract is untouched


async def test_a_check_past_the_time_limit_counts_as_cant_tell(monkeypatch):
    monkeypatch.setattr(guide_advance, "VERIFY_S", 0.05)
    real = guide_check.verdict

    def slow(*a, **k):
        time.sleep(0.2)
        return real(*a, **k)

    monkeypatch.setattr(guide_check, "verdict", slow)
    d = Page(("Saved", THERE))  # the page did move: but the check never said so in time
    res, host, trace = await run(d, click("Refresh"), type_name)
    assert (res.state, res.reason) == (L.FAILED, UNKNOWN) and d.acts() == ["click"]


async def test_a_typed_value_is_never_sent_after_an_unverified_step():
    d = Page(("Something else", HERE))
    res, *_ = await run(d, click("Refresh"), type_name)
    assert res.reason == UNKNOWN
    assert not [c for c in d.calls if c[0] == "act" and c[1].text]
    assert d.screens["a"].controls[2].value == ""


async def test_nor_after_typing_that_did_not_take():
    """F231/F228 (UIX-Z): the field is read back; it still shows its old value, so nothing is clicked or typed again
    (this used to click the field and could type a second time)."""
    d = Page(("A pop-up opened", HERE), typing_takes=False)
    res, *_ = await run(d, type_name, goal="type Asha in Name on a.test")
    assert res.reason == errors.HANDED_TO_GUIDE and d.acts() == ["type"]


# -- errors, every tier, and what is not proof -----------------------------------------------------------------------
async def test_an_error_in_the_check_is_not_done(monkeypatch):
    async def broken(turn, host, inst):
        raise RuntimeError("boom")

    monkeypatch.setattr(guide_advance, "verify", broken)
    res, host, _ = await run(Page(("Saved", THERE)), click("Refresh"))
    assert res.reason == UNKNOWN and host.said


async def test_a_confirmed_tier_3_step_is_held_to_the_same_rule():
    d = Page(("Please wait", HERE))
    res, host, _ = await run(d, click("Book now"), type_name, goal="click Book now and type Asha on a.test")
    assert host.cards and res.reason == UNKNOWN and d.acts() == ["click"]


async def test_a_read_tier_step_is_held_to_the_same_rule():
    d = Page()
    res, *_ = await run(d, "back", type_name, goal="go back and type Asha on a.test")
    assert res.reason == UNKNOWN and d.acts() == ["back"]


async def test_the_driver_saying_something_changed_is_not_proof():
    d = Page()
    obs = await d.observe()
    d.screens["a"].data_text = "An advert rotated"
    cmd = Command(CommandKind.CLICK, ref=ref(obs, "Refresh"))
    assert await V.check(cmd, obs, await d.observe(), ActResult(True, changed=True)) == "unsure"


async def test_a_command_with_no_control_is_done_when_the_page_moves():
    d = Page()
    obs = await d.observe()
    d.screens["a"].where = THERE
    cmd = Command(CommandKind.OPEN_URL, url=THERE)
    assert await V.check(cmd, obs, await d.observe(), ActResult(True)) == "done"


@pytest.mark.parametrize("said", ["unsure", "something odd"])
async def test_the_loop_treats_any_other_answer_as_cant_tell(said):
    d = Page()
    host = FakeHost()
    ap = L.Autopilot(goal=GOAL, driver=d, decider=ScriptDecider([click("Refresh"), type_name]), host=host,
                     enabled=lambda: True, verify=lambda *a, **k: said)
    res = await ap.run()
    assert res.reason == UNKNOWN and d.acts() == ["click"]


@pytest.mark.parametrize("role,expected", [("button", "failed"), ("textbox", "done"), ("combobox", "done")])
async def test_taking_focus_is_only_a_result_for_a_field(role, expected):
    """A driver reports "focused" as a state. A button that merely took focus was not pressed (F120's own rule)."""
    d = FakeDriver([Screen("a", [FakeControl(role, "Thing")], where=HERE)])
    obs = await d.observe()
    d.screens["a"].controls[0].state = frozenset({"focused"})
    cmd = Command(CommandKind.CLICK, ref=ref(obs, "Thing"))
    assert await V.check(cmd, obs, await d.observe(), ActResult(True)) == expected
