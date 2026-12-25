"""Bugs 118, 114 and 113: which window clicks and keys go to. Made-up windows; nothing real is raised or clicked."""

from __future__ import annotations

import ast
import asyncio
import inspect
from pathlib import Path

import pytest

from backend.companion import act, escalate, platform
from backend.companion.autopilot.desktop import driver as dmod
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.platform.base import Held, NoPlatform, Windows
from backend.companion.platform.mac import MacPlatform
from backend.companion.platform.win import WinPlatform
from tests.test_call_end_words import CALL, CHATS, App, press
from tests.test_desktop_driver import Turn, fast  # noqa: F401  (fixture)
from tests.test_many_browser_windows import OTHER, Two, driver as browser_driver
from tests.test_uix_own_browser import WIN

MAIL = {"hwnd": 70, "pid": 700, "app": "Mail", "process": "mail", "title": "Inbox", "rect": [0, 0, 1000, 800]}
THIRD = dict(CALL, hwnd=13, title="Another chat", rect=[50, 50, 400, 400])


class Apps(App):
    """`there`: does the task's window still exist, once it is off the screen (None: it can't be told)."""

    there: object = False
    asked = 0

    def __init__(self):
        super().__init__()
        self.has[13] = [{"kind": "button", "name": "Leave", "rect": [100, 100, 60, 30], "state": []}]
        self.has[70] = []
        self.shown = []

    def window_exists(self, window):
        self.asked += 1
        if isinstance(self.there, Exception):
            raise self.there
        return self.there

    def show_window(self, window):
        self.shown.append(window["hwnd"])
        self.open.sort(key=lambda w: w["hwnd"] != window["hwnd"])
        return True


@pytest.fixture
def app():
    p = Apps()
    prev = platform.install(p)
    yield p
    platform.install(prev)


def drive(window=CALL):
    d = DesktopDriver(Turn(), dict(window), poll=False, watch=False)
    d.drive, d.user_asked = True, True
    return d


# -- 118 ---------------------------------------------------------------------------------------------------------------
async def test_after_the_call_ends_the_chats_behind_it_can_be_used(app):
    """The chats were open before the task began."""
    d = drive()
    assert 12 in d.scope.already_open
    await d.observe()
    app.open = [dict(CHATS)]
    obs = await d.observe()
    assert obs.window_id == "12" and (await d.act(press(d, obs))).ok
    assert [c[0] for c in app.clicks] == [12]


@pytest.mark.parametrize("there", [True, None, OSError("no list")], ids=["minimised or hidden", "can't be told", "fails"])
async def test_a_window_the_user_only_put_away_moves_nothing(app, there):
    app.there = there
    d = drive()
    await d.observe()
    app.open = [dict(CHATS)]
    obs = await d.observe()
    r = await d.act(press(d, obs))
    assert (r.ok, r.reason) == (False, "off_window") and app.clicks == []


async def test_only_the_one_window_is_opened_up(app):
    app.open = [dict(CALL), dict(THIRD), dict(CHATS)]
    d = drive()
    await d.observe()
    app.open = [dict(THIRD), dict(CHATS)]  # the smaller one is the one in front
    obs = await d.observe()
    assert obs.window_id == "13" and d.scope.already_open == {12}
    app.open.reverse()  # the user brings the other one up: never the task's
    assert not d._app_in_front(60)


async def test_with_several_left_and_none_in_front_none_is_opened_up(app):
    app.open = [dict(CALL), dict(THIRD), dict(CHATS)]
    d = drive()
    await d.observe()
    app.open = [dict(MAIL), dict(THIRD), dict(CHATS)]
    await d.observe()
    assert d.scope.already_open == {12, 13}


