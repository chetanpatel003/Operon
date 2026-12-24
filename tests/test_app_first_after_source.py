"""Bug 11 (live, 23 Dec): "open the first one and send the link to <name> on whatsapp", a shop's results in the
browser in front. Code opened WhatsApp before any look, and the planner had to find its way back to the browser for
the link. A request that takes something from the screen in front starts on that screen; one that takes nothing
still opens the named app first. Made-up names throughout."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Lane
from backend.companion.engine import loop, modes
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost


@pytest.fixture
def acting():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


class Opener:
    def __init__(self):
        self.did = []

    async def open_app(self, name, named=False):
        self.did.append(("app", name))
        return "ok"

    async def open_url(self, url, named=False):
        self.did.append(("url", url))
        return "ok"


def browser():
    return FakeDriver([Screen("results", [FakeControl("link", "Blue kettle 1.5 L"), FakeControl("link", "Steel kettle")],
                              where="Chrome", title="kettle - Shop results")], lane=Lane.DESKTOP)


async def run(words, driver, monkeypatch):
    monkeypatch.setattr(loop, "APP_HERE", lambda name: True)
    opener, plan = Opener(), ScriptedPlanner(['done "ok"\n'])
    await Engine(goal=words, driver=driver, planner=plan, host=RecHost(), actor=DirectActor(driver),
                 mode=Mode.DRIVE, opener=opener).run()
    return opener.did, plan


@pytest.mark.parametrize("words", [
    "open the first one and send the link to tarun on whatsapp",
    "open the first one and send the link fot tarun on whatsapp",  # the live words, typo and all
    "send this page to tarun on whatsapp",
    "send the link to tarun on whatsapp",
    "share the second one with neha on telegram",
])
async def test_what_the_screen_in_front_holds_is_taken_there_first(acting, monkeypatch, words):
    did, plan = await run(words, browser(), monkeypatch)
    assert did == []  # nothing opened before the planner's first look
    assert plan.requests and plan.requests[0].observation.where == "Chrome"


@pytest.mark.parametrize("words", ["send hi to tarun on whatsapp", "send a hi to tarun on whatsapp",
                                   "message neha on slack saying hello"])
async def test_a_request_that_takes_nothing_from_the_screen_opens_the_app_first(acting, monkeypatch, words):
    did, _ = await run(words, browser(), monkeypatch)
    assert len(did) == 1 and did[0][0] == "app"


@pytest.mark.parametrize("words", ["send hi to tarun on whatsapp", "send this page to tarun on whatsapp"])
async def test_with_no_window_the_app_opens_first_as_before(acting, monkeypatch, words):
    did, _ = await run(words, NoWindow(), monkeypatch)
    assert did == [("app", "WhatsApp")]


@pytest.mark.parametrize("words, takes", [
    ("open the first one and send the link to tarun on whatsapp", True), ("send this page to tarun on whatsapp", True),
    ("forward that link to sam on slack", True), ("send hi to tarun on whatsapp", False),
    ("whatsapp tarun saying I'm late", False), ("open the chat with Tarun in telegram", False)])
def test_what_takes_from_the_screen(words, takes):
    assert loop.takes_from_screen(words) is takes
