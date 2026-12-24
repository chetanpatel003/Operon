"""Bug 8 (live, 23 Dec, eng-eec129307c): a call window floated over Chrome; every click and key was refused off_window
for 96 s, and neither the planner nor the user was told which window was in the way. Fakes only."""

from __future__ import annotations

import pytest

from backend.companion import escalate
from backend.companion.autopilot import errors
from backend.companion.autopilot.types import ActResult, Command, CommandKind
from backend.companion.engine import loop
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform.shared import cover_of
from tests.engine_fakes import DirectActor, RecHost, mail_driver
from tests.test_desktop_driver import World, fast, installed, load, make  # noqa: F401  (fixtures)
from tests.test_engine_t1 import allow
from tests.ui_driver_contract import named

CALL = 9001
LINE = 'A window of Quarkle ("Call with Asha") floats above'


def put_over(w, rect=None, pid=777, app="Quarkle", title="Call with Asha", floating=True):
    """A window of another app over the task's, in the system's own window list."""
    r = rect or w.window["rect"]
    if w.backend == "mac":
        w.src.front_infos = [w.src.info(app, pid, CALL, r, title, layer=3 if floating else 0)]
    else:
        w.snap["above"] = [{"app": app, "process": app + ".exe", "pid": pid, "hwnd": CALL, "rect": r, "title": title,
                            "floating": floating}]


def shows(w, monkeypatch):
    """Every time the task's window is brought forward (it never gets past what is over it)."""
    calls = []
    monkeypatch.setattr(w.p, "show_window", lambda win: calls.append(win["hwnd"]) or True)
    return calls


# -- the platform's answer ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("backend,scale", [("mac", 2.0), ("win", 1.0), ("win", 1.5)])
def test_the_window_over_a_point_is_named_with_its_level(installed, backend, scale):  # noqa: F811
    w = installed(World(load("finder"), backend, scale))
    x, y, ww, h = w.window["rect"]
    assert w.p.covering(w.window, (x + 50, y + 50)) is None
    put_over(w, [x + 40, y + 40, 200, 100])
    got = w.p.covering(w.window, (x + 50, y + 50))
    assert (got["app"].lower(), got["title"], got["floating"], got["hwnd"]) == ("quarkle", "Call with Asha", True, CALL)
    assert got["level"] > 0 and got["pid"] == 777
    assert w.p.covering(w.window, (x + 20, y + 20)) is None  # beside it
    assert w.p.covering(w.window, (x - 500, y - 500)) is None  # not in the task's window at all


@pytest.mark.parametrize("backend", ["mac", "win"])
def test_the_apps_own_dialog_is_not_another_apps_window(installed, backend):  # noqa: F811
    w = installed(World(load("finder"), backend, 1.0))
    x, y, *_ = w.window["rect"]
    put_over(w, pid=w.window["pid"], app=w.window["app"], title="Save changes?")
    assert w.p.covering(w.window) is None and w.p.covering(w.window, (x + 50, y + 50)) is None


TASK = {"hwnd": 1, "pid": 10, "rect": [0, 0, 1000, 1000]}


def win(hwnd, rect, pid=20, **k):
    return {"hwnd": hwnd, "pid": pid, "app": f"App{hwnd}", "title": f"App{hwnd}", "rect": rect, **k}


def test_which_window_it_is():
    small, big = win(2, [0, 0, 100, 100]), win(3, [0, 0, 900, 900])
    assert cover_of([small, big], TASK, TASK)["hwnd"] == 3  # over most of it
    assert cover_of([small], TASK, TASK) is None  # a corner isn't what covers it
    assert cover_of([small, big], TASK, TASK, (50, 50))["hwnd"] == 2  # at a point: the top one there
    assert cover_of([big, small], small, TASK)["hwnd"] == 2  # the one in front has the keyboard
    beside = win(4, [2000, 0, 10, 10])
    assert cover_of([], beside, TASK)["app"] == "App4" and cover_of([], beside, TASK)["title"] == ""
    assert cover_of([win(5, [0, 0, 900, 900], pid=10), big], TASK, TASK, (50, 50)) is None  # its own dialog is on top


# -- the driver ------------------------------------------------------------------------------------------------------------
async def test_a_click_under_a_floating_window_says_which(installed, monkeypatch):  # noqa: F811
    w = installed(World(load("finder"), "mac", 1.0))
    d = make(w)
    d.drive = True
    ref = named(await d.observe(), "Next").ref
    put_over(w)
    shows(w, monkeypatch)
    monkeypatch.setattr(w.p, "element_at", lambda *a, **k: {"kind": "button", "name": "Leave", "pid": 777,
                                                             "rect": w.window["rect"]})
    r = await d.act(Command(CommandKind.CLICK, ref=ref))
    assert not r.ok and r.reason == errors.OFF_WINDOW and d.covered["title"] == "Call with Asha"
    assert not [s for s in w.shell.sent if s["kind"] == "click"]
    x, y, *_ = w.window["rect"]
    r = await d.act(Command(CommandKind.CLICK_AT, x=x + 60, y=y + 60, text="Next"))
    assert r.reason == errors.OFF_WINDOW and d.covered["app"] == "Quarkle"
    await d.close()


