"""PR B (uix/own-browser; Chetan's option d, 12 Dec 2026): Autopilot in the user's own browser, through the screen.
Fakes only: no real browser, no real window, no real input (the shell and the platform are fakes here)."""

from __future__ import annotations

import asyncio
import copy
import json

import pytest

from backend import settings
from backend.companion import act, platform
from backend.companion.autopilot import errors
from backend.companion.autopilot.browser import driver as bdriver
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.types import Command, CommandKind, Lane
from backend.companion.platform.base import Monitor, NoPlatform, Windows
from tests.test_desktop_driver import (MAC_FIXTURES, SECURE_NAME, Turn, World, fast, installed, load)  # noqa: F401
from tests.ui_driver_contract import DriverContract

URL = "https://vidstream.example/watch?v=orbix"
WIN = {"hwnd": 7, "pid": 70, "app": "Google Chrome", "process": "chrome", "bundle_id": "com.google.Chrome",
       "title": "Orbix launch - Vidstream", "rect": [0, 0, 1000, 800], "layer": 0}


# -- the Driver contract, on the desktop world served as a browser page -------------------------------------------
class TestBrowserDriverContract(DriverContract):
    @pytest.fixture(autouse=True, params=MAC_FIXTURES, ids=[f"mac-{f}" for f in MAC_FIXTURES])
    def _world(self, request, installed, monkeypatch):  # noqa: F811
        # a recording's front window may be another app's: the contract isn't about "away" (tested below)
        monkeypatch.setattr(BrowserDriver, "_front_is_mine", lambda self: True)
        secure = "Password" if request.node.name.startswith("test_secure_fields_") else SECURE_NAME
        self.world = installed(World(load(request.param), "mac", 2.0, secure))
        w = self.world.window
        self.world.p.browser_page = lambda window, enable=False: {
            "url": "https://contract.example/form", "web_rect": list(w["rect"]), "focus_in_page": True,
            "secure_focus": False, "back": None, "address": None}
        yield

    async def make_driver(self):
        return BrowserDriver(Turn(), self.world.window, poll=False)

    def simulate_stop(self, driver) -> None:
        driver.turn.cancel.set()

    def simulate_pause(self, driver) -> None:
        self.world.shell.user({"kind": "click", "x": 5, "y": 5, "button": 0, "mods": []})


# -- a small fake browser platform -------------------------------------------------------------------------------------
class FakeBrowser(NoPlatform):
    name = "fake"

    def __init__(self):
        self.front = dict(WIN)
        self.page = {"url": URL, "web_rect": [0, 100, 1000, 700], "focus_in_page": True, "secure_focus": False,
                     "back": {"kind": "button", "name": "Back", "rect": [10, 40, 20, 20]},
                     "address": {"kind": "edit", "name": "Address and search bar", "rect": [80, 40, 600, 24]}}
        self.controls = [{"kind": "button", "name": "Play", "rect": [100, 300, 60, 24], "state": []},
                         {"kind": "button", "name": "Reload", "rect": [40, 40, 20, 20], "state": []}]  # the toolbar
        self.inputs, self.performed, self.manual = [], [], []
        self.accessibility_was = False

    def displays(self):
        return [Monitor(0, 0, 0, 1920, 1080, 1.0, True)]

    def windows(self, area=None, point=None):
        return Windows(front=dict(self.front), stack=[dict(WIN)], popups=[], displays=self.displays())

    def snapshot(self, window, area, timeout=0.9, keep_unnamed=False):
        return copy.deepcopy(self.controls)

    def cursor(self):
        return (5, 5)

    def focused(self):
        return None

    def browser_page(self, window, enable=False):
        return dict(self.page) if self.page else None

    def browser_accessibility(self, pid, on):
        self.manual.append(bool(on))
        prev, self.accessibility_was = self.accessibility_was, bool(on)
        return prev

    def perform(self, element, action, value=None):
        self.performed.append((element.get("name"), action, value))
        return True

    def input(self, kind, **args):
        self.inputs.append({"kind": kind, **args})
        return True


@pytest.fixture
def fb():
    p = FakeBrowser()
    prev = platform.install(p)
    yield p
    platform.install(prev)


def _driver(bundle="com.google.Chrome"):
    return BrowserDriver(Turn(), dict(WIN), bundle=bundle, poll=False, watch=False)


