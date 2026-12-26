"""G1/G2 (Chetan's first real run: Oculiz's own window in front, "open youtube" refused in 20 ms). The engine runs with
no usable window; only screen commands need one. Opening a site or an app the words name runs in every mode, dry run
included; a fresh profile still can never act on the screen (click, type, keys, scroll). Fakes only."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine.instant import Memory, match
from backend.companion.engine.loop import DONE, PLANNED, REFUSED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NO_WINDOW_LINE, NoWindow
from backend.companion.engine.planner import ScriptedPlanner, build_prompt
from tests.engine_fakes import DirectActor, RecHost, mail_driver


class Opener:
    def __init__(self, status="ok"):
        self.status, self.urls, self.apps = status, [], []

    async def open_url(self, url, named=False):
        self.urls.append((url, named))
        return self.status

    async def open_app(self, name, named=False):
        self.apps.append((name, named))
        return self.status


def eng(words, planner=None, driver=None, opener=None, mode=None, host=None, **kw):
    d = driver or mail_driver()
    return Engine(goal=words, driver=d, planner=planner or ScriptedPlanner([]), host=host or RecHost(),
                  actor=DirectActor(d), opener=opener or Opener(), instant=match(words, memory=Memory()),
                  mode=mode, **kw)


def opens_youtube():
    return ScriptedPlanner(['open url "https://www.youtube.com"\n'])


# -- no window -----------------------------------------------------------------------------------------------------------

async def test_open_youtube_with_nothing_in_front_opens_in_one_model_call():  # the planner's since 25 Dec
    o = Opener()
    plan = opens_youtube()
    res = await eng("open youtube", planner=plan, driver=NoWindow(), opener=o).run()
    assert res.outcome == DONE and res.line == "Opened YouTube." and len(plan.requests) == 1
    assert o.urls == [("https://www.youtube.com", True)]


async def test_the_planner_runs_text_only_and_a_screen_command_gets_one_line():
    plan = ScriptedPlanner(["scroll down\n"])
    res = await eng("look further down the list", planner=plan, driver=NoWindow()).run()
    assert res.outcome == REFUSED and res.line == NO_WINDOW_LINE
    assert "NO WINDOW IS IN FRONT" in build_prompt(plan.requests[0])


async def test_an_answer_needs_no_window():
    res = await eng("what is the capital of France", planner=ScriptedPlanner(['done "Paris."\n']),
                    driver=NoWindow(why="own")).run()
    assert res.outcome == DONE and res.line == "Paris."


# -- G2: named opens in every mode; never the screen in a dry run ---------------------------------------------------

async def test_a_fresh_profile_opens_what_the_words_named():
    o = Opener()
    res = await eng("open youtube", planner=opens_youtube(), opener=o).run()  # dry run (a fresh profile)
    assert res.mode == Mode.DRY_RUN and res.outcome == DONE and o.urls == [("https://www.youtube.com", True)]


async def test_a_planner_open_the_words_didnt_name_is_only_planned_in_a_dry_run():
    o = Opener()
    host = RecHost()
    res = await eng("write to Sam", planner=ScriptedPlanner(['open url "https://mail.example.com"\n']), opener=o,
                    host=host).run()
    assert res.outcome == PLANNED and o.urls == [] and any("mail.example.com" in ln for ln in host.plans[0])


@pytest.mark.parametrize("line", ["click @3\n", 'type @1 "hello"\n', 'key "Enter"\n', "scroll down\n",
                                  'select @1 "x"\n', "back\n"])
async def test_a_fresh_profile_cannot_act_on_the_screen(line):
    d = mail_driver()
    o = Opener()
    e = eng("send hello to sam", planner=ScriptedPlanner([line]), driver=d, opener=o)
    res = await e.run()
    assert res.mode == Mode.DRY_RUN and e.actor.calls == [] and not any(c[0] == "act" for c in d.calls)
    assert o.urls == [] and o.apps == []


@pytest.mark.parametrize("words", ["scroll down", "type hello", "next tab", "click", "press enter"])
async def test_instant_screen_commands_in_a_dry_run_act_on_nothing(words):
    d = mail_driver()
    e = eng(words, driver=d, pointer=lambda: (5, 5))
    await e.run()
    assert e.actor.calls == [] and not any(c[0] == "act" for c in d.calls)


def test_named():
    e = eng("open youtube and look for lumora")
    assert e.named(Command(CommandKind.OPEN_URL, url="https://www.youtube.com/results?q=x"))
    assert not e.named(Command(CommandKind.OPEN_URL, url="https://mail.example.com"))
    assert eng("open notes").named(Command(CommandKind.OPEN_APP, app="Notes"))
    assert not eng("open notes").named(Command(CommandKind.OPEN_APP, app="Mail"))


# -- acting: after an open, the window in front is driven ------------------------------------------------------------

async def test_after_an_open_in_an_acting_mode_the_new_front_window_is_driven(monkeypatch):
    from backend.companion.engine import loop as engine_loop, modes

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    modes.set_consent(Mode.BACKGROUND, True)
    modes.set_mode(Mode.BACKGROUND)
    page = mail_driver()

    async def rebind():
        return page

    plan = ScriptedPlanner(['open url "https://mail.example.com"\n', 'type @1 "sam@example.com"\ndone "ok"\n'])
    e = eng("write to sam@example.com on mail.example.com", planner=plan, driver=NoWindow(), rebind=rebind)
    res = await e.run()
    assert res.outcome == DONE and e.driver is page and e.actor.driver is page
    assert any(c[0] == "act" for c in page.calls)  # the typing went to the page that was opened


async def test_an_open_that_is_the_whole_task_only_brings_it_forward(monkeypatch):
    """Speed (the user, 18 Dec: "open gmail" took 6.8 s, 5.3 of them after Gmail had opened): when opening is the
    whole task, no window is readied for driving; what opened is brought forward."""
    from backend.companion.engine import loop as engine_loop, modes

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    modes.set_consent(Mode.BACKGROUND, True)
    modes.set_mode(Mode.BACKGROUND)
    calls = []

    async def rebind():
        calls.append("rebind")
        return mail_driver()

    async def forward():
        calls.append("forward")

    res = await eng("open youtube", planner=opens_youtube(), driver=NoWindow(),
                    rebind=rebind, forward=forward).run()
    assert res.outcome == DONE and res.line == "Opened YouTube." and calls == ["forward"]
    # a task that goes on after the open still drives the window that opened
    calls.clear()
    plan = ScriptedPlanner(['open url "https://mail.example.com"\n', 'type @1 "sam@example.com"\ndone "ok"\n'])
    res = await eng("write to sam@example.com on mail.example.com", planner=plan, driver=NoWindow(), rebind=rebind,
                    forward=forward).run()
    assert res.outcome == DONE and calls == ["rebind"]


async def test_a_browser_the_user_didnt_name_is_not_opened_as_an_app(monkeypatch):
    """Live, 18 Dec: "open gmail and summarise the latest email" planned open app "Google Chrome" first and asked."""
    from backend.companion.engine import loop as engine_loop, modes

    monkeypatch.setattr(engine_loop, "REBIND_WAIT_S", 0)
    modes.set_consent(Mode.BACKGROUND, True)
    modes.set_mode(Mode.BACKGROUND)
    o = Opener()
    plan = ScriptedPlanner(['open app "Google Chrome"\nopen url "https://mail.google.com"\n', 'done "ok"\n'])
    host = RecHost()
    res = await eng("summarise the latest email in gmail", planner=plan, driver=NoWindow(), opener=o, host=host).run()
    assert o.apps == [] and [u for u, _ in o.urls] == ["https://mail.google.com"]
    assert res.outcome == DONE
    assert engine_loop.is_browser("chrome.exe") and engine_loop.is_browser("Microsoft Edge")
    assert not engine_loop.is_browser("Excel")
    # named by the user: opened
    o2 = Opener()
    await eng("open chrome", planner=ScriptedPlanner(['open app "Chrome"\n']), driver=NoWindow(), opener=o2).run()
    assert o2.apps and o2.apps[0][0].lower().startswith("chrome") or o2.urls
