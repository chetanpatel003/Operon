"""Bugs 161 and 162 (live, 25 Dec): "start screen sharing" in a call opened the Mac's Screen Sharing app with a "Start
screen sharing" button in front (eng-18d76db223), and "open WhatsApp" opened its website with the app installed
(eng-9c34a66d68). Chetan, 25 Dec 2026: the planner weighs what "open X" means; the word rule is only its backup."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind, Lane
from backend.companion.engine import entry, instant as I, modes
from backend.companion.engine.direct import Call, Outcome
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


# -- settings pages and folders: the same rule ----------------------------------------------------------------------------------
PLACES = {"open display settings": Call("page", "display"), "wifi settings kholo": Call("page", "Wi-Fi"),
          "open settings": Call("page", "Settings"), "open my downloads": Call("folder", "Downloads"),
          "show the pictures folder": Call("folder", "Pictures")}


async def place(goal, planner, mode=Mode.DRIVE, controls=("Downloads", "Display settings")):
    modes.set_consent(Mode.DRIVE, True)
    did = []

    async def direct(call, named):
        did.append(call)
        return Outcome(True, f"Opened {call.what}.")
    try:
        d = FakeDriver([Screen("s", [FakeControl("button", n) for n in controls], title="Player", where="Chatter")],
                       lane=Lane.DESKTOP)
        actor = DirectActor(d)
        res = await Engine(goal=goal, driver=d, planner=planner, host=RecHost(), actor=actor, opener=Opener(), mode=mode,
                           instant=I.match(goal, now=0, memory=I.Memory()), direct=direct).run()
        return res, actor, did
    finally:
        modes.set_consent(Mode.DRIVE, False)


@pytest.mark.parametrize("goal, ref, name", [("open my downloads", 1, "Downloads"),
                                             ("open display settings", 2, "Display settings")])
async def test_a_button_of_that_name_is_pressed_and_no_folder_or_page_opens(goal, ref, name):
    plan = ScriptedPlanner([f'click @{ref} "{name}"\n', 'done "Here it is."\n'])
    res, actor, did = await place(goal, plan)
    assert did == [] and [c[0].kind for c in actor.calls] == [CommandKind.CLICK] and res.outcome == DONE


@pytest.mark.parametrize("goal", [*PLACES, "open my downloads and set the volume to 40"])
async def test_no_page_or_folder_opens_before_the_planner(goal):
    plan = ScriptedPlanner(['done "Nothing to open."\n'])
    _res, _a, did = await place(goal, plan, mode=Mode.DRY_RUN)
    assert did == [] and plan.requests


@pytest.mark.parametrize("mode", [Mode.DRY_RUN, Mode.DRIVE])
@pytest.mark.parametrize("goal, call_", PLACES.items())
async def test_the_page_or_folder_opens_when_the_planner_cant_be_reached(goal, call_, mode):
    res, _a, did = await place(goal, down(), mode)
    assert did == [call_] and res.outcome == DONE


async def test_everything_asked_with_a_folder_is_done_by_the_backup():
    res, _a, did = await place("open my downloads and set the volume to 40", down())
    assert [c.kind for c in did] == ["folder", "set"] and res.outcome == DONE


@pytest.mark.parametrize("goal", ["open display settings", "open my downloads"])
async def test_what_the_planner_opens_here_ends_a_request_that_was_only_that(goal):
    plan = ScriptedPlanner([f'pc "{goal}"\n'])
    res, _a, did = await place(goal, plan)
    assert did == [PLACES[goal]] and res.outcome == DONE and len(plan.requests) == 1


async def test_a_plain_setting_still_needs_no_planner():
    plan = ScriptedPlanner([])
    res, _a, did = await place("volume 40", plan)
    assert [c.kind for c in did] == ["set"] and plan.requests == [] and res.outcome == DONE


@pytest.mark.engine_routing
@pytest.mark.parametrize("mode", [Mode.DRY_RUN, Mode.DRIVE])
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("up", [True, False])
@pytest.mark.parametrize("words", ["open my downloads", "open display settings"])
async def test_a_folder_and_a_page_open_in_every_state(world, monkeypatch, words, up, state, mode):  # noqa: F811
    install, said, _launched, _handed = world
    install(state)
    if mode == Mode.DRIVE:
        modes.set_consent(Mode.DRIVE, True)
        modes.set_mode(Mode.DRIVE)
    did = []

    async def ran(call, turn, host, named=False):
        did.append(call)
        return Outcome(True, "Opened it.")
    monkeypatch.setattr(entry.direct_mod, "run", ran)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", (lambda: ScriptedPlanner([f'pc "{words}"\n'])) if up else down)
    res = await asyncio.wait_for(entry.run(Turn(words), Host(), words), 10)
    assert res.outcome == DONE and did == [PLACES[words]], (res.outcome, res.line, said)
