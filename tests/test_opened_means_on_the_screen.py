"""Bug 159 (live, 25 Dec, eng-8d34ce969c): an app already running in a full-screen Space was opened with nothing of the
user's in front. macOS made it the active app but didn't slide to it; `open` had returned 0, so it counted as opened,
twice, and the task then said nothing was in front. Opened means its window is on the screen. Fake windows only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.companion import platform
from backend.companion.engine import entry
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine import modes
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost
from tests.test_open_an_app_that_shows import Screen as Shown, installed, opened, win  # noqa: F401  (fixtures)


class Screen(Shown):
    """`other`: windows that exist and aren't on the screen; `comes`: which of them come when asked."""

    def __init__(self, *stack, other=(), comes=True):
        super().__init__(*stack)
        self.other, self.comes, self.asked = list(other), comes, []

    def other_spaces(self):
        return [dict(w, on_screen=False) for w in self.other]

    def bring_back(self, w):
        self.asked.append(w["hwnd"])
        if self.comes:
            self.other = [x for x in self.other if x["hwnd"] != w["hwnd"]]
            self.stack.insert(0, win(w["hwnd"], w["app"]))
        return self.comes


OWN = win(9, "Oculiz", bundle_id="com.oculiz.app")


def start(monkeypatch, app, screen):
    """As when the app has just been launched, whatever was in front before."""
    monkeypatch.setattr(platform, "get", lambda: screen)
    usable = [w for w in screen.stack if not entry.not_a_target(w)]
    t = SimpleNamespace(engine_opened_app="")
    if usable:
        t.engine_front_hwnd = usable[0]["hwnd"]
    entry.note_windows(t)
    t.engine_opened_app = app
    said = []

    async def say(x):
        said.append(x)
        if hasattr(screen, "after_say"):
            screen.after_say(screen)
    return t, say, said


FRONTS = [(), (OWN,), (win(1, "Notes"),), (OWN, win(1, "Notes"))]


@pytest.mark.parametrize("front", FRONTS)
async def test_a_window_on_another_space_is_brought_to_this_one(opened, monkeypatch, front):  # noqa: F811
    s = Screen(*front, other=[win(2, "Quarkle")])
    t, say, said = start(monkeypatch, "Quarkle", s)
    d = await entry._rebind(t, None, Mode.DRIVE, say)
    assert d is not None and s.asked == [2] and t.engine_opened_hwnd == 2 and said == []


@pytest.mark.parametrize("front", FRONTS)
async def test_one_that_doesnt_come_is_said_plainly(opened, monkeypatch, front):  # noqa: F811
    s = Screen(*front, other=[win(2, "Quarkle")], comes=False)
    t, say, said = start(monkeypatch, "Quarkle", s)
    d = await entry._rebind(t, None, Mode.DRIVE, say)
    assert d is None and s.asked == [2]
    assert "Quarkle is open" in t.engine_no_window and "couldn't bring its window" in t.engine_no_window


@pytest.mark.parametrize("front", FRONTS)
async def test_a_slow_app_is_waited_for_with_nothing_in_front_too(opened, monkeypatch, front):  # noqa: F811
    s = Screen(*front)
    s.after_say = lambda s: s.stack.insert(0, win(2, "Quarkle"))
    t, say, said = start(monkeypatch, "Quarkle", s)
    assert await entry._rebind(t, None, Mode.DRIVE, say) is not None and len(said) == 1


async def test_one_that_first_shows_on_another_space_while_waited_for(opened, monkeypatch):  # noqa: F811
    s = Screen(win(1, "Notes"))
    s.after_say = lambda s: s.other.append(win(2, "Quarkle"))
    t, say, _said = start(monkeypatch, "Quarkle", s)
    assert await entry._rebind(t, None, Mode.DRIVE, say) is not None and s.asked == [2]


async def test_nothing_is_brought_up_for_an_app_that_is_on_the_screen(opened, monkeypatch):  # noqa: F811
    s = Screen(win(1, "Notes"), win(2, "Quarkle"), other=[win(3, "Quarkle")])
    t, say, _said = start(monkeypatch, "Quarkle", s)
    assert await entry._rebind(t, None, Mode.DRIVE, say) is not None and s.asked == [] and s.shown == [2]


async def test_another_apps_hidden_window_is_left_alone(opened, monkeypatch):  # noqa: F811
    s = Screen(win(1, "Notes"), other=[win(3, "Zed")])
    t, say, _said = start(monkeypatch, "Quarkle", s)
    assert await entry._rebind(t, None, Mode.DRIVE, say) is None and s.asked == []


@pytest.mark.parametrize("comes", [True, False])
async def test_when_opening_was_the_whole_task_it_is_checked_too(opened, monkeypatch, comes):  # noqa: F811
    s = Screen(OWN, other=[win(2, "Quarkle")], comes=comes)
    t, say, _said = start(monkeypatch, "Quarkle", s)
    await entry._forward_opened(t, say)
    assert s.asked == [2] and bool(getattr(t, "engine_no_window", "")) is not comes


