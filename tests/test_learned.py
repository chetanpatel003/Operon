"""Recipes learned from runs that worked (architecture item 5, 18 Dec): a verified done keeps its steps by control
name, for the next task like it in the same app or site; never a typed value; a way that keeps failing is dropped."""

from __future__ import annotations

import json

import pytest

from backend import paths
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Lane
from backend.companion.engine import learned, modes
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost


@pytest.fixture
def drive():
    modes.set_consent(Mode.DRIVE, True)
    yield Mode.DRIVE
    modes.set_consent(Mode.DRIVE, False)


def test_a_recipe_is_found_for_a_similar_task_in_the_same_place_only():
    learned.learn("https://www.irctc.co.in/nget", "book a train from Pune to Mumbai tomorrow",
                  ['type into "From"', 'type into "To"', 'click "Search"'])
    r = learned.find("https://irctc.co.in/", "book train Delhi to Agra tomorrow")
    assert r is not None and r["steps"][-1] == 'click "Search"'
    assert learned.find("https://www.makemytrip.com/", "book a train from Pune to Mumbai tomorrow") is None
    assert learned.find("https://irctc.co.in/", "cancel my ticket refund status") is None
    assert "A WAY THAT WORKED HERE BEFORE" in learned.hint(r)


def test_a_way_that_fails_twice_is_dropped():
    learned.learn("Excel", "make a pivot of sales by region", ['click "Insert"', 'click "PivotTable"'])
    r = learned.find("Excel", "pivot of sales by region")
    learned.outcome("Excel", r, False)
    assert learned.find("Excel", "pivot of sales by region") is not None
    learned.outcome("Excel", r, False)
    assert learned.find("Excel", "pivot of sales by region") is None


def _form():
    s = Screen("form", [FakeControl("textbox", "Name"), FakeControl("button", "Save")], data_text="Profile",
               title="Profile", where="https://accounts.example.com/profile")
    return FakeDriver([s], lane=Lane.WEB)


async def test_a_verified_run_is_learned_without_its_typed_values_and_shown_next_time(drive):
    d = _form()
    plan = ScriptedPlanner(['type @1 "Sam Qwerty"\nclick @2\n', 'done "Saved."\n'])
    res = await Engine(goal="change my profile name to Sam Qwerty and save it", driver=d, planner=plan, host=RecHost(),
                       actor=DirectActor(d), mode=drive).run()
    assert res.outcome == "done"
    files = list((paths.data_dir() / "engine-learned").glob("*.json"))
    raw = "".join(f.read_text(encoding="utf-8") for f in files)
    steps = json.loads(raw)[0]["steps"]
    assert steps == ['type into "Name"', 'click "Save"'] and "Qwerty" not in json.dumps(steps)

    d2 = _form()
    plan2 = ScriptedPlanner(['done "Nothing to change."\n'])
    await Engine(goal="change the profile name and save", driver=d2, planner=plan2, host=RecHost(),
                 actor=DirectActor(d2), mode=drive).run()
    assert 'A WAY THAT WORKED HERE BEFORE' in plan2.requests[0].context
    assert 'type into "Name"' in plan2.requests[0].context


async def test_a_run_with_a_failed_check_teaches_nothing(drive):
    class Mangle(FakeDriver):
        async def act(self, command):
            res = await super().act(command)
            for c, fc in self._visible():
                if c.role == "textbox":
                    fc.value = "something else"
            return res

    s = Screen("form", [FakeControl("textbox", "Name"), FakeControl("button", "Save")], data_text="Profile",
               title="Profile", where="https://accounts.example.com/profile")
    d = Mangle([s], lane=Lane.WEB)
    plan = ScriptedPlanner(['type @1 "Sam"\nclick @2\ndone "Saved."\n'] * 30)
    await Engine(goal="rename me to Sam", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                 mode=drive).run()
    assert not list((paths.data_dir() / "engine-learned").glob("*.json"))


def test_live_23dec_a_messy_run_is_never_kept_as_the_way():
    """A run that searched twice, clicked the chat twice and guessed a spot was kept and replayed, worse each time."""
    messy = ['open url "https://www.amazon.in"', 'type into "Search Amazon.in"', 'key "Enter"',
             'type into "Search Amazon.in"', 'key "Enter"', 'click "Bitchless Bros"', 'click "Bitchless Bros"']
    assert learned.wasteful(messy)
    clean = ['open url "https://www.amazon.in"', 'type into "Search Amazon.in"', 'key "Enter"',
             'click "Address and search bar"', 'key "cmd+c"', 'open app "WhatsApp"', 'key "Enter"']
    assert not learned.wasteful(clean)
