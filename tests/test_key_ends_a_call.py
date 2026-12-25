"""Bug 42: keys.check can't see the task's words, so it was left out of bug 10's rule (ending a call asks unless the words
asked for it): a card there would ask twice, or ask when the user said "hang up". It needs none: with commits.ONLY the
engine's safety and the gate judge every key by the task's words. These count the cards of one key press through the
whole way: the engine, act(), the gate, the driver's keys.check and the driver's own gate. Fakes only."""

from __future__ import annotations

import inspect

import pytest

from backend.companion import commits, platform, tasks
from backend.companion.autopilot import keys
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.engine import modes
from backend.companion.engine.actor import GateActor
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform.base import Windows
from tests.engine_fakes import RecHost
from tests.test_browser_enter_send import KIND, Page, _driver
from tests.test_key_speed import WIN
from tests.test_single_keys import Turn

HANG_UP, LEAVE, OTHER = "hang up the call", "leave the meeting", "press the key they told me"
BOTH = pytest.mark.parametrize("cls", [BrowserDriver, DesktopDriver])


class Meeting(Page):
    """A meeting's window, with the keyboard on one thing. `seen`: the look marks what has the focus."""

    def __init__(self, name, role, title="Zoom Meeting", seen=False):
        super().__init__(name, role)
        self.title = title
        if seen:
            self.controls = [*self.controls, {"kind": KIND.get(role, "control"), "name": name,
                                              "rect": [300, 600, 100, 40], "state": ["focused"]}]

    def windows(self, area=None, point=None):
        w = dict(WIN, title=self.title)
        return Windows(front=w, stack=[w], popups=[], displays=self.displays())


async def press(p, cls, key, goal, answer="confirm"):
    """(the engine's cards, the cards below it, the keys sent) for one key the planner presses."""
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    prev = platform.install(p)
    try:
        turn, host = Turn(answer=answer), RecHost(confirm=answer == "confirm")
        turn.user_text = turn.heard = goal
        turn.task = tasks.TaskRecord(goal, "autopilot")
        d = _driver(cls, turn)
        await Engine(goal=goal, driver=d, planner=ScriptedPlanner([f'key "{key}"\n', 'done "Done."\n', 'done "Done."\n']),
                     host=host, actor=GateActor(turn, None, d)).run()
        return host.cards, [e["summary"] for e in turn.of("confirm")], p.inputs
    finally:
        platform.install(prev)


ENDS = pytest.mark.parametrize("key,name,role", [
    ("cmd+w", "Mute", "AXButton"), ("cmd+q", "Mute", "AXButton"), ("cmd+w", "Type a message", "AXTextArea"),
    ("Enter", "Leave call", "AXButton"), ("Space", "Leave call", "AXButton"), ("Enter", "Leave", "AXButton")])
SEEN = pytest.mark.parametrize("seen", [True, False], ids=["focus on the look", "focus read at the press"])


@BOTH
@ENDS
@SEEN
@pytest.mark.parametrize("goal", [HANG_UP, LEAVE])
async def test_a_key_the_words_asked_for_shows_no_card(cls, key, name, role, seen, goal):
    above, below, sent = await press(Meeting(name, role, seen=seen), cls, key, goal)
    assert above == [] and below == [] and len(sent) == 1


@BOTH
@ENDS
@SEEN
@pytest.mark.parametrize("answer", ["confirm", "cancel"])
async def test_a_key_they_did_not_ask_for_shows_one_card(cls, key, name, role, seen, answer):
    above, below, sent = await press(Meeting(name, role, seen=seen), cls, key, OTHER, answer)
    assert len(above) + len(below) == 1 and len(sent) == (1 if answer == "confirm" else 0)


@BOTH
@pytest.mark.parametrize("key", ["cmd+w", "cmd+q", "Space"])
async def test_the_same_keys_off_a_meeting_show_none(cls, key):
    above, below, sent = await press(Meeting("Leave", "AXButton", title="Notes"), cls, key, OTHER)
    assert above == [] and below == [] and len(sent) == 1


@BOTH
@SEEN
@pytest.mark.parametrize("goal", [HANG_UP, OTHER, "send hi to tarun"])
async def test_enter_in_the_meetings_chat_shows_one_send_card(cls, seen, goal):
    above, below, sent = await press(Meeting("Type a message to Tarun", "AXTextArea", seen=seen), cls, "Enter", goal)
    assert len(above) + len(below) == 1 and len(sent) == 1  # a send always asks, and only once


def test_the_key_check_leaves_ending_a_call_to_the_checks_that_know_the_words():
    assert commits.ONLY and "scope" not in inspect.signature(keys.check).parameters
