"""Bug 76: a long answer reaches the user whole. It was cut at 2,000 characters, mid-word, and nothing said so."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import loop as agent_loop
from backend.companion.engine import entry, live, loop, modes
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver

LONG = "\n".join(f"{i}. Point number {i} about the history of the town, with a little more to say." for i in range(1, 46))


def engine(goal, script, mode=Mode.DRY_RUN):
    d = mail_driver()
    return Engine(goal=goal, driver=d, host=RecHost(), planner=ScriptedPlanner([script]), actor=DirectActor(d), mode=mode)


def line(verb, text):
    return f'{verb} "' + text.replace("\n", "\\n") + '"\n'


async def test_a_long_answer_comes_whole():
    assert 3000 < len(LONG) < 4000
    res = await engine("tell me the history of this town in 45 points", line("done", LONG)).run()
    assert res.outcome == DONE and res.line == LONG


async def test_a_long_line_on_the_way_comes_whole():
    modes.set_consent(Mode.DRIVE, True)
    try:
        e = engine("tell me the history of this town in 45 points", line("say", LONG) + 'done "That is all."\n', Mode.DRIVE)
        await e.run()
    finally:
        modes.set_consent(Mode.DRIVE, False)
    assert LONG in e.host.said


async def test_what_a_search_found_comes_whole(monkeypatch):
    found = LONG + "\n" + LONG

    async def search(q):
        return found
    monkeypatch.setattr(loop, "WEB_SEARCH", search)
    res = await engine("cheapest flights from Delhi to Mumbai tomorrow?", 'done "x"\n').run()
    assert res.outcome == DONE and res.line == found


@pytest.mark.parametrize("talking", [False, True], ids=["the card and the voice", "live talk's caption"])
async def test_the_card_and_the_voice_get_every_word(monkeypatch, talking):
    spoken, events = [], []

    async def say(turn, host, text, wait_s=30):
        spoken.append(text)
    monkeypatch.setattr(agent_loop, "_say", say)
    monkeypatch.setattr(live, "active", lambda: talking)
    h = entry.EngineHost(SimpleNamespace(emit=events.append, turn_id="t"), SimpleNamespace())
    await h.say(LONG + "\n\n" + LONG)
    whole = LONG + "\n" + LONG  # an empty line is left out, as before
    assert (events[0]["text"] if talking else spoken[0]) == whole and h.said == [whole]