async def test_it_opens_up_later_when_a_last_dialog_goes(app):
    app.open = [dict(CALL), dict(THIRD), dict(CHATS)]
    d = drive()
    await d.observe()
    rate = dict(CALL, hwnd=14, title="How was the call?", rect=[300, 300, 200, 100])
    app.has[14] = []
    app.open = [rate, dict(THIRD), dict(CHATS)]
    await d.observe()
    assert d.scope.already_open == {12, 13}
    app.open = [dict(CHATS), dict(THIRD)]
    await d.observe()
    assert d.scope.already_open == {13}


async def test_a_task_goes_back_to_a_window_it_worked_in(app):
    """Document2 was made from Document1, and closes again."""
    app.open = [dict(CALL)]
    d = drive()
    await d.observe()
    second = dict(CALL, hwnd=15, title="Document2")
    app.has[15] = []
    app.open = [second, dict(CALL)]
    await d.observe()
    assert d.scope.window["hwnd"] == 15 and 11 in d.scope.already_open
    app.open = [dict(MAIL), dict(CALL), dict(CHATS)]  # not in front, and not the only one
    app.open[2]["rect"] = [0, 0, 300, 300]
    d.scope.already_open.add(12)
    await d.observe()
    assert d.scope.window["hwnd"] == 11 and d.scope.already_open == {12}


async def test_nothing_is_asked_while_the_tasks_window_is_there(app):
    d = drive()
    for _ in range(3):
        await d.observe()
    assert app.asked == 0


async def test_another_window_of_the_users_browser_stays_refused():
    p = Two()
    p.window_exists = lambda w: False
    prev = platform.install(p)
    try:
        d = browser_driver()
        await d.observe()
        p.front = dict(OTHER)
        p.windows = lambda area=None, point=None: Windows(front=dict(OTHER), stack=[dict(OTHER)], popups=[],
                                                          displays=p.displays())
        await d.observe()
        assert OTHER["hwnd"] in d.scope.already_open
    finally:
        platform.install(prev)


class Infos:
    def __init__(self, infos):
        self.infos = infos

    def window_infos(self, on_screen_only=True):
        assert on_screen_only is False
        return self.infos


@pytest.mark.parametrize("infos,there", [
    ([{"kCGWindowNumber": 11, "kCGWindowOwnerPID": 60}], True), ([{"kCGWindowNumber": 12, "kCGWindowOwnerPID": 60}], False),
    ([{"kCGWindowNumber": 11, "kCGWindowOwnerPID": 61}], False), ([], None)],
    ids=["there", "gone", "the number is another app's now", "no list"])
def test_mac_asks_the_full_list(infos, there):
    p = MacPlatform.__new__(MacPlatform)
    p.src = Infos(infos)
    assert p.window_exists(CALL) is there and p.window_exists({}) is None


def test_windows_asks_about_the_one_window():
    p = WinPlatform.__new__(WinPlatform)
    p.src = type("S", (), {"window_exists": lambda self, h: h == 11})()
    assert p.window_exists(CALL) is True and p.window_exists(CHATS) is False and p.window_exists({}) is None
    p.src = None
    assert p.window_exists(CALL) is None


# -- 114 ---------------------------------------------------------------------------------------------------------------
def raised(app, d):
    app.shown.clear()
    d._front_is_this_app(60)
    return bool(app.shown)


async def card(answer=None):
    cid, _ = act.CONFIRMS.open()
    if answer:
        act.CONFIRMS.answer(cid, answer)
    act.CONFIRMS.close(cid)


def front(app, w):
    app.open = [dict(w)] + [x for x in app.open if x["hwnd"] != w["hwnd"]]


@pytest.fixture
def task(app):
    d = drive()
    d.signals.watching = True
    return d


async def _clicked_away(app, d):
    """Within a second of the answer: the watch still holds, so nothing pauses."""
    front(app, MAIL)
    d.signals.on_event({"kind": "click", "x": 900, "y": 20})
    assert not d.pause_requested()


@pytest.mark.parametrize("answer", ["confirm", "cancel"])
async def test_an_answer_given_last_means_go_on(app, task, answer):
    await task.observe()
    front(app, MAIL)  # went to Mail, then answered the card from there
    await card(answer)
    assert raised(app, task)


