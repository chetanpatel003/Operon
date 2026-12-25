"""Bug 107 (Chetan, 25 Dec 2026): "close the tabs" right after a GitHub task closed every tab, his own too. The planner saw
three buttons called just "Close" and wasn't told what the task before had opened. It is told both now, and to ask when
it isn't clear which ones are meant. What a real model does with it is for a live try: here only what it is told, and
that its answers run. Made-up names, fakes only."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.types import Control, Lane, Observation
from backend.companion.engine import tasks
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import SYSTEM, PlanRequest, ScriptedPlanner, build_prompt, sits_in
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow


def ctl(ref, role, name, box, **kw):
    return Control(ref=ref, role=role, name=name, box=box, **kw)


TABS = (ctl(1, "tab", "Recipes", (0, 0, 200, 30)), ctl(2, "tab", "Orbix hub", (200, 0, 200, 30)),
        ctl(3, "button", "Close", (180, 8, 14, 14)), ctl(4, "button", "Close", (380, 8, 14, 14)),
        ctl(5, "button", "Reload", (20, 40, 20, 20)))


def shown(controls, **kw):
    return build_prompt(PlanRequest(goal="close the tabs", observation=Observation(
        lane=Lane.DESKTOP, controls=tuple(controls), where="Browser"), **kw))


def test_each_close_says_which_tab_it_is_in():
    p = shown(TABS)
    assert '@3 button "Close" in tab "Recipes"' in p and '@4 button "Close" in tab "Orbix hub"' in p
    assert '@5 button "Reload"\n' in p


def test_a_rows_delete_says_which_row_and_the_nearest_holder_wins():
    rows = (ctl(1, "group", "Drafts", (0, 0, 500, 500)), ctl(2, "row", "Lamp", (0, 0, 500, 40)), ctl(3, "row", "Vase", (0, 40, 500, 40)),
            ctl(4, "button", "Delete", (450, 10, 20, 20)), ctl(5, "button", "Delete", (450, 50, 20, 20)))
    assert {k: v.name for k, v in sits_in(rows).items()} == {4: "Lamp", 5: "Vase"}


@pytest.mark.parametrize("controls", [
    TABS[:3],  # only one Close: its name says enough
    (TABS[0], ctl(3, "button", "Close", None), ctl(4, "button", "Close", (900, 900, 9, 9))),  # no place, or in nothing
    (ctl(1, "tab", "", (0, 0, 400, 30)), TABS[2], TABS[3]),  # a holder with no name
    (ctl(1, "tab", "Code", (0, 0, 400, 30), secure=True), TABS[2], TABS[3])])
def test_nothing_is_added_when_it_says_nothing_more(controls):
    assert sits_in(controls) == {}


def test_what_the_task_before_opened_is_kept_once_each_and_only_when_it_opened():
    t = tasks.TaskList("x")
    for line, kind, state in [("Open orbix.example", "open_url", tasks.DONE), ("Open orbix.example", "open_url", tasks.DONE),
                              ("Open Notes", "open_app", tasks.SKIPPED), ('Click "Open file"', "click", tasks.DONE),
                              ("Open it on YouTube", "open_url", tasks.DONE)]:
        t.add_command(line, kind, state)
    assert t.opened() == ["orbix.example", "YouTube"]


async def run(replies, last=None, goal="close the tabs"):
    allow(Mode.DRIVE)
    d, host = mail_driver(), RecHost()
    e = Engine(goal=goal, driver=d, planner=ScriptedPlanner(replies), host=host, actor=DirectActor(d), mode=Mode.DRIVE,
               last_task=last)
    return e, await e.run()


async def test_the_planner_is_told_what_the_last_task_opened():
    e, _ = await run(['done "ok"\n'], {"goal": "check orbix for news", "steps": [], "opened": ["orbix.example"]})
    assert 'LAST TASK (finished): "check orbix for news". IT OPENED: orbix.example' in e.planner.requests[0].context
    e, _ = await run(['done "ok"\n'], {"goal": "check orbix for news", "steps": []})
    assert "IT OPENED" not in e.planner.requests[0].context


@pytest.mark.parametrize("line", ['click @3 "Send" in row "Lamp"', 'click @3 in tab "Orbix hub"', 'click @3 "Send"', "click @3"])
async def test_a_line_that_copies_the_list_runs(line):
    e, res = await run([f"{line}\n", 'done "ok"\n'], goal="click Send")
    assert [c[0].ref for c in e.actor.calls] == [3] and res.outcome == DONE


def test_the_planner_is_told_to_be_sure_which_ones():
    assert "never what was there before it, unless they say all" in SYSTEM and "ask once, with the choices" in SYSTEM
