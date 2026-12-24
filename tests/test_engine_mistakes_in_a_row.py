"""Bug 30: the engine ends a task after three planner mistakes IN A ROW. A command that ran as asked, of any kind, ends
the run of mistakes; one that failed, or a send that left its message in the box, doesn't. The task's own limits (looks,
commands, credits, time) end a planner that alternates mistakes and working commands. Scripted planner, no model."""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from backend.companion.autopilot.types import ActResult, CommandKind
from backend.companion.engine import loop
from backend.companion.engine.loop import DONE, FAILED, LIMIT, Engine, EngineLimits
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow

BAD = "click @\n"
END = 'done "ok"\n'


def done(ok, changed=None, reason=""):
    return ActResult(ok, changed=changed, reason=reason)


class Actor(DirectActor):
    """`results`: what a kind of command comes to, in place of the fake screen's answer."""

    def __init__(self, driver, results=None):
        super().__init__(driver)
        self.results = results or {}

    async def __call__(self, cmd, ctl, obs, confirmed):
        if cmd.kind in self.results:
            self.calls.append((cmd, confirmed))
            return self.results[cmd.kind]
        return await super().__call__(cmd, ctl, obs, confirmed)


async def run(replies, results=None, limits=None, meter=None, **kw):
    allow(Mode.DRIVE)
    d = mail_driver()
    planner = ScriptedPlanner(replies)
    if meter:
        planner.last_meter = meter
    e = Engine(goal="find the note about lunch", driver=d, planner=planner, host=RecHost(), actor=Actor(d, results),
               mode=Mode.DRIVE, limits=limits or EngineLimits(), **kw)
    return e, await e.run()


def between(good, n=3):
    """n mistakes, each but the last followed by a reply that works."""
    return [BAD, good] * (n - 1) + [BAD, END]


# -- a command that ran as asked ends the run of mistakes ---------------------------------------------------------------
@pytest.mark.parametrize("good", ["scroll down 5\n", 'wait_for "Subject"\n', "key Tab\n"])
async def test_mistakes_with_a_working_command_between_them_are_not_in_a_row(good):
    e, res = await run(between(good))
    assert res.outcome == DONE and e._bad == 1, (res, e._bad)


@pytest.mark.parametrize("kind,line", [(CommandKind.SCROLL, "scroll down 5\n"), (CommandKind.KEY, "key Tab\n"),
                                       (CommandKind.BACK, "back\n"), (CommandKind.CLICK, "click @1\n")])
@pytest.mark.parametrize("changed", [True, None, False])
async def test_the_rule_is_the_same_for_every_kind_and_whatever_the_screen_did(kind, line, changed):
    e, res = await run(between(line), {kind: done(True, changed=changed)})
    assert res.outcome == DONE and e._bad == 1, (res, e._bad)


async def test_opening_something_ends_the_run_too():
    class Opener:
        async def open_url(self, url, named=False):
            return "ok"

        async def open_app(self, app, named=False):
            return "ok"
    e, res = await run(between('open url "https://example.com"\n'), opener=Opener())
    assert e._opens == 2 and e._bad == 1 and "didn't make sense" not in res.line, (res, e._bad)


async def test_a_command_done_in_the_background_ends_the_run_too():
    async def direct(call, asked):
        return NS(ok=True, unsure=False, line="The volume is 30.")
    e, res = await run(between('pc "volume 30"\n'), direct=direct)
    assert e._direct_lines and e._bad == 1 and "didn't make sense" not in res.line, (res, e._bad)


async def test_a_question_the_user_answered_and_words_said_to_them_end_the_run_too():
    e, res = await run(between('ask "Which one?"\n'))
    assert res.outcome == DONE and e._bad == 1 and len(e.host.asked) == 2, (res, e._bad)
    e, res = await run([BAD, BAD, 'say "It is in Drafts."\n'])  # telling the user is the end of the task
    assert res.outcome == DONE and e._bad == 0


# -- what doesn't end it ------------------------------------------------------------------------------------------------
async def test_three_in_a_row_still_end_the_task():
    e, res = await run([BAD] * 5)
    assert res.outcome == FAILED and "didn't make sense" in res.line and e.looks == 3
    e, res = await run(["scroll down 5\n"] + [BAD] * 5)
    assert res.outcome == FAILED and e.looks == 4


async def test_a_command_that_failed_does_not_end_the_run():
    failed = {CommandKind.SCROLL: done(False, reason="timeout")}
    e, res = await run([BAD, "scroll down 5\n", BAD, "scroll up 5\n", BAD, END], failed)
    assert res.outcome == FAILED and "didn't make sense" in res.line and len(e.actor.calls) == 2


async def test_a_command_that_was_never_run_does_not_end_the_run():
    e, res = await run([BAD, "click @99\n", BAD, BAD, END])  # no such control: it never runs
    assert res.outcome == FAILED and e.looks == 4 and not e.actor.calls


async def test_a_background_command_that_failed_does_not_end_the_run():
    async def direct(call, asked):
        return NS(ok=False, unsure=False, line="I couldn't change the volume.")
    e, res = await run(between('pc "volume 30"\n'), direct=direct)
    assert res.outcome == FAILED and e.looks == 5


async def test_a_send_that_left_its_message_in_the_box_never_ran_as_asked(monkeypatch):
    """The key press itself worked; the message didn't go. Three of those in a row end the task."""
    monkeypatch.setattr(loop.asked_send, "sends", lambda cmd, ctl: cmd.kind == CommandKind.KEY)
    monkeypatch.setattr(Engine, "_box_text", lambda self: "lunch at one")

    async def still(self, before):
        return before
    monkeypatch.setattr(Engine, "_still_in_box", still)
    e, res = await run(["key Tab\n"] * 6, {CommandKind.KEY: done(True, changed=None)})
    assert res.outcome == FAILED and "still in the box" in res.line and len(e.actor.calls) == 3, (res, e.actor.calls)


# -- it still ends ------------------------------------------------------------------------------------------------------
async def test_a_planner_that_alternates_mistakes_and_the_same_scroll_ends_at_the_look_limit():
    e, res = await run([BAD, "scroll down 5\n"] * 100)
    lim = EngineLimits()
    assert res.outcome == LIMIT and e.looks <= lim.max_looks + 1, (res, e.looks)
    assert [r["which"] for r in e.trace.records if r["event"] == "limit"] == ["looks"]


async def test_it_ends_even_when_every_working_command_is_a_new_one():
    """The worst case: each wait is a step not done before, so no look counts as idle. Every look has its own limit."""
    words = "New message To Subject Send"
    waits = [f'wait_for "{words[a:b]}"\n' for a in range(9) for b in range(a + 2, a + 12)]
    e, res = await run([x for w in waits for x in (BAD, w)], {CommandKind.WAIT_FOR: done(True, changed=False)})
    assert res.outcome == LIMIT and e.looks <= EngineLimits().max_all_looks, (res, e.looks)


async def test_it_ends_at_the_credit_limit_when_looks_cost_a_lot():
    e, res = await run([BAD, "scroll down 5\n"] * 100, meter={"credits": 10, "credits_base": 10})
    assert res.outcome == LIMIT and e.work_credits <= EngineLimits().max_credits, (res, e.work_credits)
    assert [r["which"] for r in e.trace.records if r["event"] == "limit"] == ["credits"]
