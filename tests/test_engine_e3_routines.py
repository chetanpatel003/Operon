"""E3: run it again. A finished task is saved as a routine and rerun by name. The model decides (it writes `routine save`
or `routine run`; no word table). A rerun plans again on the fresh screen from the routine's own words, through safety,
act() and the gate on every step. No typed secret value is saved. Fakes only."""

from __future__ import annotations

import json
import os

import pytest

from backend.companion import loop as agent_loop
from backend.companion.engine import config as engine_config, entry, modes, routines
from backend.companion.engine.loop import DONE, PLANNED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner, build_prompt
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_desktop_driver import Turn


def drive():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


# -- the store ---------------------------------------------------------------------------------------------------------

def test_save_get_and_a_close_name():
    r = routines.save("Morning tabs", "open my mail and my calendar", ["Open mail", '  Click "Calendar"'])
    assert r["name"] == "Morning tabs" and routines.get("morning tabs")["goal"] == "open my mail and my calendar"
    assert routines.get("my morning tabs")["id"] == "morning-tabs"
    assert routines.get("evening") is None
    p = routines._dir() / "morning-tabs.json"
    assert oct(p.stat().st_mode & 0o777) == "0o600"


def test_no_secret_value_is_saved():
    r = routines.save("bank", "log in with password hunter2 and pin 4321 then open statements", [])
    text = json.dumps(r)
    assert "hunter2" not in text and "4321" not in text and "[removed]" in text
    os.environ["OCULIZ_X_SECRET"] = "sk-test-1234567890abcdefghij"
    try:
        r = routines.save("api", "paste sk-test-1234567890abcdefghij into the box", [])
        assert "sk-test-1234567890abcdefghij" not in json.dumps(r)
    finally:
        del os.environ["OCULIZ_X_SECRET"]


def test_empty_names_and_goals_are_refused_and_the_store_has_a_cap(monkeypatch):
    assert routines.save("", "x", []) is None and routines.save("x", "  ", []) is None
    monkeypatch.setattr(routines, "MAX_ROUTINES", 2)
    assert routines.save("a", "g", []) and routines.save("b", "g", [])
    assert routines.save("c", "g", []) is None
    assert routines.save("a", "g2", [])["goal"] == "g2"  # replacing one is fine


# -- the planner sees names and the last task, nothing else -------------------------------------------------------------

async def test_the_planner_is_told_the_routine_names_and_the_last_task():
    routines.save("Morning tabs", "open my mail", [])
    plan = ScriptedPlanner(['done "ok"\n'])
    await Engine(goal="x", driver=mail_driver(), planner=plan, host=RecHost(),
                 last_task={"goal": "email sam", "steps": []}).run()
    prompt = build_prompt(plan.requests[0])
    assert 'ROUTINES the user saved: "Morning tabs"' in prompt and 'LAST TASK (finished): "email sam"' in prompt
    assert "open my mail" not in prompt  # a routine's words reach the planner only when it is run


# -- save ---------------------------------------------------------------------------------------------------------------

async def test_routine_save_keeps_the_last_task():
    res = await Engine(goal="save that as morning tabs", driver=mail_driver(),
                       planner=ScriptedPlanner(['routine save "morning tabs"\n']), host=RecHost(),
                       last_task={"goal": "open my mail", "steps": ["Open mail", '  Click "To"']}).run()
    assert res.outcome == DONE and res.line == 'Saved as a routine: "morning tabs".'
    assert routines.get("morning tabs")["steps"] == ["Open mail", '  Click "To"']


async def test_routine_save_with_nothing_finished_says_so():
    res = await Engine(goal="save that", driver=mail_driver(), planner=ScriptedPlanner(['routine save "x"\n']),
                       host=RecHost()).run()
    assert res.outcome == DONE and "no finished task" in res.line and routines.names() == []


# -- run ----------------------------------------------------------------------------------------------------------------

