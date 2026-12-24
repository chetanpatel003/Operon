"""Bug 9 (live, 24 Dec, requests 85860bfbc4 .. 175d139bfa): with a page of Splitwise sync steps in front, "help me
with that", "step one, start with that" and then "Yeah. Do it for me." each started a task whose goal was only its own
words; the last one pointed at step 1, read it out again and ended done with nothing acted.

- a follow-up that carries its task on brings the task's first request (the user's own words) to the planner;
- a do-request that ends done with nothing done is asked once more; a second done ends with the planner's reason;
- an answer-only request may end done with nothing done; a sign-in step is still the user's.
Scripted planner and decision call, no model."""

from __future__ import annotations

from types import SimpleNamespace

from backend.companion import resolve, tasks
from backend.companion.engine import entry, quick
from backend.companion.engine.loop import DONE, DO_IT_PUSH, REFUSED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import Safety
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow

FIRST = "There's a step by step Splitwise sync written in this page. Can you help me with that?"
FOLLOW_UPS = ("Yeah. Help me with that.", "Step ones start with that.", "Yeah. Do it for me.")


def _conversation():
    """The live conversation through the task resolver: every turn after the first goes on with the first's task."""
    store = tasks.Store()
    rec = store.start(FIRST, "engine")
    rec.add_user_words(FIRST)
    decisions = []
    for words in FOLLOW_UPS:
        d = resolve.decide(words, store)
        decisions.append(d)
        assert d.action == "continue" and d.task_id == rec.id, (words, d)
        rec.add_user_words(words)
    turn = SimpleNamespace(task=rec, task_new=False, resolved=decisions[-1], heard=FOLLOW_UPS[-1])
    return turn


def test_a_follow_up_carries_on_the_task_it_belongs_to():
    turn = _conversation()
    assert entry.earlier_request(turn, FOLLOW_UPS[-1]) == FIRST


def test_a_new_task_or_its_first_turn_carries_nothing():
    turn = _conversation()
    assert entry.earlier_request(SimpleNamespace(**{**vars(turn), "task_new": True}), "x") == ""
    assert entry.earlier_request(SimpleNamespace(**{**vars(turn), "resolved": resolve.Decision("new", "r")}), "x") == ""
    # words that already hold the first request (a resume, a clarification) don't get it twice
    assert entry.earlier_request(turn, f"{FIRST} (carry on from where you stopped)") == ""


def _engine(goal, replies, answers, earlier="", password=False):
    allow(Mode.DRIVE)
    d = mail_driver(password=password)
    host = RecHost()
    q = quick.ScriptedQuick(answers)
    e = Engine(goal=goal, earlier=earlier, driver=d, planner=ScriptedPlanner(replies), host=host,
               actor=DirectActor(d), mode=Mode.DRIVE, quick=q,
               safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0})))
    return e, d, host, q


async def test_the_planner_is_given_the_first_request_with_the_follow_up():
    e, _, _, q = _engine(FOLLOW_UPS[-1], ['click @1\ndone "Done"\n'], {quick.DO_IT: True}, earlier=FIRST)
    res = await e.run()
    goal = e.planner.requests[0].goal
    assert goal.startswith(FOLLOW_UPS[-1]) and FIRST in goal  # this turn's words first: a cut never loses them
    assert res.outcome == DONE and res.acted == 1
    assert not any(a[0] == quick.DO_IT for a in q.asked)  # it acted: nothing to question


async def test_a_do_request_done_with_nothing_done_is_asked_once_more():
    e, _, _, q = _engine(FOLLOW_UPS[-1], ['done "Step 1: get a Splitwise key."\n', 'click @1\ndone "Done"\n'],
                         {quick.DO_IT: True}, earlier=FIRST)
    res = await e.run()
    assert len(e.planner.requests) == 2 and DO_IT_PUSH in e.planner.requests[1].history
    assert res.outcome == DONE and res.acted == 1
    asked = [t for name, t in q.asked if name == quick.DO_IT]
    assert len(asked) == 1 and FIRST in asked[0] and FOLLOW_UPS[-1] in asked[0]


async def test_a_second_done_with_nothing_done_ends_with_the_planners_reason():
    why = "Step 1 is yours: only you can sign in to Splitwise and copy your API key."
    e, d, host, q = _engine(FOLLOW_UPS[-1], ['done "Step 1: get a Splitwise key."\n', f'done "{why}"\n'],
                            {quick.DO_IT: True}, earlier=FIRST)
    res = await e.run()
    assert len(e.planner.requests) == 2 and res.outcome == DONE and res.line == why and res.acted == 0
    assert sum(1 for name, _ in q.asked if name == quick.DO_IT) == 1  # asked once, never in a loop
    assert not any(c[0] == "act" for c in d.calls)


async def test_an_answer_only_request_may_end_with_nothing_done():
    e, _, _, q = _engine("what does step 2 mean", ['done "It makes the Google Sheet the sync writes to."\n'],
                         {quick.DO_IT: False}, earlier=FIRST)
    res = await e.run()
    assert len(e.planner.requests) == 1 and res.outcome == DONE and res.acted == 0
    e, _, _, q = _engine("tell me step 2 once more", ['done "Create the sheet."\n'], {quick.DO_IT: False})
    res = await e.run()
    assert len(e.planner.requests) == 1 and res.outcome == DONE
    assert [name for name, _ in q.asked] == [quick.DO_IT]  # the decision call judged it, not a word table


async def test_no_answer_from_the_decision_call_lets_the_done_stand():
    """Offline (no model, a timeout): no word table guesses; the done stands."""
    e, _, _, _ = _engine(FOLLOW_UPS[-1], ['done "Step 1: get a Splitwise key."\n'],
                         {quick.DO_IT: RuntimeError("busy")}, earlier=FIRST)
    res = await e.run()
    assert len(e.planner.requests) == 1 and res.outcome == DONE


async def test_a_sign_in_step_is_handed_to_the_user():
    e, d, host, _ = _engine(FOLLOW_UPS[-1], ['done "Step 1: sign in."\n', 'type @4 "hunter2"\n'],
                            {quick.DO_IT: True}, earlier=FIRST, password=True)
    res = await e.run()
    assert res.outcome == REFUSED and "password" in res.line.lower()
    assert not any(c[0] == "act" for c in d.calls)  # never typed: the user's own step, with the reason


async def test_a_dry_run_is_never_pushed_to_act():
    e = Engine(goal=FOLLOW_UPS[-1], earlier=FIRST, driver=mail_driver(), planner=ScriptedPlanner(['done "ok"\n']),
               host=RecHost(), quick=quick.ScriptedQuick({quick.DO_IT: True}))
    res = await e.run()
    assert res.outcome == DONE and len(e.planner.requests) == 1
