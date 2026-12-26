"""Bug 160 (live, 25 Dec, eng-d2ef920b87): Oculiz clicked "Start screen sharing", the app's own sheet came up, and its
"Share now" was refused three times: a sheet our own click opened counted as one nobody expected. A sheet that comes up
because of the task's own step is the task's; every other one, and every private place in ours, is still the user's."""

from __future__ import annotations

import pytest

from backend.companion import escalate
from backend.companion.autopilot import errors
from backend.companion.autopilot.types import Command, CommandKind
from tests.test_desktop_driver import World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.ui_driver_contract import named


def item(w, kind, name, dx, dy, **more):
    x, y = w.window["rect"][:2]
    return {"kind": kind, "name": name, "rect": [x + 20 + dx, y + 40 + dy, 80, 24], "enabled": True, **more}


def sheet(w, *extra, how="sheet"):
    return [item(w, "button", "Next", 0, 90), item(w, "tab", "Whole Screen", 0, 0, dialog=how),
            item(w, "button", "Cancel", 90, 90, dialog=how), item(w, "button", "Share now", 180, 90, dialog=how), *extra]


@pytest.fixture
def world(installed, monkeypatch):  # noqa: F811
    w = installed(World(load("finder"), "mac", 2.0))
    w.showing = list(w.before)

    def show(controls):
        w.showing = list(controls)
        w._set(w.showing)

    def at(x, y, full=False):  # what is at a point is read alone: nothing says it is in a sheet
        for c in w.showing:
            l, t, ww, h = c["rect"]
            if l <= x <= l + ww and t <= y <= t + h:
                return {**{k: v for k, v in c.items() if k != "dialog"}, "pid": w.window.get("pid")}
        return None

    w.show = show
    w.opens = None  # what a click on Next brings up
    w.clicked = lambda x, y: show(w.opens) if w.opens and (at(x, y) or {}).get("name") == "Next" else None
    show([item(w, "button", "Next", 0, 90), item(w, "edit", "Name", 0, 0, value="")])
    monkeypatch.setattr(w.p, "element_at", at, raising=False)
    monkeypatch.setattr(escalate, "bring_on_top", lambda *a, **k: True)
    d = make(w)
    d.drive = True
    return w, d


async def click(d, name):
    c = named(await d.observe(), name)
    return await d.act(Command(CommandKind.CLICK, ref=c.ref))


async def click_at(d, name):
    c = named(await d.observe(), name)
    x, y, w, h = d._raw[c.ref]["rect"]
    return await d.act(Command(CommandKind.CLICK_AT, x=x + w / 2, y=y + h / 2, text=name))


@pytest.mark.parametrize("press", [click, click_at])
async def test_the_sheet_our_click_opened_can_be_used(world, press):
    w, d = world
    w.opens = sheet(w)
    try:
        assert (await click(d, "Next")).ok
        r = await press(d, "Share now")
        assert r.ok, r.reason
    finally:
        await d.close()


async def ours_a_minute_later(w, d):
    now = [1000.0]
    d.signals._clock = lambda: now[0]
    w.opens = sheet(w)
    await click(d, "Next")
    await d.observe()
    now[0] += 60


@pytest.mark.parametrize("kind", ["listitem", "image", "text"])
async def test_a_row_that_shows_late_in_our_sheet_is_ours_too(world, kind):
    w, d = world
    try:
        await ours_a_minute_later(w, d)
        w.show(sheet(w, item(w, kind, "Screen 1", 90, 0, dialog="sheet")))
        assert (await click(d, "Screen 1")).ok
        assert (await click(d, "Share now")).ok
    finally:
        await d.close()


async def test_a_button_of_ours_that_becomes_enabled_late_is_still_ours(world):
    w, d = world
    try:
        await ours_a_minute_later(w, d)
        w.show([dict(c, enabled=False) if c["name"] == "Share now" else c for c in sheet(w)])
        assert (await click(d, "Share now")).reason == errors.CONTROL_DISABLED
        w.show(sheet(w))
        assert (await click(d, "Share now")).ok
    finally:
        await d.close()


@pytest.mark.parametrize("name", ["Erase", "Cancel"])  # a button ours hasn't, and a second one of a name ours has
@pytest.mark.parametrize("press", [click, click_at])
async def test_a_second_sheet_over_ours_later_is_the_users(world, press, name):
    w, d = world
    try:
        await ours_a_minute_later(w, d)
        w.show(sheet(w, item(w, "text", "Erase this disk?", 0, 30, dialog="sheet"),
                     item(w, "button", name, 180, 30, dialog="sheet")))
        await d.observe()
        await d.observe()  # still the user's on the next looks
        r = await press(d, "Share now")
        assert not r.ok and r.reason == errors.SENSITIVE_REGION and d.whose == "dialog"
    finally:
        await d.close()


