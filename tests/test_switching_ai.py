"""Bug 182: which AI answers changes on code's word alone only when the whole request is that switch. A name inside a
longer sentence is the planner's to read (`switch_ai "…"`). An AI the user picked that fails is stood in for by Oculiz AI
for that request, said once; the saved choice stays."""
import asyncio

import pytest

from backend.clients.base import ModelClientError
from backend.companion import brain, intent, router
from backend.companion.engine import model_switch
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.models import BrainPlanner
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import RecHost
from tests.test_engine_e4_polish import mail_driver


@pytest.fixture
def ais(monkeypatch):
    have = ["oculiz_ai", "claude", "gemini"]

    async def connected():
        return list(have)

    async def model_for(tool):
        return "oculiz-ai" if tool == "oculiz_ai" else f"{tool}-m"

    monkeypatch.setattr(brain.registry, "connected_tools", connected)
    monkeypatch.setattr(brain, "_model_for", model_for)
    brain.set_choice("auto")
    yield have
    brain.set_choice("auto")


@pytest.mark.parametrize("words,choice", [
    ("switch to Claude", "claude"), ("Use Gemini.", "gemini"), ("oculiz, switch back to gemini please", "gemini"),
    ("change the model to Claude", "claude"), ("use chatgpt for this", "gpt4o"), ("use the Claude model", "claude"),
    ("go back to Oculiz", "auto"), ("switch back to Oculiz AI", "auto"), ("go back to auto", "auto"),
    ("use the default model", "auto"), ("route to the best model", "best"), ("pick Claude as the AI", "claude")])
def test_a_request_that_is_only_a_switch(words, choice):
    assert model_switch.asked(words) == choice and intent.model_command(words) == choice


@pytest.mark.parametrize("words", [
    "go to the Google Meet", "go to google docs", "switch to google chrome", "use google maps", "switch to google",
    "ask claude to draw a boat", "use claude for this and summarise the sheet", "open claude", "go to gemini",
    "switch to the claude tab", "switch to the gemini app", "select Claude", "choose the best one", "select default",
    "talk to Claude", "use the best photo", "use local", "go back to Claude", "try the perplexity site",
    "send gpt notes to Mira", "is claude better than gemini?", "don't use claude", ""])
def test_anything_more_or_anything_else_is_not_codes_to_decide(words):
    assert model_switch.asked(words) is None and intent.model_command(words) is None
    r = router.shortcut(router.Request(text=words))
    assert r is None or r.name != "model_switch"


async def _run(goal, lines, **kw):
    host, plan = RecHost(), ScriptedPlanner(lines)
    res = await Engine(goal=goal, driver=mail_driver(), planner=plan, host=host, **kw).run()
    return res, host, plan


async def test_the_planner_switches_and_does_the_rest(ais):
    res, host, plan = await _run("use claude for this and tell me the title", ['switch_ai "Claude"\n', 'done "Inbox."\n'])
    assert res.outcome == DONE and res.line == "Inbox." and brain.current_choice() == "claude"
    assert len(plan.requests) == 2 and "NOW ANSWERS" in plan.requests[1].history


async def test_an_ai_the_user_never_named_is_not_switched_to(ais):
    """What a page says can't change the user's AI."""
    res, host, _ = await _run("tell me the title", ['switch_ai "Gemini"\n', 'done "Inbox."\n'])
    assert brain.current_choice() == "auto" and res.line == "Inbox."


async def test_a_switch_to_an_ai_that_isnt_connected_says_so(ais):
    ais.remove("claude")
    res, host, _ = await _run("ask claude to read the title", ['switch_ai "Claude"\n', 'done "x"\n'])
    assert "isn't connected" in res.line and brain.current_choice() == "auto"


async def test_going_back_to_oculiz_needs_no_ai(ais, monkeypatch):
    monkeypatch.setattr(brain, "stream", lambda *a, **k: pytest.fail("no model call"))
    brain.set_choice("gemini")
    assert "Oculiz AI" in await model_switch.handle("go back to Oculiz")
    assert brain.current_choice() == "auto"