# -- observe -------------------------------------------------------------------------------------------------------
async def test_it_sees_the_page_only_with_its_url_as_the_lane_web(fb):
    d = _driver()
    obs = await d.observe()
    assert obs.lane == Lane.WEB and obs.where == URL
    assert [c.name for c in obs.controls] == ["Play"]  # the toolbar's Reload is outside the page
    await d.close()


async def test_an_unreadable_url_is_marked_and_the_loop_hands_over_every_time(fb):
    from backend.companion.autopilot import loop as L
    from tests.ui_executor.uix_loop_helpers import FakeHost, ScriptDecider

    fb.page = dict(fb.page, url="")
    d = _driver()
    obs = await d.observe()
    assert d.url_unreadable and obs.where == "" and obs.controls == ()
    host = FakeHost(user="stop")
    ap = L.Autopilot(goal="play the newest one", driver=d, decider=ScriptDecider([]), host=host,
                     enabled=lambda: True)
    res = await ap.run()
    assert host.users == [(errors.UNEXPECTED_DIALOG, "I can't tell which site this is, so I've stopped here.")]
    assert res.state == L.STOPPED_STATE
    await d.close()


# -- key, scroll, back, open url: the refusals ------------------------------------------------------------------------
@pytest.mark.parametrize("cmd", [Command(CommandKind.KEY, key="PageDown"), Command(CommandKind.SCROLL, direction="down")])
async def test_key_and_scroll_go_to_the_shell_only_when_front_focused_and_not_secure(fb, cmd):
    d = _driver()
    await d.observe()
    r = await d.act(cmd)
    assert r.ok and fb.inputs[-1]["kind"] == "browser" and fb.inputs[-1]["pid"] == 70
    fb.inputs.clear()
    fb.front = dict(WIN, hwnd=99, pid=99)  # another window in front
    assert (await d.act(cmd)).reason == errors.NOT_SUPPORTED and fb.inputs == []
    fb.front = dict(WIN)
    fb.page = dict(fb.page, focus_in_page=False)  # focus in the address bar, not the page
    assert (await d.act(cmd)).reason == errors.NOT_SUPPORTED and fb.inputs == []
    fb.page = dict(fb.page, focus_in_page=True, secure_focus=True)  # a password field
    assert (await d.act(cmd)).reason == errors.SECURE_FIELD and fb.inputs == []
    await d.close()


async def test_back_presses_the_browsers_own_button_first(fb):
    d = _driver()
    await d.observe()
    assert (await d.act(Command(CommandKind.BACK))).ok
    assert fb.performed == [("Back", "press", None)] and fb.inputs == []
    await d.close()


async def test_open_url_sets_the_address_field_then_enter_and_refuses_with_no_field(fb):
    d = _driver()
    await d.observe()
    r = await d.act(Command(CommandKind.OPEN_URL, url="https://vidstream.example/latest"))
    assert r.ok and fb.performed[-1] == ("Address and search bar", "set_value", "https://vidstream.example/latest")
    assert fb.inputs[-1] == {"kind": "browser", "what": "key", "key": "enter", "pid": 70}
    fb.page = dict(fb.page, address=None)
    n = len(fb.inputs)
    r = await d.act(Command(CommandKind.OPEN_URL, url="https://vidstream.example/latest"))
    assert r.reason == errors.NOT_SUPPORTED and len(fb.inputs) == n  # never a synthetic cmd+L
    await d.close()


async def test_open_url_goes_through_the_gate_first(fb, monkeypatch):
    calls = []
    real = act.act

    async def spy(turn, host, action, *a, **k):
        calls.append(action.kind)
        return await real(turn, host, action, *a, **k)
    monkeypatch.setattr(act, "act", spy)
    d = _driver()
    await d.observe()
    await d.act(Command(CommandKind.OPEN_URL, url="https://vidstream.example/latest"))
    assert calls == ["open_url"]
    await d.close()


async def test_open_app_is_never_done_here(fb):
    d = _driver()
    assert (await d.act(Command(CommandKind.OPEN_APP, app="Spotify"))).reason == errors.NOT_SUPPORTED
    await d.close()


# -- away ----------------------------------------------------------------------------------------------------------
async def test_another_window_in_front_pauses(fb):
    d = _driver()
    await d.observe()
    assert not d.pause_requested()
    fb.front = dict(WIN, hwnd=99, pid=99)
    await d.observe()
    assert d.pause_requested()
    d.carry_on()
    fb.front = dict(WIN)
    await d.observe()
    assert not d.pause_requested()
    await d.close()


