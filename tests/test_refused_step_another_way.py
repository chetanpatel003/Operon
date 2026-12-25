"""Bug 149 (live, 25 Dec, eng-80224fd72b): a refused step was written again, look after look, by a planner that had no
picture and the wrong reason; then "I couldn't find a way to do that, so I stopped." Offline, made-up names."""

from __future__ import annotations

import base64
import dataclasses
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from backend.companion.autopilot import errors
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Lane, Screenshot
from backend.companion.engine import modes, refused
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost


def picture(shade=200):
    buf = io.BytesIO()
    Image.new("RGB", (320, 200), (shade, shade, shade)).save(buf, "JPEG")
    return Screenshot(b64=base64.b64encode(buf.getvalue()).decode(), px=(320, 200), origin=(0.0, 0.0), scale=1.0)


class Refuses(FakeDriver):
    """Every step on `ref` is refused for `reason`; typing at the cursor works."""

    def __init__(self, reason, focused=True, rect=(300, 200, 200, 30), changes=False):
        box = FakeControl("textbox", "Name or number", state=frozenset({"focused"} if focused else ()))
        super().__init__([Screen("chat", [box, FakeControl("button", "Attach")], title="Chats", where="Chatter",
                                 image=picture())], lane=Lane.DESKTOP)
        self.reason, self.changes, self.runs = reason, changes, 0
        self.scope = SimpleNamespace(app="Chatter", window={"hwnd": 1, "pid": 7, "rect": [100, 100, 800, 600]})
        self._raw = {1: {"rect": list(rect)}, 2: {"rect": list(rect)}}

    def _app_in_front(self, pid):
        return True

    async def observe(self, patient=False):
        obs = await super().observe()
        return dataclasses.replace(obs, image=picture(40 * self.runs)) if self.changes else obs

    async def act(self, command: Command):
        if command.kind == CommandKind.TYPE and command.ref is None:
            return ActResult(ok=True, changed=True)
        self.runs += 1
        return ActResult(ok=False, reason=self.reason)


async def run(driver, *replies, goal='find Farida and write "hi"'):
    modes.set_consent(Mode.DRIVE, True)
    try:
        plan = ScriptedPlanner(list(replies))
        res = await Engine(goal=goal, driver=driver, planner=plan, host=RecHost(), actor=DirectActor(driver),
                           mode=Mode.DRIVE).run()
        return res, plan
    finally:
        modes.set_consent(Mode.DRIVE, False)


SAME = 'type @1 "Farida"\n'


async def test_the_run_that_went_on_for_five_looks():
    d = Refuses(errors.OFF_WINDOW)
    res, plan = await run(d, *[SAME] * 6)
    assert d.runs == 1 and len(plan.requests) == 3 and res.outcome == FAILED
    assert res.line == ('I couldn\'t type into "Name or number": something is over it in Chatter. Move or close it, '
                        'then say "continue".')


async def test_the_planner_gets_the_picture_the_reason_and_the_way_that_is_open():
    d = Refuses(errors.OFF_WINDOW)
    res, plan = await run(d, SAME, SAME, 'type "Farida"\n', 'done "Found them."\n')
    second, third = plan.requests[1:3]
    assert second.image is not None and third.image is not None and not second.screen_unchanged
    assert "something the list doesn't name is over it" in second.history
    assert "outside the window" not in second.history and "with no @ number" in second.history
    assert res.outcome == DONE and d.runs == 1


async def test_a_control_outside_the_window_is_told_so():
    _r, plan = await run(Refuses(errors.OFF_WINDOW, rect=(2000, 200, 50, 20)), SAME, 'done "ok"\n')
    assert "outside the window" in plan.requests[1].history


async def test_a_box_without_the_keyboard_isnt_said_to_have_it():
    _r, plan = await run(Refuses(errors.OFF_WINDOW, focused=False), SAME, 'done "ok"\n')
    assert "keyboard already" not in plan.requests[1].history


@pytest.mark.parametrize("reason, changes", [(errors.OFF_WINDOW, True), (errors.STEP_TIMEOUT, False),
                                             (errors.NOTHING_CHANGED, False)])
async def test_once_more_when_it_may_go_differently(reason, changes):
    d = Refuses(reason, changes=changes)
    await run(d, SAME, SAME, 'done "ok"\n')
    assert d.runs == 2


async def test_the_same_note_isnt_told_twice():
    _r, plan = await run(Refuses(errors.STEP_TIMEOUT), SAME, SAME, 'done "ok"\n')
    assert plan.requests[2].history.count("DIDN'T WORK") == 1


@pytest.mark.parametrize("reason, there, over, words", [
    (errors.OFF_WINDOW, "Reply to Omar", False, '"Reply to Omar" is over it'),
    (errors.OFF_WINDOW, "", False, "I can't reach that place"), (errors.CONTROL_DISABLED, "", False, "greyed out"),
    (errors.NOTHING_CHANGED, "", False, "nothing happened"), (errors.NOT_SUPPORTED, "", False, "Chatter doesn't let me"),
    (errors.STEP_TIMEOUT, "", False, "that step took too long. So I've stopped there."),
    ("some_new_code", "", False, "didn't work"), ("", "", False, "didn't work"),
    (errors.NO_SUCH_CONTROL, "", False, "isn't on the screen any more")])
def test_the_line_says_what_was_in_the_way(reason, there, over, words):
    line = refused.for_user('Click "Send"', reason, there, over, "Chatter")
    assert line.startswith('I couldn\'t click "Send": ') and words in line and "_" not in line
