"""Bug 154 (live, 25 Dec, eng-d70479cba3 then eng-dc2a93f30c): "Decrease" ended with the volume turned down; "A little
bit more", five seconds later, turned it up to 100%. A short follow-up goes on the way the last change went, whatever it
was and whoever chose it. Offline: nothing on this computer is changed."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine import instant as I
from backend.companion.engine import modes
from backend.companion.engine.direct import Call, Outcome
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver

MORE = ["a little bit more", "A little more.", "a bit more", "thoda aur"]


def after(done, words="", at=100.0):
    m = I.Memory()
    m.did(done, words, at)
    return m


@pytest.mark.parametrize("words", MORE)
@pytest.mark.parametrize("value, more", [("-10", "-10"), ("+30", "+10"), ("-4", "-4"), ("down", "down"), ("up", "up")])
@pytest.mark.parametrize("what", ["volume", "brightness"])
def test_a_little_more_goes_the_way_the_last_change_went(words, value, more, what):
    got = I.match(words, now=108.0, memory=after(Call("set", what, value)))
    assert got.kind == "direct" and got.commands == (Call("set", what, more),)


@pytest.mark.parametrize("words", ["again", "once more", "phir se"])
def test_again_is_the_same_once_more(words):
    call = Call("set", "volume", "-30")
    assert I.match(words, now=108.0, memory=after(call)).commands == (call,)


@pytest.mark.parametrize("key", ["cmd+=", "cmd+-"])
def test_zoom_and_text_size_go_on_too(key):
    cmd = Command(CommandKind.KEY, key=key)
    assert I.match("a little more", now=108.0, memory=after(cmd)).commands == (cmd,)


def test_the_planners_own_scroll_goes_on():
    m = after(Command(CommandKind.SCROLL, direction="up", amount=6))
    got = I.match("a little more", now=108.0, memory=m).commands
    assert [(c.direction, c.amount) for c in got] == [("up", 3)]


@pytest.mark.parametrize("done", [Call("set", "volume", "40"), Call("set", "mute", "on"), Call("media", "next"),
                                  Command(CommandKind.CLICK, ref=3), Command(CommandKind.KEY, key="Enter")])
@pytest.mark.parametrize("words", MORE + ["again"])
def test_what_has_no_way_to_go_on_is_left_to_the_planner(done, words):
    assert I.match(words, now=101.0, memory=after(done)) is None


def test_after_something_else_more_isnt_the_older_scroll():
    m = I.Memory()
    m.note(I.match("scroll down 4", now=100.0, memory=m), now=100.0)
    m.did(Call("set", "volume", "-10"), "", 105.0)
    assert I.match("a little more", now=108.0, memory=m).commands == (Call("set", "volume", "-10"),)
    m.did(Command(CommandKind.CLICK, ref=3), "Click", 109.0)
    for words in ("more", "again", "a little more"):
        assert I.match(words, now=110.0, memory=m) is None


@pytest.mark.parametrize("words", ["a little more salt", "tell me a little more", "turn the volume up", "again open mail",
                                   "too much", "volume 40", "a little more about cats"])
def test_a_request_of_its_own_is_never_taken_for_one(words):
    m = after(Call("set", "volume", "-10"))
    alone = I.match(words, now=101.0, memory=I.Memory())
    assert I.match(words, now=101.0, memory=m) == alone


def test_only_right_after():
    assert I.match("a little more", now=130.0, memory=after(Call("set", "volume", "-10"))) is None


# -- through the engine, and what the planner is told -----------------------------------------------------------------------
@pytest.fixture
def ask(monkeypatch):
    mem = I.Memory()
    monkeypatch.setattr(I, "MEMORY", mem)
    ran = []

    async def direct(call, named):
        ran.append(call)
        return Outcome(True, "Volume is at 30%.")

    async def go(goal, *replies):
        modes.set_consent(Mode.DRIVE, True)
        try:
            d, plan = mail_driver(), ScriptedPlanner(list(replies))
            await Engine(goal=goal, driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), direct=direct,
                         instant=I.match(goal), mode=Mode.DRIVE).run()
            return plan.requests[0].context if plan.requests else None
        finally:
            modes.set_consent(Mode.DRIVE, False)
    go.ran, go.mem = ran, mem
    return go


async def test_the_two_requests_of_that_evening(ask):
    await ask("Decrease", 'pc "volume down 10"\n', 'done "I turned the volume down a little."\n')
    assert await ask("A little bit more.") is None  # no planner needed
    assert await ask("A little bit more.") is None and [c.value for c in ask.ran] == ["-10"] * 3


@pytest.mark.parametrize("goal", ["too much", "aur kam karo", "a tiny bit further"])
async def test_the_planner_is_told_which_way_it_went(ask, goal):
    await ask("Decrease", 'pc "volume down 10"\n', 'done "Done."\n')
    told = await ask(goal, 'done "ok"\n')
    assert "THE LAST THING DONE: volume down" in told and "SAME WAY" in told


async def test_a_click_is_told_by_its_name(ask):
    await ask("fill it in", "click @1\n", 'done "Done."\n')
    assert 'THE LAST THING DONE: Click "To"' in await ask("a bit more", 'done "ok"\n')


async def test_nothing_is_told_after_an_answer_or_for_a_whole_request(ask):
    await ask("Decrease", 'pc "volume down 10"\n', 'done "Done."\n')
    long = "write an email to the shop about the broken lamp from last week"
    assert "THE LAST THING DONE" not in await ask(long, 'done "ok"\n')
    assert "THE LAST THING DONE" not in await ask("a bit more", 'done "ok"\n')  # the task before changed nothing
