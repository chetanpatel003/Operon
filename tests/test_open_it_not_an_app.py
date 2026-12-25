"""Bug 78 (live, 25 Dec): "open it", said right after Oculiz named a page, was tried as an app called "it"; that failed,
and the planner got a failed step instead of a clean request. A word after "open" is an app's name only when this
computer has that app; anything else is the planner's."""

import types

import pytest

from backend.companion import platform
from backend.companion.engine import entry, modes
from backend.companion.engine.instant import Memory, match
from backend.companion.engine.loop import DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import PlannerError, ScriptedPlanner, build_prompt
from backend.companion.platform import apps
from tests.engine_fakes import DirectActor, RecHost, mail_driver

INSTALLED = {"notes": "/Applications/Notes.app", "googlechrome": "/Applications/Google Chrome.app",
             "whatsapp": "/Applications/WhatsApp.app", "pages": "/Applications/Pages.app"}
NOT_APPS = ["open it", "open that", "open them", "open both", "open number two", "launch it", "start it", "it kholo",
            "isko kholo", "usko khol do", "wahi kholo", "woh wala kholo", "open eso", "open दूसरा",
            "open page"]  # Pages is installed: the start of an app's name is a guess, not its name


class Opener(entry.OpenHost):
    """The real opener's can_open; opening is only noted."""

    def __init__(self):
        self.reused, self.apps, self.urls = False, [], []

    async def open_app(self, name, named=False):
        self.apps.append(name)
        return "ok"

    async def open_url(self, url, named=False):
        self.urls.append(url)
        return "ok"


@pytest.fixture(autouse=True)
def this_computer(monkeypatch):
    monkeypatch.setattr(apps, "_mac_apps", lambda: dict(INSTALLED))
    monkeypatch.setattr(apps, "_win_apps", lambda: dict(INSTALLED))
    stack = [{"app": "Blender", "process": "Blender", "title": "scene", "hwnd": 7, "pid": 70}]
    monkeypatch.setattr(platform, "get", lambda: types.SimpleNamespace(
        name="mac", windows=lambda: types.SimpleNamespace(stack=stack)))
    monkeypatch.setattr(entry, "minimised_windows", lambda: [])


async def run(words, reply='done "ok"\n', mode=Mode.DRIVE, fail=None, **kw):
    modes.set_consent(mode, True)
    modes.set_mode(mode)
    d, o, plan = mail_driver(), Opener(), ScriptedPlanner([reply] * 4, fail=fail)
    eng = Engine(goal=words, driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), opener=o,
                 instant=match(words, memory=Memory()), mode=mode, **kw)
    return await eng.run(), o, plan


@pytest.mark.parametrize("words", NOT_APPS)
async def test_a_word_that_is_no_app_here_is_never_tried_as_one(words):
    _, down, _p = await run(words, fail=PlannerError("busy"))
    assert down.apps == []
    _, o, plan = await run(words)
    assert o.apps == [] and plan.requests
    assert "[failed]" not in build_prompt(plan.requests[0])


async def test_open_it_opens_what_the_planner_says_it_is():
    res, o, plan = await run("open it", 'open url "https://secure.splitwise.com/apps"\ndone "Opened."\n')
    assert o.apps == [] and o.urls[0] == "https://secure.splitwise.com/apps" and res.outcome == DONE


@pytest.mark.parametrize("words,name", [
    ("open Notes", "Notes"), ("open chrome", "chrome"), ("notes kholo", "notes"),
    ("open blender", "blender"),  # not in the Applications folders, but its window is open
    ("open spotify", "spotify"),  # not installed: its website is known, and the launch offers it
])
async def test_an_app_this_computer_has_still_opens_with_the_planner_down(words, name):
    res, o, _ = await run(words, fail=PlannerError("busy"))  # the rule is the planner's backup, 25 Dec
    assert o.apps == [name] and res.outcome == DONE


async def test_a_lookup_that_breaks_tries_the_open_as_before(monkeypatch):
    def broken(*a, **k):
        raise OSError("no list")

    monkeypatch.setattr(apps, "find_app", broken)
    _, o, _plan = await run("open Notes", fail=PlannerError("busy"))
    assert o.apps == ["Notes"]
