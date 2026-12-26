"""Bug 187. The planner clicked a "Search" button and typed into it in the same reply. The click had turned the button
into a box with the cursor in it, which the list of controls never showed; the typing was judged on the old list,
refused, and counted as the planner's mistake. Made-up names throughout."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, Screen
from backend.companion.autopilot.types import CommandKind, Lane
from backend.companion.engine import loop as loop_mod
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost
from tests.test_send_card_is_the_message import Typing, drive  # noqa: F401  (drive: consent to act)

ASK = 'click @1\ntype @1 "Quarkle Club"\n'
COMPOSER = {"name": "Compose message", "box": True, "secure": False, "page": "", "rect": (300, 700, 400, 30)}
SEARCH = {**COMPOSER, "name": "Search or start a new chat", "rect": (20, 20, 260, 30)}


async def run(monkeypatch, *holds, script=(ASK,), label="Search", goal="find the Quarkle Club chat"):
    """`holds`: what has the keyboard at each read after the click, the last one from then on."""
    monkeypatch.setattr(loop_mod, "FIND_S", 0.05)
    monkeypatch.setattr(loop_mod, "FIND_POLL_S", 0.005)
    page = Screen("a", [FakeControl("button", label, box=(30, 25, 40, 20)),
                        FakeControl("textbox", "Compose message", box=(300, 700, 400, 30))], where="Chats", title="Chats")
    d, reads = Typing([page], lane=Lane.DESKTOP), list(holds)

    async def typing_in():
        return reads.pop(0) if len(reads) > 1 else reads[0]

    d.typing_in = typing_in
    planner, host = ScriptedPlanner([*script, 'done "x"\n']), RecHost(confirm=False)
    planner.escalated = 0

    def escalate():
        planner.escalated += 1
        return True

    planner.escalate = escalate
    eng = Engine(goal=goal, driver=d, planner=planner, host=host, actor=DirectActor(d), mode=Mode.DRIVE)
    await eng.run()
    return [c[1] for c in d.calls if c[0] == "act" and c[1].kind == CommandKind.TYPE], planner, eng, host


async def test_words_go_into_the_box_the_click_opened(monkeypatch):
    typed, planner, eng, _ = await run(monkeypatch, SEARCH)
    assert [(c.ref, c.text) for c in typed] == [(None, "Quarkle Club")]
    assert planner.escalated == 0 and eng._misses == 0


async def test_a_box_that_takes_a_moment_is_waited_for(monkeypatch):
    typed, *_ = await run(monkeypatch, COMPOSER, None, SEARCH)
    assert len(typed) == 1


async def test_a_box_with_another_name_counts_when_it_stands_where_the_button_stood(monkeypatch):
    typed, *_ = await run(monkeypatch, {**SEARCH, "name": ""})
    assert len(typed) == 1


@pytest.mark.parametrize("held", [COMPOSER, {**SEARCH, "secure": True}, {**SEARCH, "box": False}, None])
async def test_never_into_any_other_box(monkeypatch, held):
    typed, planner, eng, _ = await run(monkeypatch, held)
    assert typed == []
    assert planner.escalated == 0 and eng._misses == 0  # not the planner's mistake
    assert "NOT TYPED" in planner.requests[1].context + planner.requests[1].history


async def test_the_same_again_counts(monkeypatch):
    _, _, eng, _ = await run(monkeypatch, COMPOSER, script=(ASK, ASK))
    assert eng._misses == 1


async def test_a_button_that_was_not_clicked_is_still_no_box(monkeypatch):
    typed, _, eng, _ = await run(monkeypatch, SEARCH, script=('type @1 "Quarkle Club"\n',))
    assert typed == [] and eng._misses == 1


async def test_what_was_searched_there_is_not_taken_for_the_message(monkeypatch):
    _, _, eng, host = await run(monkeypatch, SEARCH, script=(ASK + 'key "Enter"\n',))
    assert not any("Quarkle Club" in str(c) for c in host.cards) and "Quarkle Club" not in eng._said_text
