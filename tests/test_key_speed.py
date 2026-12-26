"""Bug 12 (24 Dec 2026): one key press took over a second (cmd+a 1,070 ms on a Google results page, Enter 31 ms in the
same run; cmd+c and cmd+l 1.6 s before off_window). A key reaches the task's app with no wait when it is already in
front with the keyboard in its page: where the keyboard is is read once per key (a quick read of the focused element,
the whole page only when that can't say), a window is raised only when it isn't in front (once per key), and the parts
are timed on the engine trace's act event. Every safety refusal still happens. Fakes only."""

from __future__ import annotations

import collections
import json

import pytest

from backend.companion import platform
from backend.companion.autopilot import errors
from backend.companion.autopilot.browser.driver import BrowserDriver, FOCUS_OUTSIDE
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Lane
from tests.test_single_keys import Turn
from tests.test_uix_own_browser import WIN, FakeBrowser

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]

IN_PAGE = {"url": "https://vidstream.example/watch?v=orbix", "web_rect": [0, 100, 1000, 700], "focus_in_page": True,
           "secure_focus": False, "focus_role": "AXGroup"}


class Counting(FakeBrowser):
    """The fake browser, counting every read and raise; `quick`: what browser_focus answers (None: can't say)."""

    def __init__(self, quick=None, behind=False, movable=True, refuse_first=False, focused=None):
        super().__init__()
        self.calls = collections.Counter()
        self.quick = quick
        self.movable, self.refuse_first = movable, refuse_first
        self.focus_el = focused if focused is not None else {"kind": "button", "name": "Play"}
        if behind:
            self.front = dict(WIN, hwnd=99, pid=99)  # another app's window in front

    def browser_focus(self, window):
        self.calls["browser_focus"] += 1
        return dict(self.quick) if self.quick else None

    def browser_page(self, window, enable=False):
        self.calls["browser_page"] += 1
        return super().browser_page(window)

    def focused(self):
        self.calls["focused"] += 1
        return dict(self.focus_el) if self.focus_el else None

    def show_window(self, window):
        self.calls["show_window"] += 1
        if self.movable:
            self.front = dict(WIN)
        return self.movable

    def input(self, kind, **args):
        self.calls["input"] += 1
        if self.refuse_first and self.calls["input"] == 1:
            return False  # the shell: the task's app isn't the active one yet
        return super().input(kind, **args)


@pytest.fixture
def world():
    made = []

    def make(**kw):
        p = Counting(**kw)
        made.append((p, platform.install(p)))
        return p

    yield make
    for _p, prev in reversed(made):
        platform.install(prev)


async def _browser_key(p, key):
    d = BrowserDriver(Turn(), dict(WIN), bundle="com.google.Chrome", poll=False, watch=False)
    front = dict(p.front)
    p.front = dict(WIN)
    await d.observe()  # the step's look (the task's window in front)
    p.front = front
    p.calls.clear()
    r = await d.act(Command(CommandKind.KEY, key=key))
    await d.close()
    return d, r


async def _desktop_key(p, key):
    d = DesktopDriver(Turn(), dict(WIN), poll=False, watch=False)
    await d.observe()
    p.calls.clear()
    r = await d.act(Command(CommandKind.KEY, key=key))
    await d.close()
    return d, r


# -- the browser: in front, the keyboard in its page --------------------------------------------------------------------
@pytest.mark.parametrize("key", ["cmd+a", "f", "PageDown", "Delete", "cmd+c"])
async def test_a_key_in_front_reads_focus_once_quickly_and_raises_nothing(world, key):
    p = world(quick=IN_PAGE)
    d, r = await _browser_key(p, key)
    assert r.ok and p.inputs[-1]["kind"] == "browser" and p.inputs[-1]["pid"] == WIN["pid"]
    assert p.calls["browser_focus"] == 1 and p.calls["browser_page"] == 0  # no whole-page read at all
    assert p.calls["show_window"] == 0 and p.calls["input"] == 1
    parts = d.key_timing
    assert parts["focus_reads"] == 1 and "page_reads" not in parts and "raises" not in parts and parts["sends"] == 1
    assert {"front_ms", "focus_ms", "check_ms", "send_ms", "total_ms"} <= set(parts)


@pytest.mark.parametrize("key", ["cmd+a", "f", "PageDown"])
async def test_with_no_quick_read_the_whole_page_is_read_once_not_twice(world, key):
    p = world(quick=None)
    d, r = await _browser_key(p, key)
    assert r.ok and p.calls["browser_page"] == 1 and p.calls["show_window"] == 0
    assert d.key_timing["page_reads"] == 1