# -- the picked AI fails ---------------------------------------------------------------------------------------------------
@pytest.fixture
def calls(monkeypatch):
    """brain.stream: `broken` tools fail as told; the rest answer."""
    seen, broken = [], {}

    async def stream(tool, model, system, messages, image, meter=None, kind=""):
        seen.append(tool)
        if tool in broken:
            how = broken[tool]
            if how == "hang":
                await asyncio.sleep(30)
            raise how
        yield 'done "Inbox."\n'

    monkeypatch.setattr(brain, "stream", stream)
    stream.seen, stream.broken = seen, broken
    return stream


BAD = [ModelClientError("gemini", "bad key"), brain.ModelTimeout("slow"),
       ModelClientError("gemini", "no quota", is_quota_error=True), "hang"]


@pytest.mark.parametrize("how", BAD)
async def test_a_picked_ai_that_fails_is_stood_in_for_and_said_once(ais, calls, how):
    from backend.companion.engine.loop import EngineLimits

    brain.set_choice("gemini")
    calls.broken["gemini"] = how
    host = RecHost()
    res = await Engine(goal="tell me the title", driver=mail_driver(), planner=BrainPlanner(), host=host,
                       limits=EngineLimits(first_word_s=0.2)).run()
    assert res.outcome == DONE and res.line == "Inbox."
    assert calls.seen == ["gemini", "oculiz_ai"]  # not the failed one a second time
    said = [x for x in host.said if brain.label("gemini") in x]
    assert len(said) == 1 and "go back to Oculiz" in said[0]
    assert brain.current_choice() == "gemini"  # the user's choice is theirs


async def test_when_oculiz_ai_fails_too_the_task_ends(ais, calls):
    brain.set_choice("gemini")
    calls.broken.update(gemini=ModelClientError("gemini", "x"), oculiz_ai=ModelClientError("oculiz-ai", "busy"))
    res = await Engine(goal="tell me the title", driver=mail_driver(), planner=BrainPlanner(), host=RecHost()).run()
    assert res.outcome == FAILED and calls.seen == ["gemini", "oculiz_ai"]


async def test_with_no_oculiz_ai_the_failed_one_is_named(ais, calls):
    ais.remove("oculiz_ai")
    brain.set_choice("gemini")
    calls.broken["gemini"] = ModelClientError("gemini", "x")
    res = await Engine(goal="tell me the title", driver=mail_driver(), planner=BrainPlanner(), host=RecHost()).run()
    assert res.outcome == FAILED and brain.label("gemini") in res.line and calls.seen == ["gemini"]


async def test_files_stands_in_too(ais, calls):
    from types import SimpleNamespace as NS

    from backend.companion import files_loop

    said = []
    turn = NS(tool="gemini", model="gemini-m", meter={}, tinfo={}, cancel=asyncio.Event(), mode="companion", work=False,
              emit=said.append)
    calls.broken["gemini"] = ModelClientError("gemini", "x")
    assert await files_loop._ask(turn, "s", "u") == 'done "Inbox."\n'
    assert await files_loop._ask(turn, "s", "u") == 'done "Inbox."\n'
    assert calls.seen == ["gemini", "oculiz_ai", "oculiz_ai"]
    assert len([e for e in said if e.get("type") == "notice" and brain.label("gemini") in e["message"]]) == 1


async def test_auto_is_oculiz_ai_for_the_stronger_planner_too(ais, calls, monkeypatch):
    """Bug 186: after a miss, auto took the strongest of the user's own AIs, which they hadn't chosen."""
    from backend import ai_models

    monkeypatch.setitem(ai_models._status, "kinds", ["engine_hard"])
    plan, host = BrainPlanner(), RecHost()
    plan.escalate()
    res = await Engine(goal="tell me the title", driver=mail_driver(), planner=plan, host=host).run()
    assert res.outcome == DONE and calls.seen == ["oculiz_ai"] and not any("didn't answer" in x for x in host.said)


async def test_a_picked_ai_is_kept_for_it_and_stood_in_for(ais, calls):
    brain.set_choice("claude")
    calls.broken["claude"] = brain.ModelTimeout("slow")
    plan = BrainPlanner()
    plan.escalate()
    res = await Engine(goal="tell me the title", driver=mail_driver(), planner=plan, host=RecHost()).run()
    assert res.outcome == DONE and calls.seen == ["claude", "oculiz_ai"] and brain.current_choice() == "claude"