@pytest.mark.parametrize("goal, outcome", [("open quarkle", DONE), ("open quarkle and call Zara", FAILED)])
async def test_the_task_ends_with_that_line_and_never_opens_it_again(goal, outcome):
    class Opener:
        no_window, did = "", 0

        async def open_app(self, name, named=False):
            Opener.did += 1
            self.no_window = "Quarkle is open, but I couldn't bring its window to this screen."
            return "ok"

    async def none():
        return None
    o, d = Opener(), NoWindow()
    modes.set_consent(Mode.DRIVE, True)
    try:
        res = await Engine(goal=goal, driver=d, planner=ScriptedPlanner(['open app "Quarkle"\n'] * 3), host=RecHost(),
                           actor=DirectActor(d), opener=o, rebind=none, forward=none, mode=Mode.DRIVE).run()
    finally:
        modes.set_consent(Mode.DRIVE, False)
    assert res.outcome == outcome and "couldn't bring its window" in res.line and Opener.did == 1


@pytest.mark.parametrize("comes", [True, False])
@pytest.mark.parametrize("front", FRONTS)
@pytest.mark.parametrize("by", ["planner", "backup"])
async def test_open_x_alone_says_opened_only_once_its_window_is_here(opened, monkeypatch, by, front, comes):  # noqa: F811
    """With #216 a request that is only "open X" ends right after the open, with no rebind: the real opener and the real
    step that brings it forward, the planner opening it or the word rule with the planner down."""
    from backend.companion.autopilot.desktop import driver as desktop
    from backend.companion.engine import instant
    from backend.companion.engine.planner import PlannerError

    s = Screen(*front, other=[win(2, "Quarkle")], comes=comes)
    t, say, _said = start(monkeypatch, "", s)
    launched = []

    async def launch(turn, host, name, **k):
        launched.append(name)
        return ""
    monkeypatch.setattr(desktop, "launch_app", launch)
    monkeypatch.setattr(entry, "minimised_windows", lambda: [])
    d = NoWindow()
    plan = ScriptedPlanner(['open app "Quarkle"\n'] * 3, fail=PlannerError("busy") if by == "backup" else None)
    modes.set_consent(Mode.DRIVE, True)
    try:
        res = await Engine(goal="open quarkle", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                           opener=entry.OpenHost(t, None), rebind=lambda: entry._rebind(t, None, Mode.DRIVE, say),
                           forward=lambda: entry._forward_opened(t, say), mode=Mode.DRIVE,
                           instant=instant.match("open quarkle", now=0, memory=instant.Memory())).run()
    finally:
        modes.set_consent(Mode.DRIVE, False)
    assert res.outcome == DONE and len(launched) == 1 and s.asked == [2]
    assert res.line.lower() == "opened quarkle." if comes else "couldn't bring its window" in res.line


def test_a_minimised_window_that_wont_show_is_opened_instead(monkeypatch):
    class P(Screen):
        def show_window(self, w):
            return False
    monkeypatch.setattr(platform, "get", lambda: P(win(1, "Notes")))
    monkeypatch.setattr(entry, "minimised_windows", lambda: [win(2, "Quarkle", minimized=True)])
    assert entry.OpenHost(SimpleNamespace(), None).use_open("Quarkle") is False
    monkeypatch.setattr(platform, "get", lambda: P(win(2, "Quarkle")))  # on the screen: used as it is, as before
    assert entry.OpenHost(SimpleNamespace(), None).use_open("Quarkle") is True


# -- the Mac ------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def mac(monkeypatch):
    from backend.companion import ax
    from backend.companion.platform.mac import MacPlatform, MacSource

    did = []
    p = MacPlatform.__new__(MacPlatform)
    p.src = MacSource.__new__(MacSource)
    p.on, p.after = set(), ""

    def step(name):
        def go(*a, **k):
            did.append(name)
            if p.after == name:
                p.on.add(2)
            return True
        return go
    monkeypatch.setattr(ax, "unhide", step("unhide"))
    monkeypatch.setattr(ax, "restore_window", step("restore"))
    monkeypatch.setattr(ax, "pick_in_window_menu", step("menu"))
    monkeypatch.setattr(MacPlatform, "show_window", step("show"))
    monkeypatch.setattr(MacPlatform, "windows", lambda self, *a, **k: SimpleNamespace(
        front={}, stack=[win(h, "Quarkle") for h in self.on]))
    monkeypatch.setattr("backend.companion.platform.mac.SPACE_WAIT_S", 0.05)
    return p, did


@pytest.mark.parametrize("after, came, steps", [
    ("show", True, ["unhide", "restore", "show"]), ("menu", True, ["unhide", "restore", "show", "menu"]),
    ("", False, ["unhide", "restore", "show", "menu"])])
def test_the_mac_tries_each_way_and_says_yes_only_once_it_is_on_the_screen(mac, after, came, steps):
    p, did = mac
    p.after = after
    assert p.bring_back(win(2, "Quarkle")) is came and did == steps


def test_only_the_window_list_at_the_end_of_the_menu_bar_is_picked_from():
    from backend.companion.ax import window_item

    menus = [["About Quarkle", "Quarkle"], ["New", "Close"], ["Copy"], ["Minimize", "Zoom", "Quarkle"], ["Quarkle Help"]]
    assert window_item(menus, "Quarkle") == (3, 2)
    assert window_item(menus, "Close") is None and window_item(menus, "") is None
    assert window_item([["Quarkle"], ["Quarkle", "Quarkle"], ["Help"]], "Quarkle") is None  # two: which one isn't known