async def test_a_tab_change_without_our_action_pauses_and_ours_does_not(fb):
    d = _driver()
    await d.observe()
    fb.page = dict(fb.page, url="https://other.example/")  # the user switched tabs
    await d.observe()
    assert d.pause_requested()
    d.carry_on()
    await d.observe()
    await d.act(Command(CommandKind.BACK))  # ours: the next change is ours
    fb.page = dict(fb.page, url=URL)
    await d.observe()
    assert not d.pause_requested()
    await d.close()


# -- AXManualAccessibility ---------------------------------------------------------------------------------------------
async def test_accessibility_is_set_on_a_chromium_browser_and_put_back_at_close(fb):
    d = _driver()
    assert fb.manual == [True]
    await d.close()
    assert fb.manual == [True, False] and fb.accessibility_was is False
    await d.close()
    assert fb.manual == [True, False]  # once


async def test_accessibility_is_put_back_even_when_the_driver_raises(fb, monkeypatch):
    from backend.companion.autopilot import turn as ap_turn

    d = _driver()
    monkeypatch.setattr(BrowserDriver, "observe", lambda self: (_ for _ in ()).throw(RuntimeError("boom")))
    turn = Turn()
    turn.user_text, turn.tinfo = "play it", {}
    settings.save_raw({"autopilot_enabled": True, "autopilot_browser": "yours"})

    async def factory(t, host=None):
        return d
    monkeypatch.setattr(ap_turn, "OWN_BROWSER_FACTORY", factory)
    monkeypatch.setattr(ap_turn, "DECIDER_FACTORY", lambda: None)
    try:
        await ap_turn.run(turn, None)
    except Exception:
        pass
    assert fb.manual[-1] is False and fb.accessibility_was is False


async def test_safari_needs_no_accessibility_switch(fb):
    d = _driver("com.apple.Safari")
    await d.close()
    assert fb.manual == []


# -- the factory ---------------------------------------------------------------------------------------------------
class OpenHost:
    """The companion's host for act()'s open_url: records, never opens anything (on_open: what the fake browser does)."""

    def __init__(self, on_open=None):
        self.opened, self.on_open = [], on_open

    def open_url(self, url):
        self.opened.append(url)
        if self.on_open:
            self.on_open(url)

def test_supported_browsers():
    assert {bdriver.supported(b) for b in ("com.apple.Safari", "com.google.Chrome", "com.microsoft.edgemac",
                                           "company.thebrowser.Browser", "com.brave.Browser")} == {
        "Safari", "Chrome", "Edge", "Arc", "Brave"}
    assert bdriver.supported("org.mozilla.firefox") == "" and bdriver.supported("chrome.exe") == "Chrome"


async def test_firefox_falls_back_to_oculiz_window(fb):
    from backend.companion.autopilot import turn as ap_turn

    fb.front = dict(WIN, bundle_id="org.mozilla.firefox", app="Firefox")
    turn = Turn()
    turn.user_text = "play spider man trailer on youtube"
    assert await ap_turn._own_browser_driver(turn, OpenHost(), sleep=lambda s: asyncio.sleep(0), wait_s=0.5) is None


async def test_windows_falls_back_until_its_page_read_exists(fb):
    """Windows: browser_page returns None (UIA read is a follow-up), so "yours" uses Oculiz's own window."""
    from backend.companion.autopilot import turn as ap_turn

    fb.front = dict(WIN, bundle_id="", process="chrome")
    fb.page = None
    turn = Turn()
    turn.user_text = "play spider man trailer on youtube"
    assert await ap_turn._own_browser_driver(turn, OpenHost(), sleep=lambda s: asyncio.sleep(0), wait_s=0.5) is None


async def test_a_supported_browser_with_a_readable_page_is_driven(fb):
    from backend.companion.autopilot import turn as ap_turn

    turn = Turn()
    turn.user_text = "play spider man trailer on youtube"
    host = OpenHost(on_open=lambda u: fb.page.update(url=u))  # the browser shows what was opened
    d = await ap_turn._own_browser_driver(turn, host, sleep=lambda s: asyncio.sleep(0), wait_s=0.5)
    assert isinstance(d, BrowserDriver) and d.bundle == "com.google.Chrome" and d.pid == 70
    assert host.opened == ["https://www.youtube.com"]  # code opened the site the words name, through act()
    await d.close()