async def test_a_window_the_user_goes_to_after_the_answer_is_left_there(app, task):
    await task.observe()
    await card("confirm")
    await _clicked_away(app, task)
    assert not raised(app, task) and app.open[0]["hwnd"] == 70
    r = await task.act(press(task, await task.observe()))
    assert (r.ok, r.reason) == (False, "off_window") and app.clicks == [] and app.shown == []


async def test_a_step_that_needs_no_window_settles_nothing(app, task):
    await task.observe()
    await card("confirm")
    await _clicked_away(app, task)
    assert (await task.act(Command(CommandKind.WAIT_FOR, text="Leave"))).ok
    assert not raised(app, task)


async def test_a_window_that_comes_up_by_itself_after_the_answer_is_got_past(app, task):
    await task.observe()
    await card("confirm")
    front(app, MAIL)
    assert raised(app, task)
    front(app, MAIL)
    task.signals.watching = False  # nobody can say whose doing it was
    assert not raised(app, task)


async def test_a_card_with_no_answer_leaves_the_user_where_they_went(app, task):
    await task.observe()
    front(app, MAIL)
    await card()
    assert not raised(app, task)
    await task.observe()  # a look doesn't make it the task's again
    assert not raised(app, task)


async def test_a_window_in_front_before_the_card_is_no_move(app, task):
    front(app, MAIL)  # Background: the user works in Mail all along
    await task.observe()
    await card()
    assert raised(app, task)


async def test_oculiz_own_window_is_never_the_users_move(app, task):
    await task.observe()
    front(app, dict(MAIL, app="Oculiz", process="oculiz"))
    await card()
    assert raised(app, task)


async def test_an_answer_typed_in_the_card_counts_for_the_window_behind_it(app, task):
    """The card has the keyboard while the user types; Mail has it again after, and the Enter is seen late."""
    await task.observe()
    front(app, MAIL)
    front(app, dict(MAIL, hwnd=99, app="Oculiz", process="oculiz"))
    await card("confirm")
    app.open.pop(0)
    task.signals.on_event({"kind": "key_pressed"})
    assert app.open[0]["hwnd"] == 70 and raised(app, task)


@pytest.mark.parametrize("then", ["carry on", "a step"])
async def test_it_is_over_once_the_user_says_go_on_or_a_step_is_done(app, task, then):
    await task.observe()
    await card("confirm")
    await _clicked_away(app, task)
    assert not raised(app, task)
    if then == "carry on":
        task.carry_on()
    else:
        front(app, CALL)
        assert (await task.act(press(task, await task.observe()))).ok
        app.open = [dict(CALL), dict(CHATS)]
        front(app, MAIL)
    assert raised(app, task)


async def test_the_browsers_key_press_obeys_it_too():
    p = Two()
    prev = platform.install(p)
    try:
        for click, shown in ((True, []), (False, [WIN["hwnd"]])):
            d = browser_driver()
            p.front = dict(WIN)
            await d.observe()
            await card("confirm")
            p.shown.clear()
            p.front = dict(MAIL)
            if click:
                d.signals.on_event({"kind": "key_pressed"})
            assert bool(await d._raise_once()) is bool(shown) and p.shown == shown
            act.CONFIRMS._last_closed = float("-inf")
    finally:
        platform.install(prev)


async def test_a_driver_that_is_gone_is_told_nothing(app):
    import gc

    d = drive()
    n = len(act.CONFIRMS._on_end)
    d.signals.close()
    del d
    gc.collect()
    await card("confirm")
    assert len(act.CONFIRMS._on_end) < n


