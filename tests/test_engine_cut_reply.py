"""Bug 14: a planner reply that stops early leaves a half-written last line ("click @"). Whether a line is cut or wrong
is told by how the stream ended (planner.ended), never by its words: a cut one isn't run and isn't a mistake, and the
planner is asked again. Scripted planner and fake streams, no model."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace as NS

import httpx
import pytest

from backend.companion import brain
from backend.companion.autopilot import decide, translator
from backend.companion.autopilot.decide import DecideRequest
from backend.companion.autopilot.types import Lane, Observation
from backend.companion.engine import models
from backend.companion.engine.lines import LineReader
from backend.companion.engine.loop import DONE, FAILED, Engine, EngineLimits
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import PlannerError, PlanRequest, ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow

OBS = Observation(Lane.WEB, ())


async def run(replies, ends=(), mode=Mode.DRIVE, planner=None, **limits):
    allow(Mode.DRIVE)
    d = mail_driver()
    e = Engine(goal="scroll to see amazon", driver=d, planner=planner or ScriptedPlanner(replies, ends=ends),
               host=RecHost(), actor=DirectActor(d), mode=mode, limits=EngineLimits(**limits))
    e.ran = []
    act = e._command

    async def command(cmd, *a, **k):
        e.ran.append(cmd.kind.value)
        return await act(cmd, *a, **k)
    e._command = command
    res = await e.run()
    e.cuts = [r for r in e.trace.records if r["event"] == "planner" and r.get("outcome") == "cut"]
    e.wrong = [r["reason"] for r in e.trace.records if r["event"] == "line" and r.get("ok") is False]
    return e, res


# -- the loop --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("why", ["timeout", "length", "closed"])
async def test_a_cut_line_is_not_run_not_a_mistake_and_asked_again_once(why):
    e, res = await run(["click @", 'done "ok"\n'], ends=[why])
    assert res.outcome == DONE and e._bad == 0 and e.ran == [] and e.wrong == [] and e.looks == 2
    told = e.planner.requests[1].history
    assert told.count("CUT OFF") == 1 and "NOT RUN: click @" in told and "COULD NOT BE READ" not in told
    assert [c["why"] for c in e.cuts] == [why] and "click" not in str(e.cuts)  # codes only


async def test_a_line_that_looks_whole_is_not_run_when_it_was_cut():
    """"scroll down" may have been on its way to "scroll down 5", "click @2" to "click @22"."""
    e, _ = await run(["scroll down", 'done "ok"\n'], ends=["length"])
    assert e.ran == [] and e._bad == 0


async def test_the_same_words_as_a_whole_line_are_a_mistake_however_the_reply_ended():
    for ends in ((), ("closed",)):
        e, res = await run(["click @\n", 'done "ok"\n'], ends=ends)
        assert e._bad == 1 and e.wrong == ["bad_argument"] and res.outcome == DONE
        assert "NOT RUN (bad_argument" in e.planner.requests[1].history


async def test_a_reply_that_ended_by_itself_may_leave_out_its_last_newline():
    e, res = await run(["scroll down 5", 'done "ok"'])
    assert e.ran == ["scroll"] and res.outcome == DONE and not e.cuts


async def test_the_commands_before_the_cut_line_are_kept():
    e, res = await run(["scroll down 5\nscroll down 3\nclick @", 'done "ok"\n'], ends=["closed"])
    assert e.ran == ["scroll", "scroll"] and e._bad == 0 and res.outcome == DONE
    assert "NOT RUN: click @" in e.planner.requests[1].history


async def test_a_sentence_before_the_cut_line_is_no_mistake_either():
    e, _ = await run(["I will click it now.\nclick @", 'done "ok"\n'], ends=["closed"])
    assert e._bad == 0 and e.wrong == ["prose"]


async def test_a_half_answer_is_not_the_answer_and_a_whole_one_is():
    e, res = await run(['done "The three trains are', 'done "All three."\n'], ends=["length"])
    assert res.line == "All three." and e.looks == 2
    e, res = await run(['done "All three."\n'], ends=["closed"])
    assert res.line == "All three." and e.looks == 1


async def test_a_line_said_before_the_cut_does_not_end_the_task():
    e, res = await run(['say "Looking."\nclick @', 'done "ok"\n'], ends=["closed"])
    assert res.outcome == DONE and res.line == "ok" and e.looks == 2


async def test_replies_that_are_always_cut_end_the_task():
    e, res = await run(["click @"] * 9, ends=["closed"] * 9)
    assert res.outcome == FAILED and "partway" in res.line and e.looks == 3 and e._bad == 0


async def test_a_dry_run_plans_again_after_a_cut():
    e, _ = await run(["click @", "scroll down 5\n"], ends=["closed"], mode=Mode.DRY_RUN)
    assert len(e.planner.requests) == 2 and e._bad == 0


def test_the_reader_tells_the_whole_lines_from_the_cut_one():
    r = LineReader()
    assert r.feed("scroll down\nclick @") == ["scroll down"]
    assert r.cut() == ([], "click @") and r.flush() == []
    r.feed('done "Two lines:\none"\n')
    assert r.cut() == (['done "Two lines:\none"'], "")
    r.feed('done "Two lines:\n')
    assert r.cut() == ([], 'done "Two lines:')


# -- how the real planner's stream ended --------------------------------------------------------------------------------
@pytest.fixture
def stream(monkeypatch):
    """stream(pieces, error=None, **meter): what brain.stream yields, raises and reports."""
    async def for_screen(strong=False):
        return "oculiz_ai", ""
    monkeypatch.setattr(brain, "for_screen", for_screen)

    def be(pieces, error=None, **got):
        async def fake(tool, model, system, messages, image, meter=None, kind=""):
            for p in pieces:
                yield p
            if error is not None:
                raise error
            meter.update(got)
        monkeypatch.setattr(brain, "stream", fake)
    return be


async def plan():
    p = models.BrainPlanner()
    return "".join([c async for c in p.stream(PlanRequest(goal="g", observation=OBS))]), p.ended


async def test_the_planner_says_how_its_reply_ended(stream):
    stream(["click @2\n"])
    assert await plan() == ("click @2\n", "")
    stream(["click @"], ended="length")
    assert await plan() == ("click @", "length")
    stream(["click @"], brain.ModelTimeout("slow", first_token=False))
    assert await plan() == ("click @", "timeout")
    for e in (brain.ModelClientError("oculiz-ai", "upstream"), httpx.RemoteProtocolError("closed")):
        stream(["click @"], e)
        assert await plan() == ("click @", "closed")
    stream(["scroll down 5\n"] * 400)
    text, ended = await plan()
    assert ended == "length" and len(text) < models.MAX_REPLY_CHARS + 20


async def test_a_call_that_failed_before_a_word_or_ran_out_of_credits_is_still_an_error(stream):
    for pieces, e in (([], brain.ModelTimeout("slow")), ([], brain.ModelClientError("oculiz-ai", "busy")),
                      (["click @"], brain.ModelClientError("oculiz-ai", "no credits", is_quota_error=True))):
        stream(pieces, e)
        with pytest.raises(PlannerError):
            await plan()


# -- the client ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("finish,usage,ended", [
    ("stop", True, ""), ("stop", False, ""), (None, True, ""), ("length", True, "length"), (None, False, "closed"),
    ("error", False, "closed"), ("content_filter", True, "closed")])
async def test_the_client_reads_how_the_stream_ended(monkeypatch, finish, usage, ended):
    import openai

    from backend import oculiz_account
    from backend.clients.oculiz_ai_client import OculizAIClient

    async def chunks():
        yield NS(choices=[NS(delta=NS(content="click @"), finish_reason=None)], usage=None, model="m")
        if finish:
            yield NS(choices=[NS(delta=NS(content=None), finish_reason=finish)], usage=None, model="m")
        if usage:
            yield NS(choices=[], usage=NS(prompt_tokens=1, completion_tokens=1), model="m")

    async def create(**kw):
        return NS(headers={}, status_code=200, parse=chunks)
    made = NS(chat=NS(completions=NS(with_raw_response=NS(create=create))))
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kw: made)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "tok")
    monkeypatch.setattr(oculiz_account, "signed_in", lambda: True)
    monkeypatch.setattr(brain, "get_client", lambda tool: OculizAIClient())
    meter: dict = {}
    assert [c async for c in brain.stream("oculiz_ai", "", "s", [], None, meter)] == ["click @"]
    assert meter.get("ended", "") == ended


# -- Autopilot's Decide: a stop never hands on half a line ---------------------------------------------------------------
@pytest.mark.parametrize("pieces,want", [
    (['type @1 "a"\n', "click @"], 'type @1 "a"\n'),  # the idle stop, while the second line was being written
    (["scroll down\n", "click @2"], "scroll down\n"),  # it may have become @22
    (['type @1 "a"\ntype @2 "b"\nkey "Enter"\nscr'], 'type @1 "a"\ntype @2 "b"\nkey "Enter"\n')])  # three whole lines
async def test_decide_never_hands_on_half_a_line(monkeypatch, pieces, want):
    async def pick():
        return "oculiz_ai", ""

    async def slow(*a, **k):
        for p in pieces:
            yield p
        await asyncio.sleep(30)
    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "stream", slow)
    text = (await decide.BrainDecider().decide(DecideRequest("g", OBS))).text
    assert text == want and all(p.ok for p in translator.translate_many(text))
