"""Bug 75: after a command that couldn't be read, the later lines of the same reply still ran: a refused type followed by
key "Enter" pressed Enter without the text (from the logs: a refused key, then the text typed and Enter pressed wherever
the cursor was). Each step is written for the screen the one before it leaves, so nothing after a refused one runs: the
planner is told and plans again. Scripted planner, no model."""

from __future__ import annotations

import pytest

from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_engine_t1 import allow

END = 'done "ok"\n'
REFUSED = ['key "cmd+alt+Escape"', "type @", 'type @1 "' + "a" * 3001 + '"', "type hello there", "click @",
           "scroll sideways", 'open url "nonsense"', "files x", "job", "web", "routine", "play", "yours", "select @1",
           "wait_for", "drag 1,2"]
AFTER = ['key "Enter"', 'click @3 "Send"', 'type @1 "hello"', "scroll down 2", 'open url "https://example.com"',
         'say "All sent."', 'done "I sent it."', 'step "Next"\nkey "Enter"']


async def run(replies, mode=Mode.DRIVE, **kw):
    allow(mode)
    d = mail_driver()
    host = RecHost()
    e = Engine(goal="write a note about lunch", driver=d, planner=ScriptedPlanner(replies, **kw), host=host,
               actor=DirectActor(d), mode=mode)
    res = await e.run()
    e.ran = [c[0].kind.value for c in e.actor.calls]
    e.told = [q.history for q in e.planner.requests[1:]]
    return e, res


@pytest.mark.parametrize("after", AFTER)
@pytest.mark.parametrize("line", REFUSED)
async def test_nothing_after_a_refused_command_runs(line, after):
    e, res = await run([f"{line}\n{after}\n", END])
    assert e.ran == [] and res.outcome == DONE and res.line == "ok" and "All sent." not in e.host.said
    assert e.told[0].count("NOT RUN (") == 1 and "nothing after it in that reply was run" in e.told[0]


async def test_what_ran_before_it_stays_and_is_no_mistake():
    e, res = await run([f'scroll down 2\ntype @\nkey "Enter"\n', END])
    assert e.ran == ["scroll"] and e._bad == 0 and res.outcome == DONE
    assert e.told[0].count("NOT RUN (") == 1


async def test_the_planner_goes_on_from_there():
    e, res = await run(['type @\nkey "Enter"\n', 'type @1 "hello"\nscroll down 2\n', END])
    assert e.ran == ["type", "scroll"] and res.outcome == DONE


async def test_a_say_written_before_the_refused_command_is_still_said():
    e, _ = await run(['say "Looking for it."\ntype @\nsay "Sent."\n', END])
    assert "Looking for it." in e.host.said and "Sent." not in e.host.said


async def test_the_planner_explaining_itself_stops_nothing():
    e, res = await run(["I will scroll to the note first.\nscroll down 2\nThat shows it.\nscroll down 2\n", END])
    assert e.ran == ["scroll", "scroll"] and e._bad == 0 and res.outcome == DONE


async def test_a_reply_cut_off_after_a_refused_command_runs_nothing_either():
    e, res = await run(['type @\nkey "Enter"\nscroll do', END], ends=["length"])
    assert e.ran == [] and res.line == "ok"


async def test_replies_refused_at_the_first_command_still_end_the_task():
    e, res = await run(['type @\nkey "Enter"\n'] * 5)
    assert res.outcome == FAILED and "didn't make sense" in res.line and e.ran == [] and e.looks == 3
