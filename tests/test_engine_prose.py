"""Bug 7 (live, 24 Dec, eng-d66d0b80a2, "scroll to see amazon and open the url"): the planner wrote a sentence before
each scroll; the third sentence ended the task as "The AI's plan didn't make sense". What a reply is worth is decided
at its end: one that ran a command is no mistake. Scripted planner, no model."""

from __future__ import annotations

import inspect
import re

import pytest

from backend.companion.autopilot.translator import FIRST_WORDS, _VERBS
from backend.companion.engine import loop
from backend.companion.engine.lines import ENGINE_WORDS, is_attempt
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow

SAYS = "I can't see an Amazon link on this page. The user asked to scroll down, so I will do that."


async def run(replies):
    allow(Mode.DRIVE)
    d = mail_driver()
    e = Engine(goal="scroll to see amazon and open the url", driver=d, planner=ScriptedPlanner(replies),
               host=RecHost(), actor=DirectActor(d), mode=Mode.DRIVE)
    e.ran = []
    act = e._command

    async def command(cmd, *a, **k):
        e.ran.append(cmd.kind.value)
        return await act(cmd, *a, **k)
    e._command = command
    res = await e.run()
    e.reasons = [r.get("reason") for r in e.trace.records if r["event"] == "line" and r.get("ok") is False]
    return e, res


async def test_a_sentence_before_each_command_never_ends_the_task():
    e, res = await run([f'{SAYS}\nstep "Scroll"\nscroll down 5\n'] * 4 + ['done "ok"\n'])
    assert e.ran == ["scroll"] * 4 and res.outcome == DONE and e._bad == 0
    assert e.reasons == ["prose"] * 4  # traced, never run


async def test_replies_of_prose_only_still_end_it():
    e, res = await run([f"{SAYS}\nIt has three columns.\nNothing else.\n"] * 5)
    assert res.outcome == FAILED and "didn't make sense" in res.line and e.ran == []
    assert e.looks == 3 and e.reasons == ["prose"] * 9  # one mistake a reply, however many lines


async def test_a_cut_off_command_is_a_mistake_and_the_planner_is_told_why():
    e, res = await run(["click @", 'done "ok"\n'])
    assert e._bad == 1 and e.reasons == ["bad_argument"] and e.ran == [] and res.outcome == DONE
    told = e.planner.requests[1].history
    assert "NOT RUN (bad_argument: ref must look like @12): click @" in told and "COULD NOT BE READ" in told
    e, res = await run(["click @"] * 5)
    assert res.outcome == FAILED and e.looks == 3


async def test_a_cut_off_command_after_one_that_ran_is_told_but_is_no_mistake():
    e, _ = await run(["scroll down 5\nclick @", 'done "ok"\n'])
    assert e._bad == 0 and e.ran == ["scroll"] and "NOT RUN (bad_argument" in e.planner.requests[1].history


async def test_an_answer_told_in_plain_lines_is_asked_for_again_and_ends_the_task():
    """Calculator, 19 Dec: three plain lines are one mistake; the next reply's done is the answer."""
    e, res = await run(["The sum is 56.\nIt is on the screen.\nNothing else to do.\n", 'done "The sum is 56."\n'])
    assert res.outcome == DONE and res.line == "The sum is 56." and e._bad == 1


@pytest.mark.parametrize("line,attempt", [
    ("click @", True), ("Scroll sideways", True), ("open the door", True), ('files x', True), ("routine", True),
    (SAYS, False), ("The click worked.", False), ("1. click @3", False), ("", False), ("clicking @3", False)])
def test_a_line_is_an_attempt_by_its_first_word_only(line, attempt):
    assert is_attempt(line) is attempt


def test_the_words_are_the_languages_own():
    assert FIRST_WORDS >= set(_VERBS)
    src = inspect.getsource(loop.Engine._line) + inspect.getsource(loop.Engine._run_line)
    read_here = {w for w in re.findall(r'"([a-z_]+) "', src)} | {"screen"}
    assert read_here == ENGINE_WORDS  # a word the engine learns to read is added there too
