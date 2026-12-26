"""Bugs 161 and 162 (live, 25 Dec): "start screen sharing" in a call opened the Mac's Screen Sharing app with a "Start
screen sharing" button in front (eng-18d76db223), and "open WhatsApp" opened its website with the app installed
(eng-9c34a66d68). Chetan, 25 Dec 2026: the planner weighs what "open X" means; the word rule is only its backup."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind, Lane
from backend.companion.engine import entry, instant as I, modes
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import PlannerError, ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost
from tests.test_engine_everyday import SITE_OPEN, STATES, Host, Turn, world  # noqa: F401 - the fixture


def call():
    return FakeDriver([Screen("call", [FakeControl("button", "Start screen sharing"), FakeControl("button", "Mute")],
                              title="Video call", where="Chatter")], lane=Lane.DESKTOP)


class Opener:
    def __init__(self, installed=()):
        self.here, self.did = {x.lower() for x in installed}, []

    def installed(self, name):
        return name.lower() in self.here

    def can_open(self, name):
        return self.installed(name)

    async def open_app(self, name, named=False):
        self.did.append(("app", name))
        return "ok" if self.installed(name) else "not_supported"

    async def open_url(self, url, named=False):
        self.did.append(("url", url))
        return "ok"


async def run(goal, planner, opener, mode=Mode.DRIVE):
    modes.set_consent(Mode.DRIVE, True)
    try:
        d, forward = call(), []

        async def brought():
            forward.append(1)
        actor = DirectActor(d)
        res = await Engine(goal=goal, driver=d, planner=planner, host=RecHost(), actor=actor, opener=opener, mode=mode,
                           instant=I.match(goal, now=0, memory=I.Memory()), forward=brought).run()
        return res, actor
    finally:
        modes.set_consent(Mode.DRIVE, False)


def down():
    return ScriptedPlanner([], fail=PlannerError("busy"))


# -- the planner decides -----------------------------------------------------------------------------------------------------
async def test_a_button_on_the_screen_is_pressed_not_an_app_of_that_name():
    o = Opener(["Screen Sharing", "screen sharing"])
    plan = ScriptedPlanner(['click @1 "Start screen sharing"\n', 'done "Sharing."\n'])
    res, actor = await run("start screen sharing", plan, o)
    assert o.did == [] and [c[0].kind for c in actor.calls] == [CommandKind.CLICK] and res.outcome == DONE


@pytest.mark.parametrize("goal", ["open whatsapp", "whatsapp kholo", "open youtube", "open notes", "launch it",
                                  "start screen sharing", "go to example.com"])
async def test_nothing_opens_before_the_planner_has_seen_the_request(goal):
    o = Opener(["whatsapp", "notes", "screen sharing", "it"])
    plan = ScriptedPlanner(['done "Nothing to open."\n'])
    await run(goal, plan, o)
    assert o.did == [] and plan.requests


async def test_what_the_planner_opens_ends_a_request_that_was_only_that():
    o = Opener(["WhatsApp"])
    plan = ScriptedPlanner(['open app "WhatsApp"\n'])
    res, _ = await run("open whatsapp", plan, o)
    assert o.did == [("app", "WhatsApp")] and res.outcome == DONE and len(plan.requests) == 1


async def test_something_else_opened_on_the_way_doesnt_end_it():
    o = Opener(["Chatter"])
    plan = ScriptedPlanner(['open app "Chatter"\n', 'click @1 "Start screen sharing"\n', 'done "Sharing."\n'])
    _res, actor = await run("start screen sharing", plan, o)
    assert [c[0].kind for c in actor.calls] == [CommandKind.CLICK]


# -- the backup ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("goal", ["open whatsapp", "whatsapp kholo", "open the whatsapp app"])
async def test_an_app_here_comes_before_the_website_of_its_name(goal):
    o = Opener(["whatsapp"])
    res, _ = await run(goal, down(), o)
    assert o.did == [("app", "whatsapp")] and res.outcome == DONE


@pytest.mark.parametrize("goal, installed, url", [
    ("open whatsapp", [], "https://web.whatsapp.com"), ("open whatsapp in my browser", ["whatsapp"], "https://web.whatsapp.com"),
    ("open whatsapp website", ["whatsapp"], "https://web.whatsapp.com"), ("go to example.com", ["example.com"], "https://example.com")])
async def test_else_the_site(goal, installed, url):
    o = Opener(installed)
    res, _ = await run(goal, down(), o)
    assert [(k, u.rstrip("/")) for k, u in o.did] == [("url", url)] and res.outcome == DONE


async def test_a_planner_that_never_gets_a_word_out_counts_as_unreachable():
    o = Opener(["Notes"])
    res, _ = await run("open Notes", ScriptedPlanner([""] * 5, ends=["timeout"] * 5), o)
    assert o.did == [("app", "Notes")] and res.outcome == DONE


async def test_no_backup_for_what_isnt_here_or_isnt_only_an_open():
    for goal in ("open quarkle", "open it", "start the video and mute it"):
        o = Opener()
        res, _ = await run(goal, down(), o)
        assert o.did == [] and res.outcome == FAILED and res.line


async def test_nothing_is_opened_once_the_planner_has_done_something():
    class Dies(ScriptedPlanner):
        async def stream(self, request):
            if self.requests:
                raise PlannerError("busy")
            async for x in super().stream(request):
                yield x
    o = Opener(["screen sharing"])
    res, actor = await run("start screen sharing", Dies(['click @1 "Start screen sharing"\n']), o)
    assert len(actor.calls) == 1 and o.did == [] and res.outcome != DONE


@pytest.mark.engine_routing
@pytest.mark.parametrize("mode", [Mode.DRY_RUN, Mode.BACKGROUND])
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("words", ["open youtube", "youtube kholo", "open spotify"])
async def test_with_the_planner_down_opening_still_works_everywhere(world, monkeypatch, words, state, mode):  # noqa: F811
    install, said, launched, _handed = world
    install(state)
    if mode == Mode.BACKGROUND:
        modes.set_consent(Mode.BACKGROUND, True)
        modes.set_mode(Mode.BACKGROUND)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", down)
    monkeypatch.setattr(entry.OpenHost, "installed", lambda self, name: name == "spotify")
    monkeypatch.setattr(entry.OpenHost, "can_open", lambda self, name: name == "spotify")
    host = Host()
    res = await asyncio.wait_for(entry.run(Turn(words), host, words), 10)
    assert res.outcome == DONE, (res.outcome, res.line, said)
    if words in SITE_OPEN:
        assert len(host.opened) == 1 and launched == []
    else:
        assert launched == ["spotify"] and host.opened == []
