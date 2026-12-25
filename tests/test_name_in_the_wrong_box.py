"""Bug 152 (live, 25 Dec, eng-8330501326): asked to message someone, the planner searched for the name, found nobody,
and typed it into the open chat's message box, another person's, twice. And a line that ended in "no, ..." ran before
the rest of it was read. Made-up names and fakes only: nothing is typed or sent anywhere."""

from __future__ import annotations

import dataclasses

import pytest

from backend.companion import commits
from backend.companion.autopilot import translator
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, CommandKind, Lane, Screenshot
from backend.companion.engine import modes, right_box
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost

ASK = "Send a message to Zubinder on WhatsApp saying this is working. Great."
BOX = "\u200eCompose message"


@pytest.fixture(params=[True, False], ids=["real_app", "every_card_on"])
def only(request, monkeypatch) -> bool:
    monkeypatch.setattr(commits, "ONLY", request.param)
    return request.param


async def run(goal, *replies, box=BOX, open_chat="Leela Sharma", picture=False, keyboard=""):
    """(what was typed and where, the clicks, the cards, what the planner was told, the result) in a made-up app."""
    modes.set_consent(Mode.DRIVE, True)
    try:
        controls = [FakeControl("textbox", "Search", box=(180, 30, 300, 30)),
                    FakeControl("textbox", box, box=(500, 700, 600, 40)),
                    FakeControl("button", "Send", box=(1120, 700, 40, 40)),
                    FakeControl("listitem", "Leela Sharma 10:02 ok", box=(180, 80, 300, 50))]
        if open_chat:
            controls.append(FakeControl("heading", open_chat, box=(520, 10, 200, 30)))
        d = FakeDriver([Screen("s", controls, where="WhatsApp", title="WhatsApp")], lane=Lane.DESKTOP)
        look = d.observe

        async def observe():
            obs = await look()
            if picture:
                obs = dataclasses.replace(obs, image=Screenshot("", (1280, 800), (0.0, 0.0), 1.0))
            if keyboard is None:
                obs = dataclasses.replace(obs, controls=[dataclasses.replace(c, state=("focused",)) if c.ref == 2 else c
                                                         for c in obs.controls])
            return obs

        async def typing_in():
            return {"name": keyboard, "box": True, "secure": False, "page": ""} if keyboard else None

        act = d.act

        async def points_too(cmd):  # the fake refuses a click on a point, and typing with no box named
            if cmd.kind != CommandKind.CLICK_AT and cmd.ref is not None:
                return await act(cmd)
            d.calls.append(("act", cmd))
            return ActResult(ok=True, changed=True)

        d.observe, d.typing_in, d.act = observe, typing_in, points_too
        host, actor, plan = RecHost(confirm=False), DirectActor(d), ScriptedPlanner([*replies, 'done "Stopped here"\n'])
        res = await Engine(goal=goal, driver=d, host=host, actor=actor, mode=Mode.DRIVE, planner=plan).run()
        acts = [x[1] for x in d.calls if x[0] == "act"]
        typed = [(c.text, c.ref) for c in acts if c.kind == CommandKind.TYPE]
        told = "\n".join(str(getattr(r, "history", "") or "") for r in plan.requests)
        return typed, [c.ref for c in acts if c.kind == CommandKind.CLICK], host.cards, told, res
    finally:
        modes.set_consent(Mode.DRIVE, False)


# -- the name typed where the message goes ------------------------------------------------------------------------
@pytest.mark.parametrize("reply", ['type @2 "Zubinder"\n', 'click @2\ntype "Zubinder"\n', 'type @2 "zubinder "\n'])
@pytest.mark.parametrize("open_chat", ["Leela Sharma", ""])
async def test_the_person_looked_for_is_not_typed_into_the_open_chat(only, reply, open_chat):
    typed, _clicks, cards, told, _res = await run(ASK, reply, open_chat=open_chat)
    assert typed == [] and cards == [] and "WAS NOT TYPED" in told and "search" in told


async def test_nor_twice_in_one_task(only):
    typed, _c, cards, _t, _r = await run(ASK, 'type @2 "Zubinder"\n', 'click @2\ntype "Zubinder"\n')
    assert typed == [] and cards == []


@pytest.mark.parametrize("goal", ["Zubinder ko message karo", "ज़ुबिन को मैसेज करो", "write to Zubinder"])
async def test_what_was_searched_for_is_not_typed_into_a_chat_either(only, goal):
    """The request's words aren't read for these: what went into the search box says it."""
    name = "ज़ुबिन" if "ज़ु" in goal else "Zubinder"
    typed, _c, cards, _t, _r = await run(goal, f'type @1 "{name}"\n', f'type @2 "{name}"\n')
    assert typed == [(name, 1)] and cards == []