async def test_enter_reads_the_page_once_before_the_key(world):
    """One read before the key, not two, and none after it: what the page made of it is engine/watch.py's to say."""
    p = world(quick=IN_PAGE)
    p.confirm_focused = lambda pid, cancel=False: "unsupported"
    seen = []
    orig = p.input

    def input_(kind, **args):
        seen.append((p.calls["browser_focus"], p.calls["browser_page"]))
        p.page = dict(p.page, url="https://vidstream.example/results")  # the key changed the page
        return orig(kind, **args)

    p.input = input_
    d, r = await _browser_key(p, "Enter")
    assert r.ok and r.changed is None
    assert seen == [(1, 0)] and p.calls["show_window"] == 0
    assert (p.calls["browser_focus"], p.calls["browser_page"]) == (1, 0)


# -- the browser: behind, or the shell says not yet ---------------------------------------------------------------------
@pytest.mark.parametrize("key", ["cmd+a", "f", "PageDown"])
async def test_a_key_with_the_window_behind_raises_it_once_then_reads_once(world, key):
    p = world(quick=IN_PAGE, behind=True)
    d, r = await _browser_key(p, key)
    assert r.ok and p.calls["show_window"] == 1 and p.calls["input"] == 1
    assert p.calls["browser_focus"] == 1 and p.calls["browser_page"] == 0  # nothing read behind the other window
    assert d.key_timing["raises"] == 1 and "raise_ms" in d.key_timing


async def test_a_window_that_cant_come_forward_is_off_window_with_no_read_and_one_try(world):
    p = world(quick=IN_PAGE, behind=True, movable=False)
    d, r = await _browser_key(p, "cmd+c")
    assert not r.ok and r.reason == errors.OFF_WINDOW
    assert p.calls["show_window"] == 1 and p.calls["browser_focus"] == 0 and p.calls["browser_page"] == 0
    assert p.calls["input"] == 0 and p.inputs == []


async def test_the_shell_saying_not_yet_raises_once_and_sends_again(world):
    p = world(quick=IN_PAGE, refuse_first=True)
    d, r = await _browser_key(p, "cmd+a")
    assert r.ok and p.calls["show_window"] == 1 and p.calls["input"] == 2
    assert d.key_timing["raises"] == 1 and d.key_timing["sends"] == 2


# -- the browser: every refusal still happens -----------------------------------------------------------------------------
async def test_secure_focus_from_the_quick_read_is_refused(world):
    p = world(quick=dict(IN_PAGE, focus_role="AXSecureTextField", secure_focus=True))
    for key in ("k", "cmd+a", "PageDown"):
        _d, r = await _browser_key(p, key)
        assert not r.ok and r.reason == errors.SECURE_FIELD
    assert p.inputs == []