async def test_a_rerun_plans_again_on_the_fresh_screen_from_the_routines_words():
    drive()
    routines.save("morning tabs", "write sam@example.com in the To field", ['  Type into "To"'])
    d = mail_driver()
    actor = DirectActor(d)
    host = RecHost()
    plan = ScriptedPlanner(['routine run "morning tabs"\n', 'type @1 "sam@example.com"\ndone "Done again."\n'])
    eng = Engine(goal="do my morning tabs again", driver=d, planner=plan, host=host, actor=actor)
    res = await eng.run()
    assert res.outcome == DONE and res.line == "Done again."
    assert len(plan.requests) == 2 and plan.requests[1].goal == "write sam@example.com in the To field"
    assert 'ROUTINE "morning tabs"' in plan.requests[1].history
    assert [c[0].text for c in actor.calls] == ["sam@example.com"]  # typed through the actor (act() and the gate)
    assert routines.get("morning tabs")["runs"] == 1 and eng.routine_action == "run"


async def test_a_rerun_still_goes_through_safety():
    """The routine's words don't buy anything: a value they never gave is still refused, a risky name still asks."""
    drive()
    routines.save("send it", "send the draft", [])
    d = mail_driver()
    actor = DirectActor(d)
    host = RecHost(confirm=False)
    res = await Engine(goal="send it again", driver=d, planner=ScriptedPlanner(['routine run "send it"\n',
                                                                                 "click @3\n"]),
                       host=host, actor=actor).run()
    assert res.outcome == "declined" and actor.calls == [] and any('"Send"' in c for c in host.cards)  # 20 Dec: a Send press's card says to whom, or which button it presses (asked_send.send_card)


async def test_an_unknown_routine_says_so_and_a_routine_never_starts_another():
    res = await Engine(goal="do my evening thing", driver=mail_driver(),
                       planner=ScriptedPlanner(['routine run "evening"\n']), host=RecHost()).run()
    assert res.outcome == DONE and "don't have a routine" in res.line
    routines.save("a", "open my mail", [])
    routines.save("b", "open my calendar", [])
    plan = ScriptedPlanner(['routine run "a"\n', 'routine run "b"\ndone "x"\n'])
    eng = Engine(goal="do a", driver=mail_driver(), planner=plan, host=RecHost())
    await eng.run()
    assert eng.goal == "open my mail"


async def test_a_dry_run_of_a_routine_shows_its_fresh_plan():
    routines.save("tabs", "click the To field", [])
    host = RecHost()
    plan = ScriptedPlanner(['routine run "tabs"\n', "click @1\n"])
    res = await Engine(goal="do tabs again", driver=mail_driver(), planner=plan, host=host).run()
    assert res.outcome == PLANNED and any('Click "To"' in ln for ln in host.plans[0])


def test_a_bad_routine_line_counts_as_a_bad_line():
    import asyncio

    eng = Engine(goal="x", driver=mail_driver(), planner=ScriptedPlanner(['routine delete "x"\n']), host=RecHost())
    asyncio.get_event_loop_policy()
    res = asyncio.run(eng.run())
    assert eng._bad == 1 and res.outcome == PLANNED


# -- the entry keeps the last finished task, in memory only --------------------------------------------------------------

@pytest.mark.engine_routing
async def test_the_entry_remembers_the_last_finished_task_but_not_a_save(monkeypatch):
    engine_config.set_disclosure_seen()

    async def quiet(turn, host, msg, wait_s=30):
        pass

    monkeypatch.setattr(agent_loop, "_say", quiet)
    d = mail_driver()

    async def driver_factory(turn, mode):
        return d

    monkeypatch.setattr(entry, "DRIVER_FACTORY", driver_factory)
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    monkeypatch.setattr(entry, "LAST_TASK", None)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: ScriptedPlanner(["click @1\n"]))
    t = Turn()
    t.tinfo, t.answer, t.turn_id = {}, "dismiss", "t-e3"
    await entry.run(t, None, "click the To field")
    assert entry.LAST_TASK["goal"] == "click the To field"
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: ScriptedPlanner(['routine save "to field"\n']))
    await entry.run(t, None, "save that as to field")
    assert routines.get("to field")["goal"] == "click the To field"
    assert entry.LAST_TASK["goal"] == "click the To field"  # the save itself is never the last task