@pytest.mark.parametrize("box, person", [("Type a message to Leela Sharma", ""), ("Message Leela Sharma", ""),
                                         ("Type a message", "Leela Sharma")])
async def test_however_the_app_names_its_box(only, box, person):
    typed, *_ = await run(ASK, 'type @2 "Zubinder"\n', box=box, open_chat=person)
    assert typed == []


# -- everything else is typed as before ---------------------------------------------------------------------------
@pytest.mark.parametrize("goal, reply, open_chat, want", [
    (ASK, 'type @1 "Zubinder"\n', "Leela Sharma", [("Zubinder", 1)]),  # the search
    (ASK, 'type @2 "this is working. Great."\n', "Zubinder", [("this is working. Great.", 2)]),  # the message
    ("send a hi to Leela on WhatsApp", 'type @2 "hi"\n', "Leela Sharma", [("hi", 2)]),
    ("send Zubinder to Leela on WhatsApp", 'type @1 "Leela"\ntype @2 "Zubinder"\n', "Leela Sharma",
     [("Leela", 1), ("Zubinder", 2)]),  # a name that is the message
    ("send a message to Leela saying Leela", 'type @1 "Leela"\ntype @2 "Leela"\n', "Leela Sharma",
     [("Leela", 1), ("Leela", 2)]),  # their own chat: it may be the message
    ("tell the team Zubinder is late", 'type @2 "Zubinder is late"\n', "Team", [("Zubinder is late", 2)])])
async def test_searches_and_messages_go_in(only, goal, reply, open_chat, want):
    typed, *_ = await run(goal, reply, open_chat=open_chat)
    assert typed == want


@pytest.mark.parametrize("box", ["City", "To", "Name", "Search or start a new chat", "Address and search bar"])
async def test_a_box_that_is_no_chat_takes_the_name(only, box):
    typed, *_ = await run(ASK, 'type @2 "Zubinder"\n', box=box)
    assert typed == [("Zubinder", 2)]


async def test_after_a_click_on_a_point_the_box_is_not_guessed(only):
    """As live: the search box isn't in the list, so it is clicked by its point."""
    typed, *_ = await run(ASK, 'click_at 330,45 "Search"\ntype "Zubinder"\n', picture=True)
    assert typed == [("Zubinder", None)]


async def test_a_chat_box_clicked_by_its_point_is_still_a_chat_box(only):
    typed, *_ = await run(ASK, 'click_at 800,720 "Type a message"\ntype "Zubinder"\n', picture=True)
    assert typed == []


async def test_a_name_searched_for_by_a_point_is_remembered(only):
    typed, *_ = await run("Zubinder ko message karo", 'click_at 330,45 "Search"\ntype "Zubinder"\n',
                          'type @2 "Zubinder"\n', picture=True)
    assert typed == [("Zubinder", None)]


@pytest.mark.parametrize("held, want", [("Compose message", []), ("Search", [("Zubinder", None)]), (None, [])])
async def test_with_no_click_it_is_the_box_the_keyboard_is_in(only, held, want):
    """None: the app doesn't tell, and the look marks the chat's box as the one with the cursor."""
    typed, *_ = await run(ASK, 'type "Zubinder"\n', keyboard=held)
    assert typed == want


# -- a command the planner objects to on its own line -----------------------------------------------------------------
OBJECTS = 'click @2 "Compose message" — no, the search box is not in controls. Use the one in the picture.'


async def test_a_command_with_words_after_it_waits_for_a_second_word(only):
    typed, clicks, cards, told, _r = await run(ASK, f'{OBJECTS}\n\ntype "this is working"\n', 'click @4\n')
    assert clicks == [4] and typed == [] and cards == [] and "NOT RUN" in told


@pytest.mark.parametrize("again", ['click @3 "Send"\n', 'click @3 "Send" — it is on the right\n'])
async def test_written_again_it_runs(again):
    _t, clicks, cards, _told, _r = await run("send a hi to Leela", 'click @3 "Send" — it is on the right\n', again)
    assert len(cards) + len(clicks) == 1  # it reached its own check: Send asks


@pytest.mark.parametrize("line, held", [
    (OBJECTS.replace(' "Compose message"', ""), "click @2"), ('type @1 "a — b; c"', ""), ('click @2 "Send"', ""),
    ('key "ctrl+a"', ""),
    ('type @1 "Leela" — but no controls readable', 'type @1 "Leela"'), ('done "All set" — finally', ""),
    ('say "On it" - now', ""), ("the box — no, the other one", "")])
def test_which_lines_are_held(line, held):
    assert right_box.aside(line) == held


def test_the_reader_itself_is_as_it_was():
    assert translator.translate('click @4 — the panel opens').ok
