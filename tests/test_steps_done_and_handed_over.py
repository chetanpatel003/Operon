"""Bugs 77, 37 and 79 (live, 25 Dec 00:10, eng-f149d03009): "follow the steps in the given screen and help with splitwise
sync" had the steps read out, then stopped because a later step needs a sign-in, with the site never opened.

- a step handed over before anything was done is a guess: the planner is sent to look first;
- a step that is really the user's is handed to them on a card, and the task goes on after it;
- an open that failed is not something done.
Scripted planner, no model: whether the real planner starts by itself is a live check."""

import pytest

from backend.companion.engine import modes, quick
from backend.companion.engine.lines import is_attempt
from backend.companion.engine.loop import DO_IT_PUSH, DONE, MAX_HANDOVERS, PLANNED, REFUSED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import Safety
from tests.engine_fakes import DirectActor, RecHost, mail_driver

GOAL = "follow the steps in the given screen and help with splitwise sync"
OPEN = 'open url "https://secure.splitwise.com/apps"\n'


class Host(RecHost):
    def __init__(self, does=True, **kw):
        super().__init__(**kw)
        self.does, self.handed = does, []

    async def hand_over(self, line):
        self.handed.append(line)
        return self.does


class Opener:
    def __init__(self, status="ok"):
        self.status, self.urls = status, []

    async def open_url(self, url, named=False):
        self.urls.append(url)
        return self.status

    async def open_app(self, name, named=False):
        return self.status


def engine(replies, host=None, status="ok", password=False, mode=Mode.DRIVE, goal=GOAL, do_it=True, **kw):
    if mode != Mode.DRY_RUN:
        modes.set_consent(mode, True)
        modes.set_mode(mode)
    d = mail_driver(password=password)
    return Engine(goal=goal, driver=d, planner=ScriptedPlanner(replies), host=host or Host(), mode=mode,
                  actor=DirectActor(d), opener=Opener(status), quick=quick.ScriptedQuick({quick.DO_IT: do_it}),
                  safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0})), **kw)


async def test_a_step_handed_over_before_anything_was_done_is_looked_at_first():
    host = Host()
    e = engine(['yours "Sign in to Splitwise"\n', OPEN, 'yours "Sign in to Splitwise"\n', 'click @1\ndone "Done"\n'], host)
    res = await e.run()
    assert "NOT HANDED OVER" in e.planner.requests[1].history
    assert e.opener.urls and host.handed == ["Sign in to Splitwise."]
    assert "THE USER SAYS THEY HAVE DONE THEIR STEP" in e.planner.requests[3].history
    assert res.outcome == DONE and e.actor.calls  # it went on after the user's step


async def test_a_step_this_screen_waits_for_is_handed_over_at_once():
    host = Host()
    await engine(['yours "Type your password"\n', 'done "Signed in."\n'], host, password=True).run()
    assert host.handed == ["Type your password."]


async def test_a_planner_that_says_it_twice_is_believed():
    host = Host()
    await engine(['yours "Scan the code"\n', 'yours "Scan the code"\n', 'done "ok"\n'], host).run()
    assert host.handed == ["Scan the code."]


async def test_a_refused_password_goes_to_the_user_and_the_task_goes_on():
    host = Host()
    e = engine(['type @4 "hunter2"\n', 'click @1\ndone "Done"\n'], host, password=True)
    res = await e.run()
    assert len(host.handed) == 1 and "password" in host.handed[0].lower() and "stopped" not in host.handed[0]
    assert res.outcome == DONE
    assert not any(c[0].text == "hunter2" for c in e.actor.calls)  # never typed


async def test_stop_or_no_answer_ends_it_and_says_how_to_go_on():
    host = Host(does=False)
    res = await engine([OPEN, 'yours "Sign in to Splitwise"\n', 'click @1\n'], host).run()
    assert res.outcome == REFUSED and "continue" in res.line
    assert host.handed == ["Sign in to Splitwise."] and "Splitwise" not in res.line  # said once, on the card


async def test_a_host_with_no_card_ends_as_before():
    res = await engine(['type @4 "hunter2"\n'], RecHost(), password=True).run()
    assert res.outcome == REFUSED and "password" in res.line.lower()


async def test_it_never_hands_over_for_ever():
    host = Host()
    res = await engine(['type @4 "hunter2"\n'] * 10, host, password=True).run()
    assert len(host.handed) == MAX_HANDOVERS and res.outcome == REFUSED


async def test_the_users_time_is_not_the_tasks():
    now = [0.0]

    class Slow(Host):
        async def hand_over(self, line):
            now[0] += 280
            return await super().hand_over(line)

    e = engine(['type @4 "x"\n', 'type @4 "x"\n', 'click @1\ndone "Done"\n'], Slow(), password=True,
               clock=lambda: now[0])
    assert (await e.run()).outcome == DONE  # 560 s of signing in, with a 300 s limit on the task


async def test_a_dry_run_plans_the_users_step_and_asks_nothing():
    host = Host()
    res = await engine(['step "Sign in"\nyours "Sign in to Splitwise"\nclick @1\n'], host, mode=Mode.DRY_RUN).run()
    assert res.outcome == PLANNED and host.handed == []


async def test_last_nights_replies_are_pushed_to_start_and_not_offered_a_way_out():
    e = engine(['done "Here are the steps: 1. Get a Splitwise key."\n', OPEN, 'done "Opened it."\n', 'done "Opened it."\n'])
    await e.run()
    assert DO_IT_PUSH in e.planner.requests[1].history and e.opener.urls
    assert "no reason to stop" in DO_IT_PUSH


async def test_an_open_that_failed_is_not_something_done():
    """Bug 79: the failed open counted as an action, so a done with nothing done was never questioned."""
    e = engine(['open app "Splitwise"\n', 'done "I can\'t open it."\n', 'click @1\ndone "Done"\n'], status="not_supported")
    res = await e.run()
    assert any(DO_IT_PUSH in r.history for r in e.planner.requests) and res.outcome == DONE


async def test_explaining_a_step_stays_an_answer():
    e = engine(['done "Step 2 makes the sheet."\n'], goal="tell me about step 2", do_it=False)
    res = await e.run()
    assert res.outcome == DONE and len(e.planner.requests) == 1


def test_yours_is_a_command_of_the_language():
    assert is_attempt('yours "Sign in"')


async def test_the_real_card_waits_long_enough_to_sign_in(monkeypatch):
    from backend.companion.engine import entry

    got = {}

    class UI:
        async def hand_to_user(self, code, line, timeout_s=None):
            got.update(line=line, timeout_s=timeout_s)
            return "done"

    async def speak(self, text, *, wait_s=30):
        pass

    monkeypatch.setattr(entry.EngineHost, "speak", speak)
    h = entry.EngineHost.__new__(entry.EngineHost)
    h.ui = UI()
    assert await h.hand_over("Sign in.") is True and got["timeout_s"] >= 300
