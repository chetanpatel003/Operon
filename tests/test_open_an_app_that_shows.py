"""Bug 155 (live, 25 Dec, eng-4e3da17e08 and eng-1f8dac29ac): "open Claude Code" started a background helper whose name
begins that way and that never shows a window; then nothing was said or done until the user stopped it. Made-up apps in
a temp folder, fake windows: nothing is opened."""

from __future__ import annotations

import plistlib
from types import SimpleNamespace

import pytest

from backend.companion import platform
from backend.companion.engine import entry, loop as engine_loop, modes
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform import apps
from backend.companion.platform.files import FilesError
from tests.engine_fakes import DirectActor, RecHost
from tests.test_engine_real_windows import mail_driver


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """Make apps: name -> what its Info.plist says."""
    monkeypatch.setattr(apps, "MAC_APP_DIRS", (str(tmp_path),))

    def make(**named):
        for name, info in named.items():
            d = tmp_path / f"{name.replace('_', ' ')}.app" / "Contents"
            d.mkdir(parents=True)
            if info is not None:
                (d / "Info.plist").write_bytes(plistlib.dumps(info))
    return make


# -- which app a name means ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("flag", [True, 1, "1", "YES", "true"])
def test_a_background_helper_is_never_the_app_that_was_asked_for(installed, flag):
    installed(Quarkle={}, Quarkle_Code_URL_Handler={"LSBackgroundOnly": flag}, Zed_Helper={"LSBackgroundOnly": flag})
    assert apps.find_app("Quarkle Code", "mac") is None and apps.find_app("Zed Helper", "mac") is None
    assert apps.near("Quarkle Code", "mac") == ["Quarkle"]
    with pytest.raises(FilesError):
        apps.launch("Quarkle Code", "mac")


@pytest.mark.parametrize("info", [{}, None, {"LSBackgroundOnly": False}, {"LSBackgroundOnly": "0"}, {"LSUIElement": True}])
def test_every_other_app_is_found_as_before(installed, info):
    installed(Quarkle_Studio=info)
    assert apps.find_app("quarkle", "mac").endswith("Quarkle Studio.app")
    assert apps.find_app("Quarkle Studio", "mac", exact=True).endswith("Quarkle Studio.app")


def test_a_helper_no_longer_hides_the_one_real_match(installed):
    installed(Quarkle_Studio={}, Quarkle_Updater={"LSBackgroundOnly": True})
    assert apps.find_app("quarkle", "mac").endswith("Quarkle Studio.app")



def test_which_names_are_near(installed):
    installed(Quarkle={}, Quarkel_Notes={}, Zed={}, Red_Pen={})
    assert apps.near("Quarkle Code", "mac") == ["Quarkle"] and apps.near("Quarkel Note", "mac") == ["Quarkel Notes"]
    assert apps.near("Violin", "mac") == [] and apps.near("", "mac") == []


# -- the wait for its window ----------------------------------------------------------------------------------------------------
def win(hwnd, name, **more):
    return {"hwnd": hwnd, "pid": hwnd * 10, "app": name, "process": name.lower(), "title": name,
            "bundle_id": f"com.example.{name.lower()}", "rect": [0, 0, 900, 700], **more}


class Screen:
    name = "mac"

    def __init__(self, *stack):
        self.stack, self.shown = list(stack), []

    def windows(self, *a, **k):
        return SimpleNamespace(front=self.stack[0] if self.stack else {}, stack=list(self.stack), popups=[], displays=[])

    def show_window(self, w):
        self.shown.append(w["hwnd"])
        return True


@pytest.fixture
def opened(installed, monkeypatch):
    monkeypatch.setattr(entry, "FRONT_WAIT_S", 0.1)
    monkeypatch.setattr(entry, "APP_WAIT_S", 0.6)
    monkeypatch.setattr(entry, "_is_mac", lambda: True)
    monkeypatch.setattr(entry, "DRIVER_FACTORY", None)
    wait = entry._wait_for_new_front
    monkeypatch.setattr(entry, "_wait_for_new_front", lambda before, **k: wait(before, **{**k, "limit_s": 0.1}))
    monkeypatch.setattr(apps, "_win", lambda os_name=None: False)
    installed(Quarkle={"CFBundleIdentifier": "com.example.quarkle"}, Tray={"LSUIElement": True})

    async def driver(turn, host, mode, here=False):
        return SimpleNamespace(where=turn)
    monkeypatch.setattr(entry, "_driver", driver)
    from backend.companion.autopilot import turn as turn_mod
    monkeypatch.setattr(turn_mod, "attach_gate", lambda *a: None)

    async def go(app, screen):
        monkeypatch.setattr(platform, "get", lambda: screen)
        front = screen.stack[0]
        t = SimpleNamespace(engine_front_hwnd=front["hwnd"], engine_opened_app=app,
                            engine_titles={w["hwnd"]: w["title"] for w in screen.stack})
        said = []

        async def say(x):
            said.append(x)
            screen.after_say(screen) if hasattr(screen, "after_say") else None
        return await entry._rebind(t, None, Mode.DRIVE, say), said, t
    return go


