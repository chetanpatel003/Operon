"""Bug 13: the check of an early done ("is it finished?", asked when nobody has seen the last action's effect) says "not
yet" for most dones, also right ones. In the logs of 22 to 27 Dec it said so 25 times in 35, and the stronger planner it
brought in each time (first word 3.6 s, against 1.6 s) did nothing in 14 of its 24 rounds. The first one in a task only
sends the everyday planner to look again; a second one is a miss."""

from __future__ import annotations

from backend.companion.engine import modes, quick
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver


class Two(ScriptedPlanner):
    """Notes which rounds the stronger model planned."""
    strong = False

    def escalate(self) -> bool:
        self.strong = True
        return True

    def calm(self) -> None:
        self.strong = False

    async def stream(self, request):
        self.by = [*getattr(self, "by", []), "strong" if self.strong else "everyday"]
        async for chunk in super().stream(request):
            yield chunk


async def run(replies, done=False):
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    d, plan = mail_driver(), Two(replies)
    qd = quick.ScriptedQuick({quick.STEP_DONE: done})
    e = Engine(goal="write a", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), quick=qd)
    return e, plan, await e.run(), [q for q, _ in qd.asked].count(quick.STEP_DONE)


async def test_the_first_not_yet_looks_again_with_the_everyday_planner():
    e, plan, res, asked = await run(['key "Tab"\ndone "ok"\n', 'done "really"\n'])
    assert plan.by == ["everyday", "everyday"] and asked == 1 and res.outcome == DONE
    assert "CHECK: the screen does not show the goal done yet." in plan.requests[1].history  # still told, still looks
    assert e._slips == 1  # and the run is still not kept as a way to follow
    assert [r["counted"] for r in e.trace.records if r["event"] == "miss"] == [False]


async def test_a_second_not_yet_in_the_task_brings_in_the_stronger_planner():
    _e, plan, res, asked = await run(['key "Tab"\ndone "ok"\n', 'key "Tab"\ndone "ok"\n', 'done "really"\n'])
    assert plan.by == ["everyday", "everyday", "strong"] and asked == 2 and res.outcome == DONE


async def test_another_miss_still_brings_it_in_at_once():
    _e, plan, _res, _asked = await run(['key "Tab"\ndone "ok"\n', 'click @99 "Nowhere"\n', 'done "really"\n'])
    assert plan.by == ["everyday", "everyday", "strong"]