@pytest.mark.parametrize("press", [click, click_at])
async def test_a_sheet_that_was_there_before_is_the_users(world, press):
    w, d = world
    w.show(sheet(w))
    try:
        r = await press(d, "Share now")
        assert not r.ok and r.reason == errors.SENSITIVE_REGION
        r = await press(d, "Share now")  # a refused step opened nothing
        assert not r.ok and r.reason == errors.SENSITIVE_REGION
    finally:
        await d.close()


async def test_a_sheet_that_came_by_itself_is_the_users(world):
    w, d = world
    now = [1000.0]
    d.signals._clock = lambda: now[0]
    try:
        await click(d, "Next")
        await d.observe()
        now[0] += 60
        w.show(sheet(w))
        r = await click(d, "Share now")
        assert not r.ok and r.reason == errors.SENSITIVE_REGION
    finally:
        await d.close()


async def test_a_sheet_the_user_opened_after_our_step_is_theirs(world):
    w, d = world
    try:
        await click(d, "Next")
        d.signals.user_at["click"] = d.signals._clock() + 0.01
        w.show(sheet(w))
        r = await click(d, "Share now")
        assert not r.ok and r.reason == errors.SENSITIVE_REGION
    finally:
        await d.close()


async def test_another_sheet_in_place_of_ours_is_the_users(world):
    w, d = world
    now = [1000.0]
    d.signals._clock = lambda: now[0]
    w.opens = sheet(w)
    try:
        await click(d, "Next")
        await d.observe()
        now[0] += 60
        w.show([item(w, "button", "Cancel", 90, 90, dialog="sheet"), item(w, "button", "Erase", 180, 90, dialog="sheet")])
        r = await click(d, "Erase")
        assert not r.ok and r.reason == errors.SENSITIVE_REGION
    finally:
        await d.close()


PRIVATE = {
    "alert": lambda w: sheet(w, how="alert"),
    "sign_in": lambda w: sheet(w, item(w, "text", "Sign in", 0, 30, dialog="sheet"),
                               item(w, "edit", "Password", 0, 60, dialog="sheet", password=True)),
    "code": lambda w: sheet(w, item(w, "text", "Enter the verification code", 0, 30, dialog="sheet"),
                            item(w, "edit", "Code", 0, 60, dialog="sheet")),
    "payment": lambda w: sheet(w, item(w, "text", "Payment", 0, 30, dialog="sheet"),
                               item(w, "edit", "Card number", 0, 60, dialog="sheet")),
    "captcha": lambda w: sheet(w, item(w, "checkbox", "I'm not a robot", 0, 30, dialog="sheet")),
}


@pytest.mark.parametrize("what", list(PRIVATE))
async def test_private_places_stay_the_users_even_in_our_own_sheet(world, what):
    w, d = world
    w.opens = PRIVATE[what](w)
    try:
        await click(d, "Next")
        r = await click(d, "Share now")
        assert not r.ok and r.reason == errors.SENSITIVE_REGION
        assert d.whose == ("dialog" if what == "alert" else what)
    finally:
        await d.close()


async def test_the_planner_is_told_whose_step_it_is_and_what_is_there():
    from backend.companion.engine import refused
    from backend.companion.sensitive import LINES

    notes = {k: refused.users_own(k) for k in LINES}
    assert len(set(notes.values())) == len(LINES)
    assert all("yours" in n and "another way" in n for n in notes.values())
    assert errors.SENSITIVE_REGION in refused.SAME_AGAIN


async def test_the_engine_passes_that_on_and_doesnt_send_the_planner_round_it():
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.autopilot.types import ActResult
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost

    d = FakeDriver([Screen("a", [FakeControl("button", "Share now")])])
    d.results, d.whose = [ActResult(False, reason=errors.SENSITIVE_REGION)], "sign_in"
    plan = ScriptedPlanner(['click @1 "Share now"\n', 'done "It needs you."\n'])
    modes.set_consent(modes.Mode.DRIVE, True)
    try:
        await Engine(goal="share this", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                     mode=modes.Mode.DRIVE).run()
    finally:
        modes.set_consent(modes.Mode.DRIVE, False)
    told = str(plan.requests[1].history)
    assert "sign-in" in told and "yours" in told and "do it another way" not in told