async def test_an_app_that_shows_no_window_is_said_so_and_the_one_in_front_isnt_used(opened):
    d, said, t = await opened("Quarkle", Screen(win(1, "Notes")))
    assert d is None and said == ["Waiting for Quarkle to come up."]
    assert t.engine_no_window == "I opened Quarkle, but it hasn't shown a window, so I've stopped."


async def test_a_menu_bar_app_is_not_waited_for_twice(opened, monkeypatch):
    monkeypatch.setattr(entry, "APP_WAIT_S", 30)
    d, said, t = await opened("Tray", Screen(win(1, "Notes")))
    assert d is None and said == [] and "menu bar" in t.engine_no_window


async def test_a_slow_app_is_still_waited_for(opened):
    s = Screen(win(1, "Notes"))
    s.after_say = lambda s: s.stack.insert(0, win(2, "Quarkle"))
    d, said, t = await opened("Quarkle", s)
    assert d is not None and len(said) == 1 and not getattr(t, "engine_no_window", "")


async def test_a_window_whose_process_has_another_name_is_the_apps(opened):
    s = Screen(win(1, "Notes"), win(2, "qk", bundle_id="com.example.quarkle", title="Untitled"))
    d, said, _t = await opened("Quarkle", s)
    assert d is not None and said == [] and s.shown == [2]


async def test_a_new_window_nobody_can_name_goes_on_as_before(opened):
    s = Screen(win(1, "Notes"))
    s.after_say = lambda s: s.stack.insert(0, win(3, "Other"))
    d, _said, _t = await opened("Quarkle", s)
    assert d is not None


# -- what the task does with it -----------------------------------------------------------------------------------------------
class Opener:
    no_window = ""

    def __init__(self, status="ok", near=(), no_window=""):
        self.status, self.names, self.line, self.apps = status, list(near), no_window, []

    def near(self, name):
        return self.names

    async def open_app(self, name, named=False):
        self.apps.append(name)
        self.no_window = self.line
        return self.status if len(self.apps) == 1 else "ok"

    async def open_url(self, url, named=False):
        return "ok"


async def run(goal, opener, *replies):
    modes.set_consent(Mode.DRIVE, True)
    engine_loop_wait, engine_loop.REBIND_WAIT_S = engine_loop.REBIND_WAIT_S, 0

    async def rebind():
        return None
    try:
        d = mail_driver()
        plan = ScriptedPlanner(list(replies))
        res = await Engine(goal=goal, driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), opener=opener,
                           mode=Mode.DRIVE, rebind=rebind).run()
        return res, plan, d
    finally:
        engine_loop.REBIND_WAIT_S = engine_loop_wait
        modes.set_consent(Mode.DRIVE, False)


@pytest.mark.parametrize("goal, outcome", [("open quarkle", DONE), ("open quarkle and write hello", FAILED)])
async def test_the_task_ends_with_that_line(goal, outcome):
    res, plan, d = await run(goal, Opener(no_window="I opened Quarkle, but it hasn't shown a window, so I've stopped."),
                             'open app "Quarkle"\nclick @1\n', 'done "Opened."\n')
    assert res.line.startswith("I opened Quarkle, but") and res.outcome == outcome and len(plan.requests) == 1
    assert not [c for c in d.calls if c[0] == "act"]


async def test_the_planner_hears_the_nearest_real_app():
    _r, plan, _d = await run("open quarkle code", Opener("not_supported", near=["Quarkle"]),
                             'open app "Quarkle Code"\n', 'ask "Did you mean Quarkle?" ["Quarkle", "No"]\n', 'done "ok"\n')
    assert 'the nearest here: "Quarkle"' in plan.requests[1].history


async def test_with_none_near_its_website_as_before():
    _r, plan, _d = await run("open quarkle", Opener("not_supported"), 'open app "Quarkle"\n', 'done "ok"\n')
    assert "use its website instead" in plan.requests[1].history
