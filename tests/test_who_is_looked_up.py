"""Bug 179: whom a task looks up is read from what it really searches for, in any wording and language, not from the one
shape "send ... to NAME". A search that found nobody isn't typed again. Made-up names, fakes only."""
import pytest

from backend.companion.autopilot.types import CommandKind
from backend.companion.engine import alike, modes, quick
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost
from tests.test_name_heard_differently import CHATS, Chats


class Stale(Chats):
    """The list keeps the old chats while the page says there are no results (live, 27 Dec)."""

    async def act(self, command):
        rows, self.rows = self.rows, []
        self.rows = rows
        from backend.companion.autopilot.fake_driver import FakeDriver
        return await FakeDriver.act(self, command)


async def run(goal, *replies, person=True, cls=Chats, rows=CHATS, answer=None):
    modes.set_consent(Mode.DRIVE, True)
    try:
        d, host = cls(list(rows), "listitem"), RecHost(confirm=False)
        host.answer = answer
        q = quick.ScriptedQuick({quick.PERSON: person, quick.KIND: "send", quick.RISK: 0.1, quick.DO_IT: False})
        plan = ScriptedPlanner([*replies, 'done "Stopped here"\n'])
        await Engine(goal=goal, driver=d, host=host, actor=DirectActor(d), mode=Mode.DRIVE, planner=plan, quick=q).run()
        acts = [x[1] for x in d.calls if x[0] == "act"]
        told = "\n".join(str(getattr(r, "history", "") or "") for r in plan.requests)
        return acts, told, host, [t for k, t in q.asked if k == quick.PERSON]
    finally:
        modes.set_consent(Mode.DRIVE, False)


SAID = ["message Mareesa hi", "Mareesa ko hi bhejo", "ping Mareesa saying hi", "call Mareesa", "envoie salut à Mareesa",
        "tell Mareesa I'm late"]


@pytest.mark.parametrize("goal", SAID)
@pytest.mark.parametrize("cls", [Chats, Stale])
async def test_nobody_by_that_name_in_any_wording(goal, cls):
    _a, told, _h, asked = await run(goal, 'type @1 "Mareesa"\n', cls=cls)
    assert 'NOBODY CALLED "Mareesa"' in told and '"Marisa Kohn"' in told
    assert len(asked) == 1 and "Mareesa" in asked[0]


@pytest.mark.parametrize("goal", SAID)
async def test_the_same_search_is_not_typed_again(goal):
    acts, told, *_ = await run(goal, *['type @1 "Mareesa"\n'] * 4)
    assert len([a for a in acts if a.kind == CommandKind.TYPE]) == 1 and "ALREADY SEARCHED" in told


async def test_another_spelling_is_searched():
    acts, *_ = await run("message Mareesa hi", 'type @1 "Mareesa"\n', 'type @1 "Marisa"\n')
    assert [a.text for a in acts if a.kind == CommandKind.TYPE] == ["Mareesa", "Marisa"]


async def test_one_that_only_sounds_like_it_is_not_opened():
    acts, told, _h, asked = await run("message Mareesa hi", 'click @2\n')
    assert "WAS NOT CLICKED" in told and not [a for a in acts if a.kind == CommandKind.CLICK] and len(asked) == 1


async def test_the_users_answer_opens_it():
    acts, *_ = await run("message Mareesa hi", 'ask "Did you mean Marisa Kohn?" ["Yes", "No"]\n', 'click @2\n', answer="Yes")
    assert len([a for a in acts if a.kind == CommandKind.CLICK]) == 1


@pytest.mark.parametrize("person", [False, None, RuntimeError("busy")])
async def test_a_thing_or_no_answer_is_as_before(person):
    """A song, a product, or a check that can't answer: nothing is said about people and nothing is held back."""
    acts, told, *_ = await run("find Mareesa and play it", 'type @1 "Mareesa"\n', 'type @1 "Mareesa"\n', person=person)
    assert "NOBODY" not in told and len([a for a in acts if a.kind == CommandKind.TYPE]) == 2
    acts, told, *_ = await run("find Mareesa and play it", 'click @2\n', person=person)
    assert "WAS NOT CLICKED" not in told and acts


async def test_somebody_found_costs_no_question_and_no_wait():
    acts, told, _h, asked = await run("message Marisa hi", 'type @1 "Marisa"\n', 'click @2\n')
    assert asked == [] and "NOBODY" not in told and [a.kind for a in acts] == [CommandKind.TYPE, CommandKind.CLICK]


async def test_results_that_come_late_are_waited_for():
    class Late(Chats):
        looks = 0

        async def observe(self):
            if self.looks and (n := self.looks - 1) == 0:
                self.screens["s"].controls[:] = self.page(["Mareesa Voss 10:00 hi"]).controls
            self.looks = max(self.looks - 1, 0)
            return await super().observe()

        async def act(self, command):
            res = await super().act(command)
            if command.kind == CommandKind.TYPE:
                self.looks = 3
            return res

    _a, told, *_ = await run("message Mareesa hi", 'type @1 "Mareesa"\n', cls=Late)
    assert "NOBODY" not in told
