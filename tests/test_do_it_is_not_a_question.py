"""Bug 125: "Do it for me" was taken for a question because it starts with "do", so a done with nothing done was
accepted. Whether words that look like a question are an order is the decision call's (do_it) now, in every place that
asked the word table. The call runs beside the first plan or the search: a real question gets no push, no extra look
and no wait.

Bug 124: only the planner's own mistake brings in the stronger model, never a page that was still loading.
Scripted planner and decision call, no model: how well a real model tells the two apart is a live check."""

import asyncio

import pytest

from backend.companion.autopilot import errors
from backend.companion.autopilot.types import ActResult, Command, CommandKind
from backend.companion.engine import loop, modes, quick
from backend.companion.engine.loop import DO_IT_PUSH, DONE, ESCALATE_AFTER, Engine, planners_miss
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import Safety
from tests.engine_fakes import DirectActor, RecHost, mail_driver

ORDERS = ["Do it for me", "do the setup", "have it sent to the desktop", "have it sent to my desktop", "will you fill in the form?",
          "Will you fill this in?", "can you set it up for me?", "when it is done do the next one"]
QUESTIONS = ["is it raining", "what's 5 miles in km", "do birds sleep at night", "which country hosts the next olympics",
             "will it be dark by six?", "have the pyramids ever been moved"]
WORK = 'click @1\ndone "Done."\n'


class Opener:
    async def open_url(self, url, named=False):
        return "ok"

    async def open_app(self, name, named=False):
        return "ok"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(loop, "SETTLE_WAIT_S", 0)
    searched = []

    async def search(q):
        searched.append(q)
        return "18 degrees and dry. bbc.com"
    monkeypatch.setattr(loop, "WEB_SEARCH", search)
    return searched


def engine(goal, replies, do_it, mode=Mode.DRIVE, planner=None, **kw):
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(mode)
    d = mail_driver()
    q = quick.ScriptedQuick({quick.DO_IT: do_it, quick.LEFT: True, quick.STEP_DONE: True})
    return Engine(goal=goal, driver=d, planner=planner or ScriptedPlanner(replies), host=RecHost(), mode=mode,
                  actor=DirectActor(d), opener=Opener(), quick=q, safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0})), **kw)


def asked(e, what=quick.DO_IT):
    return [t for name, t in e.quick.asked if name == what]


# -- 125 ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("goal", ORDERS)
async def test_an_order_with_nothing_done_is_pushed_to_act(goal):
    e = engine(goal, ['done "Here are the steps."\n', WORK], do_it=True)
    await e.run()
    assert DO_IT_PUSH in e.planner.requests[1].history and e.actor.calls
    assert len(asked(e)) == 1


@pytest.mark.parametrize("goal", ORDERS)
async def test_an_order_that_only_opened_something_goes_on(goal):
    e = engine(goal, ['open url "https://example.com/setup"\ndone "Opened."\n', WORK], do_it=True)
    await e.run()
    assert "ONLY OPENED" in e.planner.requests[1].history and e.actor.calls and len(asked(e)) <= 1


@pytest.mark.parametrize("goal", ["do a weather check and have it sent to the desktop", "have today's news sent to the desktop"])
async def test_an_order_about_live_facts_isnt_ended_by_the_search(goal, fast):
    e = engine(goal, [WORK], do_it=True)
    await e.run()
    assert len(fast) == 1 and "18 degrees" in e.planner.requests[0].history and e.actor.calls


async def test_an_order_the_planner_searches_for_goes_on_with_what_was_found(fast):
    e = engine("do the latest numbers for the team", ['web "latest numbers today"\n', WORK], do_it=True)
    await e.run()
    assert len(fast) == 1 and "18 degrees" in e.planner.requests[1].history and e.actor.calls


@pytest.mark.parametrize("goal", QUESTIONS)
@pytest.mark.parametrize("says", [False, None, RuntimeError("busy")], ids=str)
async def test_a_question_is_answered_at_once(goal, says):
    e = engine(goal, ['done "Yes."\n', WORK], do_it=says)
    res = await e.run()
    assert res.outcome == DONE and res.line == "Yes." and len(e.planner.requests) == 1 and not e.actor.calls


@pytest.mark.parametrize("goal", QUESTIONS)
async def test_a_question_answered_from_a_page_it_opened_ends_there(goal):
    e = engine(goal, ['open url "https://example.com"\ndone "Yes."\n', WORK], do_it=False)
    await e.run()
    assert len(e.planner.requests) == 1 and asked(e, quick.LEFT) == []


