"""Bug 148 (live, 25 Dec, eng-80224fd72b and eng-4b30d3bdff): "New Chat" opened a panel in a window of its own, the task
stopped, and after "continue" every type into that panel was refused (off_window): the new turn's driver took it for a
window the user already had open. A carried-on task keeps the windows its app opened for it; the user's own stay
refused. Fakes only, made-up names."""

from __future__ import annotations

import copy

import pytest

from backend.companion import platform
from backend.companion.autopilot import errors
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine import entry
from backend.companion.platform.base import Monitor, NoPlatform, Windows
from backend.companion.tasks import TaskRecord
from tests.test_desktop_driver import Turn, fast  # noqa: F401  (fixture)

APP = {"pid": 60, "app": "Quarkle", "process": "quarkle", "bundle_id": "com.example.quarkle"}
MAIN = {**APP, "hwnd": 11, "title": "Quarkle", "rect": [0, 0, 1000, 800]}
PANEL = {**APP, "hwnd": 12, "title": "Quarkle", "rect": [200, 100, 400, 500]}
USERS = {**APP, "hwnd": 13, "title": "Quarkle", "rect": [300, 100, 420, 480]}
BOX = {"kind": "edit", "name": "Name or number", "rect": [220, 140, 300, 30], "state": ["focused"], "value": ""}


class Desk(NoPlatform):
    """The first window of `open` is in front. Raising the main one leaves a panel over it, as live."""

    name = "fake"

    def __init__(self, *windows):
        self.open, self.typed, self.box = [dict(w) for w in windows], [], dict(BOX)

    def displays(self):
        return [Monitor(0, 0, 0, 1920, 1080, 1.0, True)]

    def windows(self, area=None, point=None):
        return Windows(front=dict(self.open[0]), stack=[dict(w) for w in self.open], popups=[],
                       displays=self.displays(), under=dict(self.open[0]))

    def snapshot(self, window, area, timeout=0.9, keep_unnamed=False):
        return [copy.deepcopy(self.box)]  # live: the panel's controls were read when the main window was asked for

    def element_at(self, x, y, *a, **k):
        return dict(self.box, pid=60)

    def focused(self):
        return dict(self.box, pid=60)

    def cursor(self):
        return (5, 5)

    def show_window(self, window):
        return True

    def perform(self, element, action, value=None):
        self.typed.append((self.open[0]["hwnd"], value))
        self.box["value"] = value or ""
        return True

    def input(self, kind, **a):
        return True


@pytest.fixture
def desk():
    p = Desk(MAIN)
    prev = platform.install(p)
    yield p
    platform.install(prev)


def turn_of(task):
    t = Turn()
    t.task = task
    return t


def a_task():
    return TaskRecord("message someone", "drive")


async def stopped_run(task, desk, *then):
    """A turn of the task that acted once; `then` is what is open when it stops."""
    t = turn_of(task)
    d = await entry._front_driver(t)
    desk.open = [dict(w) for w in then]
    entry.remember_task_window(t, d, acted=1)
    await d.close()


async def types(task, name="Zubinder"):
    """The next turn of the task: a bare type, as in the live run."""
    d = await entry._front_driver(turn_of(task))
    try:
        d.user_asked = True
        obs = await d.observe()
        assert [c.name for c in obs.controls][:1] == [BOX["name"]]
        return d, await d.act(Command(CommandKind.TYPE, ref=obs.controls[0].ref, text=name))
    finally:
        await d.close()


async def test_a_panel_the_task_opened_is_typed_into_after_continue(desk):
    task = a_task()
    await stopped_run(task, desk, PANEL, MAIN)
    d, res = await types(task)
    assert d.scope.window["hwnd"] == 11 and res.ok and desk.typed == [(12, "Zubinder")]


async def test_the_panels_controls_are_listed_once_as_the_panels(desk):
    """Listed as the main window's too, the type was refused as "something popped up"."""
    task = a_task()
    await stopped_run(task, desk, PANEL, MAIN)
    d = await entry._front_driver(turn_of(task))
    obs = await d.observe()
    assert [c.name for c in obs.controls] == [BOX["name"]] and [r["in_window"] for r in d._raw.values()] == [12]
    await d.close()


async def test_and_after_a_second_continue(desk):
    task = a_task()
    await stopped_run(task, desk, PANEL, MAIN)
    await stopped_run(task, desk, PANEL, MAIN)
    _d, res = await types(task)
    assert res.ok and desk.typed == [(12, "Zubinder")]


async def test_a_window_the_user_had_open_stays_refused(desk):
    desk.open = [dict(MAIN), dict(USERS)]
    task = a_task()
    await stopped_run(task, desk, USERS, MAIN)
    _d, res = await types(task)
    assert res.reason == errors.OFF_WINDOW and desk.typed == []


async def test_a_window_opened_after_the_task_stopped_stays_refused(desk):
    task = a_task()
    await stopped_run(task, desk, PANEL, MAIN)
    desk.open = [dict(USERS), dict(MAIN)]
    _d, res = await types(task)
    assert res.reason == errors.OFF_WINDOW and desk.typed == []


async def test_another_task_doesnt_get_the_panel(desk):
    await stopped_run(a_task(), desk, PANEL, MAIN)
    other = a_task()
    other.work_window = dict(MAIN)
    _d, res = await types(other)
    assert res.reason == errors.OFF_WINDOW and desk.typed == []


async def test_the_same_number_in_another_app_is_another_window(desk):
    task = a_task()
    await stopped_run(task, desk, PANEL, MAIN)
    assert task.opened_windows == {(60, 12)}
    task.opened_windows = {(61, 12)}
    _d, res = await types(task)
    assert res.reason == errors.OFF_WINDOW and desk.typed == []


async def test_they_are_kept_in_memory_only(desk):
    task = a_task()
    await stopped_run(task, desk, PANEL, MAIN)
    assert task.opened_windows == {(60, 12)} and "opened_windows" not in str(task.to_dict())