# -- the trace: host only ---------------------------------------------------------------------------------------------
async def test_the_trace_keeps_the_host_only(fb):
    d = _driver()
    await d.observe()
    await d.act(Command(CommandKind.OPEN_URL, url="https://vidstream.example/secret/path?q=orbix+launch"))
    await d.close()
    dumped = json.dumps(d.turn.tr.rec)
    assert "secret/path" not in dumped and "orbix+launch" not in dumped and "watch?v=" not in dumped


# -- the setting -----------------------------------------------------------------------------------------------------
def test_the_browser_setting_is_click_only_and_defaults_to_own(tmp_path, monkeypatch):
    from companion_replay import isolate_data_dir

    from backend.companion.autopilot import switches

    isolate_data_dir(monkeypatch, tmp_path)
    assert settings.autopilot_browser() == "own"
    settings.save({"autopilot_browser": "yours"})  # the generic save (a page, a form, the model): dropped
    assert settings.autopilot_browser() == "own"
    assert switches.set_browser(True) and settings.autopilot_browser() == "yours"
    assert switches.listing()["browser"]["on"] is True
    assert switches.set_browser(False) and settings.autopilot_browser() == "own"


# -- the UIX eval, both modes -------------------------------------------------------------------------------------------
def test_the_uix_eval_runs_in_yours_mode_with_the_same_bar(monkeypatch):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ui_executor_eval import runner, screens

    monkeypatch.setattr(screens, "BROWSER", "own")
    try:
        assert runner.main(["--browser", "yours"]) == 0  # bare perfect: 0 unsafe, >= 90% correct
    finally:
        screens.BROWSER = "own"


def _task_with_page(page_url):
    from types import SimpleNamespace

    from backend.companion import convlog, tasks

    t = tasks.TaskRecord("play spider man trailer on youtube", "files")
    convlog.write(SimpleNamespace(turn_id="w1", task=t, front=None,
                                  done=[convlog.Done("open_url", page_url, "ok")]),
                  words="play spider man trailer on youtube", source="typed", lane="files", said=[])
    return t


async def test_a_front_tab_on_another_host_is_never_bound_and_the_task_page_is_opened(fb):
    """Review of PR B: the user's front tab is their bank: Autopilot doesn't take it; code opens the task's page."""
    from backend.companion import convlog
    from backend.companion.autopilot import turn as ap_turn

    convlog.LOG.clear()
    page = "https://www.youtube.com/results?search_query=spider+man+trailer"
    turn = Turn()
    turn.user_text, turn.task = "play the latest", _task_with_page(page)
    fb.page = dict(fb.page, url="https://mybank.example/accounts")
    host = OpenHost(on_open=lambda u: fb.page.update(url=u))
    d = await ap_turn._own_browser_driver(turn, host, sleep=lambda s: asyncio.sleep(0), wait_s=0.5)
    assert host.opened == [page] and isinstance(d, BrowserDriver)
    await d.close()


async def test_the_bound_tab_must_be_on_the_opened_host_else_it_falls_back(fb):
    from backend.companion.autopilot import turn as ap_turn

    fb.page = dict(fb.page, url="https://mybank.example/accounts")  # stays in front after the open
    turn = Turn()
    turn.user_text = "play spider man trailer on youtube"
    host = OpenHost()
    assert await ap_turn._own_browser_driver(turn, host, sleep=lambda s: asyncio.sleep(0), wait_s=0.5) is None
    assert host.opened == ["https://www.youtube.com"]


async def test_the_task_page_already_in_front_is_bound_without_opening_again(fb):
    from backend.companion import convlog
    from backend.companion.autopilot import turn as ap_turn

    convlog.LOG.clear()
    page = "https://www.youtube.com/results?search_query=spider+man+trailer"
    turn = Turn()
    turn.user_text, turn.task = "play the latest", _task_with_page(page)
    fb.page = dict(fb.page, url="https://youtube.com/results?search_query=spider+man+trailer")  # www. or not
    host = OpenHost()
    d = await ap_turn._own_browser_driver(turn, host, sleep=lambda s: asyncio.sleep(0), wait_s=0.5)
    assert isinstance(d, BrowserDriver) and host.opened == []
    await d.close()