async def test_a_live_question_is_still_ended_by_the_search(fast):
    e = engine("what is the weather in london", [WORK], do_it=False)
    res = await e.run()
    assert res.line.startswith("18 degrees") and e.planner.requests == []


async def test_the_decision_runs_beside_the_plan_and_is_left_when_it_isnt_needed():
    order = []

    class Slow(ScriptedPlanner):
        async def stream(self, request):
            await asyncio.sleep(0.05)  # as a model: the first words take a moment
            async for chunk in super().stream(request):
                order.append("planned")
                yield chunk
    e = engine("do birds sleep at night", [], do_it=False, planner=Slow(['done "Yes."\n']))
    real = e.quick.ask

    async def ask(question, text, image_b64=None):
        order.append("asked")
        return await real(question, text, image_b64)
    e.quick.ask = ask
    await e.run()
    assert order[0] == "asked" and "planned" in order  # already asked when the plan's words arrive
    e = engine("do the setup", [WORK], do_it=True)
    other = e.quick.ask

    async def slow(question, text, image_b64=None):
        await asyncio.sleep(30 if question == quick.DO_IT else 0)
        return await other(question, text, image_b64)
    e.quick.ask = slow
    await asyncio.wait_for(e.run(), 2)  # it acted: nobody waits for an answer that isn't needed
    await asyncio.sleep(0)
    assert e.actor.calls and e._do_it.cancelled()


async def test_a_dry_run_asks_nothing():
    e = engine("do the setup", ['done "ok"\n'], do_it=True, mode=Mode.DRY_RUN)
    await e.run()
    assert asked(e) == []


# -- 124 ---------------------------------------------------------------------------------------------------------------
REF, POINT, KEY = (Command(CommandKind.CLICK, ref=1), Command(CommandKind.CLICK_AT, x=5, y=5, text="Go"),
                   Command(CommandKind.KEY, key="Enter"))


@pytest.mark.parametrize("reason,cmd,counts", [
    ("screen_changed_there", POINT, False), ("focus_in_another_box", REF, False), ("focus_outside_page", KEY, False),
    ("text_not_in_the_box", REF, False), (errors.CONTROL_DISABLED, REF, False), (errors.STEP_TIMEOUT, REF, False),
    (errors.NOT_SUPPORTED, POINT, False), (errors.DRIVER_CLOSED, REF, False), (errors.PAUSED, KEY, False),
    (errors.STOPPED, KEY, False), (errors.OFF_WINDOW, REF, False), (errors.OFF_WINDOW, KEY, False),
    (errors.NO_SUCH_CONTROL, REF, False),
    (errors.OFF_WINDOW, POINT, True), (errors.NO_SUCH_CONTROL, POINT, True), (errors.NOTHING_CHANGED, REF, True),
    (errors.HANDED_TO_GUIDE, REF, True), (errors.BAD_ARGUMENT, KEY, True), (errors.SECURE_FIELD, REF, True),
    (errors.SENSITIVE_REGION, POINT, True), ("no_cursor_in_a_text_place", REF, True), ("", REF, True)])
def test_which_failures_are_the_planners_own(reason, cmd, counts):
    assert planners_miss(reason, cmd) is counts


class Escalating(ScriptedPlanner):
    strong_from = None

    def escalate(self):
        self.strong_from = len(self.requests)
        return True


async def _fail_first(reason, times=1):
    plan = Escalating(['click @1\n'] * times + ['click @2\ndone "Done."\n'])
    e = engine("fill in the form", [], do_it=True, planner=plan)
    real, n = e.driver.act, []

    async def act(cmd):
        n.append(1)
        return ActResult(False, reason=reason) if len(n) <= times else await real(cmd)
    e.driver.act = act
    return e, await e.run()


async def test_a_page_still_loading_keeps_the_everyday_model_and_the_task_goes_on():
    e, res = await _fail_first("screen_changed_there")
    assert res.outcome == DONE and e.planner.strong_from is None
    assert "DIDN'T WORK" in e.planner.requests[1].history
    assert e._slips == 1  # still no clean run to learn from


async def test_the_planners_own_mistake_still_brings_in_the_stronger_one():
    e, res = await _fail_first(errors.NOTHING_CHANGED)
    assert ESCALATE_AFTER == 1 and e.planner.strong_from == 1 and res.outcome == DONE


async def test_a_page_that_never_loads_still_ends():
    e, res = await _fail_first(errors.STEP_TIMEOUT, times=60)
    assert res.outcome != DONE and e.planner.strong_from is None and len(e.planner.requests) < 60