@pytest.mark.parametrize("floating,tries", [(True, 1), (False, 3)])
async def test_a_key_names_the_window_and_a_floating_one_is_tried_once(installed, monkeypatch, floating, tries):  # noqa: F811
    w = installed(World(load("finder"), "win", 1.0))
    d = make(w)
    put_over(w, floating=floating)
    w.snap["window"] = {"app": "Quarkle", "process": "Quarkle.exe", "pid": 777, "hwnd": CALL, "rect": w.window["rect"],
                        "title": "Call with Asha"}
    calls = shows(w, monkeypatch)
    for _ in range(3):
        r = await d.act(Command(CommandKind.KEY, key="Enter"))
        assert r.reason == errors.OFF_WINDOW and d.covered["app"] == "Quarkle" and d.covered["floating"] is floating
    assert len(calls) == tries  # a floating window can't be put behind: no more waiting on it
    w.snap["window"], w.snap["above"] = dict(w.window), []
    r = await d.act(Command(CommandKind.KEY, key="Enter"))
    assert r.reason != errors.OFF_WINDOW and d.covered is None
    await d.close()


async def test_a_browser_that_cannot_come_forward_says_what_is_over_it():
    from backend.companion import platform
    from tests.test_many_browser_windows import OTHER, Two, driver
    from tests.test_uix_own_browser import WIN

    p = Two()
    p.stuck, p.front, p.page = True, dict(OTHER, pid=98, app="Quarkle"), None  # another app's; the page can't be read
    p.covering = lambda window, point=None: cover_of([dict(p.front, floating=True, level=3)], p.front, window, point)
    prev = platform.install(p)
    try:
        d = driver()
        await d.observe()
        assert d.blank["why"] == "not_front" and d.covered["app"] == "Quarkle"
        for _ in range(3):
            r = await d.act(Command(CommandKind.KEY, key="Enter"))
            assert r.reason == errors.OFF_WINDOW and d.covered["app"] == "Quarkle"
        assert p.shown == [WIN["hwnd"]]  # one try
        p.front, p.page = dict(WIN), {"url": "https://a.example/", "web_rect": [0, 0, 900, 900]}
        await d.observe()
        assert d.covered is None
        await d.close()
    finally:
        platform.install(prev)


def test_a_window_that_was_got_past_is_tried_again(installed, monkeypatch):  # noqa: F811
    w = installed(World(load("finder"), "mac", 1.0))
    d = make(w)
    put_over(w)
    calls = shows(w, monkeypatch)
    for there in (False, False, True, False):
        assert escalate.bring_forward(w.p, d.scope, lambda t=there: t) is there
    assert len(calls) == 2  # the second and third only checked; a yes forgets it


# -- the engine ------------------------------------------------------------------------------------------------------------
COVER = {"app": "Quarkle", "title": 'Call "with"\nAsha', "level": 3, "floating": True, "hwnd": CALL, "pid": 777,
         "rect": [0, 0, 9, 9]}


def engine(monkeypatch, replies, refuse, cover=COVER, blank=False):
    allow(Mode.DRIVE)
    d = mail_driver()
    real, look = d.act, d.observe
    d.sent = []

    async def act(cmd):
        d.sent.append(cmd.kind.value)
        d.covered = dict(cover) if cover and refuse(len(d.sent)) else None
        return ActResult(ok=False, reason=errors.OFF_WINDOW, ms=1) if refuse(len(d.sent)) else await real(cmd)

    async def observe(*a, **k):
        obs = await look(*a, **k)
        if blank:
            d.blank, d.covered = {"why": "not_front", "full_screen": False}, dict(cover)
            obs = type(obs)(lane=obs.lane, controls=(), window_id=obs.window_id, ts=obs.ts)
        return obs
    monkeypatch.setattr(d, "act", act)
    monkeypatch.setattr(d, "observe", observe)
    return Engine(goal="open the first one", driver=d, planner=ScriptedPlanner(replies), host=RecHost(),
                  actor=DirectActor(d), mode=Mode.DRIVE), d


async def test_the_planner_is_told_and_the_second_refusal_tells_the_user(monkeypatch):
    e, d = engine(monkeypatch, ["click @1\n", "click @2\n", "click @1\n"], lambda n: True)
    res = await e.run()
    told = e.planner.requests[1].history
    assert "A window of Quarkle (\"Call 'with' Asha\") floats above" in told and "move it, close it, or ask the user" in told
    assert len(d.sent) == 2 and res.outcome == FAILED
    assert res.line.startswith("Quarkle's window is in front of ") and res.line.endswith("then say continue.")
    ev = [r for r in e.trace.records if r["event"] == "covered"]
    assert ev and not any("Asha" in str(r) for r in e.trace.records)  # never the title


async def test_getting_past_it_starts_over(monkeypatch):
    e, d = engine(monkeypatch, ["click @1\n", 'type @2 "hi"\n', "click @1\n", 'done "ok"\n'], lambda n: n in (1, 3))
    res = await e.run()
    assert len(d.sent) == 3 and res.outcome == DONE


async def test_a_look_at_a_covered_window_tells_the_planner_before_it_ends(monkeypatch):
    e, _ = engine(monkeypatch, ['step "Look"\n'] * 4, lambda n: True, blank=True)
    res = await e.run()
    assert "Quarkle" in e.planner.requests[0].history and len(e.planner.requests) == 1
    assert res.outcome == FAILED and "Quarkle's window is in front of" in res.line


async def test_with_nothing_in_the_way_the_line_is_as_before(monkeypatch):
    e, _ = engine(monkeypatch, ["click @1\n", 'done "ok"\n'], lambda n: n == 1, cover=None)
    await e.run()
    assert "outside the window you are working in" in e.planner.requests[1].history
