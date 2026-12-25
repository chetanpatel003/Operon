"""Bug 153 (live, 25 Dec, eng-8330501326): a person's name was heard as another one, searched for exactly as heard, "No
results", and nothing near it was tried or asked. Now the planner is told which names it saw are near it, and to ask;
one that only sounds like it is never opened without the user's answer. Made-up names and fakes only."""

from __future__ import annotations

import pytest

from backend.companion import commits
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind, Lane
from backend.companion.engine import alike, modes
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost

ASK = "Send a message to Mareesa on WhatsApp saying this is working"
CHATS = ["Marisa Kohn 10:02 ok", "2 unread messages Devraj Nair 09:10 see you", "Office Lunch, 1 unread message"]


@pytest.fixture(params=[True, False], ids=["real_app", "every_card_on"], autouse=True)
def only(request, monkeypatch):
    monkeypatch.setattr(commits, "ONLY", request.param)


class Chats(FakeDriver):
    """A search over a list of chats: once something is typed, only the names that start with it are left."""

    def __init__(self, rows, role):
        self.rows, self.role = rows, role
        super().__init__([self.page(rows)], lane=Lane.DESKTOP)

    def page(self, rows):
        return Screen("s", [FakeControl("textbox", "Search", box=(180, 30, 300, 30)),
                            *(FakeControl(self.role, r, box=(180, 80 + 60 * i, 300, 50)) for i, r in enumerate(rows))],
                      where="WhatsApp", title="WhatsApp")

    async def act(self, command):
        res = await super().act(command)
        if command.kind == CommandKind.TYPE:
            left = [r for r in self.rows if r.casefold().startswith(command.text.casefold())]
            self.screens["s"].controls[:] = self.page(left).controls
        return res


async def run(goal, *replies, rows=CHATS, role="listitem", answer=None):
    modes.set_consent(Mode.DRIVE, True)
    try:
        d = Chats(list(rows), role)
        host = RecHost(confirm=False)
        host.answer = answer
        plan = ScriptedPlanner([*replies, 'done "Stopped here"\n'])
        res = await Engine(goal=goal, driver=d, host=host, actor=DirectActor(d), mode=Mode.DRIVE, planner=plan).run()
        clicks = [x[1].ref for x in d.calls if x[0] == "act" and x[1].kind == CommandKind.CLICK]
        return clicks, "\n=====\n".join(str(getattr(r, "history", "") or "") for r in plan.requests), host, res
    finally:
        modes.set_consent(Mode.DRIVE, False)


@pytest.mark.parametrize("role", ["listitem", "button"])
async def test_a_search_that_finds_nobody_names_who_is_near(role):
    _c, told, host, _r = await run(ASK, 'type @1 "Mareesa"\n', role=role)
    assert 'NOBODY CALLED "Mareesa"' in told and '"Marisa Kohn"' in told and "Ask the user" in told
    assert "Devraj" not in told.split("NOBODY", 1)[1].split("\n")[0] and host.cards == []


async def test_nobody_near_it_asks_for_the_spelling():
    _c, told, *_ = await run(ASK, 'type @1 "Mareesa"\n', rows=["Devraj Nair 09:10 hi"])
    assert "how it is spelled" in told


async def test_it_is_told_once():
    _c, told, *_ = await run(ASK, 'type @1 "Mareesa"\n', 'type @1 "Mareesa"\n', 'type @1 "Mareesa"\n')
    assert [t.count("near it: ") for t in told.split("=====")] == [0, 1, 1, 1]  # what was said so far stays listed


async def test_somebody_by_that_name_is_found_as_before():
    clicks, told, host, _r = await run("Send a message to Marisa saying hi", 'type @1 "Marisa"\n', 'click @2\n')
    assert clicks == [2] and "NOBODY" not in told and host.asked == []


@pytest.mark.parametrize("role", ["listitem", "button"])
async def test_a_name_that_only_sounds_like_it_is_not_opened(role):
    clicks, told, host, _r = await run(ASK, 'click @2\n', 'click @2\n', role=role)
    assert clicks == [] and "WAS NOT CLICKED" in told and host.cards == []


async def test_nor_by_its_point_in_the_picture():
    """The row isn't in the list of controls: the planner's own word for the point is its name."""
    _c, told, *_ = await run(ASK, 'click_at 200,300 "Marisa Kohn"\n')
    assert "WAS NOT CLICKED" in told


@pytest.mark.parametrize("question, answer, opened", [
    ('ask "Did you mean Marisa Kohn?" ["Yes", "No"]\n', "Yes", [2]), ('ask "Did you mean Marisa Kohn?"\n', "yes", [2]),
    ('ask "Who do you mean?" ["Marisa Kohn", "Devraj Nair"]\n', "Marisa Kohn", [2]),
    ('ask "Did you mean Marisa Kohn?" ["Yes", "No"]\n', "No", []), ('ask "Shall I go on?" ["Yes", "No"]\n', "Yes", [])])
async def test_only_the_users_answer_opens_it(question, answer, opened):
    clicks, _t, host, _r = await run(ASK, question, 'click @2\n', answer=answer)
    assert clicks == opened and len(host.asked) == 1 and host.cards == []


@pytest.mark.parametrize("goal, row", [
    ("Send a message to Mareesa saying hi", 3),  # another name altogether: the Send card names the chat
    ("open the chat with Marisa", 2), ("play Mareesa on spotify", 2)])
async def test_nothing_else_is_held(goal, row):
    clicks, *_ = await run(goal, f'click @{row}\n')
    assert clicks == [row]


@pytest.mark.parametrize("said, near, far", [
    ("Mareesa", "Marisa", "Devraj"), ("Zubinder", "Jubinder", "Rubina"), ("Leela", "Lila", "Ali"),
    ("Vikram", "Bikram", "Vivek"), ("Shereen", "Shirin", "Sherlyn"), ("मरीसा", "Marisa", "Devraj"),
    ("Marisa", "मरीसा", "देवराज"), ("Мариса", "Marisa", "Devraj"), ("ماريسا", "Marisa", "Devraj")])
def test_which_names_are_alike(said, near, far):
    assert alike.like(said, [far, near]) == [near]


def test_the_same_name_is_not_alike_and_short_ones_are_left_alone():
    assert alike.like("Marisa", ["marisa Kohn"]) == [] and alike.like("Al", ["Ali", "El"]) == []


def test_a_question_that_names_two_isnt_answered_by_yes():
    two = ["Marisa Kohn", "Marissa Vale"]
    assert alike.meant(two, "Marisa Kohn or Marissa Vale?", "yes") == []
    assert alike.meant(two, "Marisa Kohn or Marissa Vale?", "Marissa Vale") == ["Marissa Vale"]
    assert alike.meant(two, "Marisa Kohn?", "no, not Marisa") == []