# -- 113 ---------------------------------------------------------------------------------------------------------------
async def test_the_cursor_is_put_in_its_box_before_a_second_click():
    """P.focus_at never existed, and the error was swallowed: the box was only clicked again."""
    name, phone = {"kind": "edit", "rect": [10, 10, 200, 20]}, {"kind": "edit", "rect": [10, 50, 200, 20]}

    class P(NoPlatform):
        at, did = name, []

        def focused(self):
            return dict(self.at)

        def hold_at(self, x, y):
            return Held(dict(phone), "phone") if y > 40 else None

        def act_on(self, held, focus_only=False, menu=False):
            assert focus_only  # the cursor only: never a press
            self.did.append(held.ref)
            self.at = phone
            return "focus"

    d = DesktopDriver.__new__(DesktopDriver)
    d._sleep = lambda s: asyncio.sleep(0)

    async def click():
        pytest.fail("clicked again")
    p = P()
    got = await d._cursor_reaches(p, phone["rect"], 50, 60, click, wait_s=0)
    assert got["rect"] == phone["rect"] and p.did == ["phone"]


def _has(cls) -> set:
    """Everything a platform (or its source) has: its own names, and what it sets on itself."""
    names = set(dir(cls))
    for x in ast.walk(ast.parse(inspect.getsource(cls))):
        if isinstance(x, ast.Attribute) and isinstance(x.ctx, ast.Store) and ast.unparse(x.value) == "self":
            names.add(x.attr)
    return names


def _asked_of_a_platform(tree) -> list:
    """(name, line) for each function called on the platform: `platform.get().x`, `get().x` where get is the
    platform's, and `P.x` where P is that or a parameter. `getattr(P, "x", None)` is how to ask for one that only one
    platform has."""
    got_by = {"platform.get()"}
    others = set()  # names that are something else in this file
    for x in ast.walk(tree):
        if isinstance(x, ast.ImportFrom):
            for a in x.names:
                if a.name == "get" and (x.module or "").split(".")[-1] == "platform":
                    got_by.add(f"{a.asname or a.name}()")
                elif a.name == "platform" and a.asname:
                    got_by.add(f"{a.asname}.get()")
                elif a.asname == "P":
                    others.add("P")
    names = {"P"}
    for x in ast.walk(tree):
        if isinstance(x, ast.Assign):
            to = {t.id for t in x.targets if isinstance(t, ast.Name)}
            if ast.unparse(x.value) in got_by or "platform)()" in ast.unparse(x.value):  # (get or _platform)()
                names |= to
            else:
                others |= to
    names -= others
    return [(x.attr, x.lineno) for x in ast.walk(tree) if isinstance(x, ast.Attribute)
            and (isinstance(x.value, ast.Name) and x.value.id in names or ast.unparse(x.value) in got_by)]


def test_every_function_asked_of_a_platform_exists_on_both():
    root = Path(platform.__file__).resolve().parents[2]
    have, seen, missing = {c.__name__: _has(c) for c in (MacPlatform, WinPlatform)}, 0, []
    for f in sorted(root.rglob("*.py")):
        for name, line in _asked_of_a_platform(ast.parse(f.read_text(encoding="utf-8"))):
            seen += 1
            missing += [f"{f.relative_to(root)}:{line} {name}: not in {c}" for c, names in have.items() if name not in names]
    assert not missing, "\n".join(missing)
    assert seen > 150  # it still finds the calls


def test_the_check_finds_a_name_that_isnt_there():
    calls = _asked_of_a_platform(ast.parse("from . import platform\nP = platform.get()\nP.focus_at(1, 2)\n"
                                           "platform.get().windows()\n"))
    assert calls == [("focus_at", 3), ("windows", 4)] and "focus_at" not in _has(MacPlatform)


@pytest.mark.parametrize("cls,src", [("mac", "MacSource"), ("win", "WinSource")])
def test_every_function_a_platform_asks_of_its_source_exists(cls, src):
    import importlib

    mod = importlib.import_module(f"backend.companion.platform.{cls}")
    plat = MacPlatform if cls == "mac" else WinPlatform
    used = {x.attr for x in ast.walk(ast.parse(inspect.getsource(plat)))
            if isinstance(x, ast.Attribute) and ast.unparse(x.value) == "self.src"}
    assert used and not used - _has(getattr(mod, src))