@pytest.mark.parametrize("role", ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"])
async def test_a_letter_never_goes_into_a_text_box(world, role):
    p = world(quick=dict(IN_PAGE, focus_role=role))
    _d, r = await _browser_key(p, "f")
    assert not r.ok and r.reason == errors.NOT_SUPPORTED and p.inputs == []


async def test_focus_outside_the_page_reads_the_whole_page_and_is_refused(world):
    p = world(quick=None)
    p.page = dict(p.page, focus_in_page=False)  # the address bar has the keyboard
    _d, r = await _browser_key(p, "PageDown")
    assert not r.ok and r.reason == FOCUS_OUTSIDE and p.inputs == []
    assert p.calls["show_window"] == 1  # one raise to give the page the keyboard back, never more


async def test_an_asking_key_still_asks(world, monkeypatch):
    from backend.companion import commits

    monkeypatch.setattr(commits, "ONLY", False)
    p = world(quick=IN_PAGE)
    d = BrowserDriver(Turn(answer="cancel"), dict(WIN), bundle="com.google.Chrome", poll=False, watch=False)
    await d.observe()
    r = await d.act(Command(CommandKind.KEY, key="cmd+q"))
    assert not r.ok and r.reason == errors.DECLINED and p.inputs == []
    assert "card_ms" in d.key_timing
    await d.close()


# -- the desktop driver ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["cmd+a", "f", "Enter", "Delete"])
async def test_desktop_key_in_front_reads_focus_at_most_once_and_raises_nothing(world, key):
    p = world()
    d, r = await _desktop_key(p, key)
    assert r.ok and p.calls["show_window"] == 0 and p.calls["input"] == 1
    assert p.calls["focused"] <= 1 and d.key_timing.get("focus_reads", 0) == p.calls["focused"]


async def test_desktop_shell_saying_not_yet_raises_once(world):
    p = world(refuse_first=True)
    d, r = await _desktop_key(p, "cmd+a")
    assert r.ok and p.calls["show_window"] == 1 and p.calls["input"] == 2 and d.key_timing["raises"] == 1


async def test_desktop_secure_field_is_refused(world):
    p = world(focused={"kind": "edit", "name": "Password", "password": True})
    _d, r = await _desktop_key(p, "cmd+a")
    assert not r.ok and r.reason == errors.SECURE_FIELD and p.inputs == []


async def test_desktop_key_with_another_app_in_front_is_off_window(world):
    p = world(behind=True, movable=False)
    d = DesktopDriver(Turn(), dict(WIN), poll=False, watch=False)
    r = await d.act(Command(CommandKind.KEY, key="cmd+a"))
    assert not r.ok and r.reason == errors.OFF_WINDOW and p.inputs == [] and "front_ms" in d.key_timing
    await d.close()


# -- the engine's trace -------------------------------------------------------------------------------------------------
async def test_the_engine_trace_keeps_the_key_parts_numbers_only():
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.modes import Mode
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost

    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)

    class Timed(FakeDriver):
        key_timing = None

        async def act(self, command):
            r = await super().act(command)
            if command.kind == CommandKind.KEY:
                self.key_timing = {"front_ms": 1, "focus_ms": 2, "send_ms": 3, "focus_reads": 1, "sends": 1,
                                   "total_ms": 7}
            return r

    d = Timed([Screen("s", [FakeControl("textbox", "Search")])], lane=Lane.DESKTOP)
    eng = Engine(goal="select everything in the search box", driver=d,
                 planner=ScriptedPlanner(['key "cmd+a"\ndone "selected"\n']), host=RecHost(), actor=DirectActor(d))
    await eng.run()
    recs = [json.loads(ln) for ln in eng.trace.path.read_text().splitlines()]
    acts = [r for r in recs if r["event"] == "act" and r.get("kind") == "key"]
    assert acts and isinstance(acts[0]["driver_ms"], int)
    assert acts[0]["key_parts"] == {"front_ms": 1, "focus_ms": 2, "send_ms": 3, "focus_reads": 1, "sends": 1,
                                    "total_ms": 7}
    assert all(isinstance(v, int) for v in acts[0]["key_parts"].values())


def test_timing_summary_is_numbers_only():
    from backend.companion.autopilot.keys import Timing

    t = Timing()
    t.count("focus_reads")
    t.add("focus", 0.0)
    out = t.summary()
    assert set(out) == {"focus_ms", "focus_reads", "total_ms"} and all(isinstance(v, int) for v in out.values())


async def test_a_read_older_than_the_reuse_window_is_read_again_before_the_send(world, monkeypatch):
    """A card between the rules and the send (the user's answer takes time): the keyboard may have moved, so the check
    before the send reads again; a secure field that took the focus meanwhile is refused."""
    from backend.companion.autopilot.browser import driver as bdriver

    monkeypatch.setattr(bdriver, "KEY_READ_REUSE_S", -1.0)  # as if the card took longer than the reuse window
    p = world(quick=dict(IN_PAGE, focus_role=""))  # focus unknown: the "Press f" card
    answers = [dict(IN_PAGE, focus_role=""), dict(IN_PAGE, focus_role="AXSecureTextField", secure_focus=True)]
    p.browser_focus = lambda window: (p.calls.update(["browser_focus"]), answers.pop(0) if answers else None)[1]
    _d, r = await _browser_key(p, "f")
    assert not r.ok and r.reason == errors.SECURE_FIELD and p.inputs == [] and p.calls["browser_focus"] == 2


async def test_focus_in_another_web_area_than_the_tasks_page_reads_the_whole_page(world):
    """A side panel or a docked tool in the same window has the keyboard: the quick read's page isn't the one the task
    looks at, so the whole page decides (focus outside the task's page: refused)."""
    p = world(quick=dict(IN_PAGE, web_rect=[700, 100, 300, 700]))
    p.page = dict(p.page, focus_in_page=False)
    _d, r = await _browser_key(p, "PageDown")
    assert not r.ok and r.reason == FOCUS_OUTSIDE and p.inputs == [] and p.calls["browser_page"] >= 1
