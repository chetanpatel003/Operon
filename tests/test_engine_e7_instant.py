"""E7: instant commands (Chetan, 16 Dec 2026: an exception to "the model decides", for the engine only). A small
grammar matched before any model call; a match is ordinary commands through safety, the mode, act() and the gate.
Fakes only: no model, no network."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind, Lane
from backend.companion.engine import instant, modes
from backend.companion.engine.instant import Memory, match
from backend.companion.engine.loop import DONE, PLANNED, REFUSED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost


def acting(mode=Mode.DRIVE):
    modes.set_consent(mode, True)
    modes.set_mode(mode)


def kinds(inst):
    return [(c.kind.value, c.key or c.direction or c.app) for c in inst.commands]


# -- the grammar --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words,want", [
    ("scroll down", [("scroll", "down")]),
    ("Scroll up 3", [("scroll", "up")] * 3),
    ("scroll down three times", [("scroll", "down")] * 3),
    ("please scroll down", [("scroll", "down")]),
    ("can you scroll up please", [("scroll", "up")]),
    ("hey Oculiz, scroll down", [("scroll", "down")]),
    ("page down", [("key", "PageDown")]),
    ("scroll up 2 pages", [("key", "PageUp")] * 2),
    ("scroll down a page", [("key", "PageDown")]),
    ("half a page", [("scroll", "down")]),
    ("next tab", [("key", "ctrl+tab")]),
    ("previous tab", [("key", "ctrl+shift+tab")]),
    ("go to the next tab", [("key", "ctrl+tab")]),
    ("find", [("key", "cmd+f")]),
    ("go back", [("back", "")]),
    ("go forward", [("key", "cmd+]")]),
    ("reload", [("key", "cmd+r")]),
    ("refresh the page", [("key", "cmd+r")]),
    ("new tab", [("key", "cmd+t")]),
    ("open a new tab", [("key", "cmd+t")]),
    ("undo", [("key", "cmd+z")]),
    ("undo that", [("key", "cmd+z")]),
    ("press enter", [("key", "Enter")]),
    ("press cmd+t", [("key", "cmd+t")]),
    ("press command shift t", [("key", "cmd+shift+t")]),  # bug 106: any shortcut
    ("press control tab", [("key", "ctrl+tab")]),
    ("press k", [("key", "k")]),
    ("press page down", [("key", "PageDown")]),
    ("open Notes", [("open_app", "Notes")]),
    ("launch Spotify", [("open_app", "Spotify")]),
])
def test_phrases_to_commands(words, want):
    got = match(words, now=0, memory=Memory())
    if not want:
        assert got is None
    else:
        assert got is not None and kinds(got) == want


@pytest.mark.parametrize("words,kind,text", [("type hello world", "type", "hello world"),
                                             ('type "Dear Sam"', "type", "Dear Sam"),
                                             ("click", "click", ""), ("click here", "click", ""),
                                             ("click that", "click", "")])
def test_type_and_click_are_bound_to_the_look(words, kind, text):
    got = match(words, now=0, memory=Memory())
    assert got.kind == kind and got.text == text and got.commands == ()


@pytest.mark.parametrize("words", [
    "type a reply to Anna",  # G1: sites below. ("scroll down to the bottom" is the page's End now: a browser only)
    "type hello, world", "scroll down!", "next tab then reload", "open Notes with my list", "press enter after typing",
    "go back to the home page", "open my mail", "open https://x.y",
    "zoom to fit", "triple click", "press cmd+shift+q", "press alt+ctrl+delete", "what is this",
    "scroll sideways", "type " + "x" * 300, "", "find the cheapest flight",
])
def test_tasks_and_unknowns_go_to_the_planner(words):
    assert match(words, now=0, memory=Memory()) is None


@pytest.mark.parametrize("words,want", [
    ("neeche scroll karo", [("scroll", "down")]),
    ("upar scroll kar do", [("scroll", "up")]),
    ("scroll neeche", [("scroll", "down")]),
    ("agla tab", [("key", "ctrl+tab")]),
    ("pichla tab", [("key", "ctrl+shift+tab")]),
    ("wapas jao", [("back", "")]),
    ("aage jao", [("key", "cmd+]")]),
    ("reload karo", [("key", "cmd+r")]),
    ("refresh karo", [("key", "cmd+r")]),
    ("naya tab kholo", [("key", "cmd+t")]),
    ("dhundo", [("key", "cmd+f")]),
    ("undo karo", [("key", "cmd+z")]),
    ("notes kholo", [("open_app", "notes")]),
])
def test_hinglish(words, want):
    got = match(words, now=0, memory=Memory())
    assert got is not None and kinds(got) == want


def test_click_karo_is_a_click():
    assert match("click karo", now=0, memory=Memory()).kind == "click"


# -- again / a little more / another page ----------------------------------------------------------------------------

def test_again_and_more_within_15_seconds_only():
    mem = Memory()
    mem.note(match("scroll down 4", now=0, memory=mem), now=100.0)
    assert kinds(match("again", now=110.0, memory=mem)) == [("scroll", "down")] * 4
    assert kinds(match("a little more", now=110.0, memory=mem)) == [("scroll", "down")] * 2
    assert kinds(match("phir se", now=114.9, memory=mem)) == [("scroll", "down")] * 4
    assert kinds(match("thoda aur", now=114.9, memory=mem)) == [("scroll", "down")] * 2
    assert match("again", now=115.5, memory=mem) is None  # outside 15 s: the planner decides
    assert match("again", now=0, memory=Memory()) is None


def test_another_page_follows_a_page_scroll():
    mem = Memory()
    mem.note(match("page up", now=0, memory=mem), now=10.0)
    assert kinds(match("another page", now=12.0, memory=mem)) == [("key", "PageUp")]
    assert kinds(match("another page", now=40.0, memory=mem)) == [("key", "PageDown")]


# -- the engine runs a match like planner lines ------------------------------------------------------------------------

def screen(lane=Lane.DESKTOP, focused="To", secure=False):
    s = Screen("s", [FakeControl("textbox", "To", state=frozenset({"focused"}) if focused == "To" else frozenset(),
                                 box=(0, 0, 100, 20)),
                     FakeControl("button", "Send", box=(0, 40, 60, 20)),
                     FakeControl("textbox", "Password", secure=True,
                                 state=frozenset({"focused"}) if focused == "Password" else frozenset(),
                                 box=(0, 80, 100, 20))],
               where="https://mail.example.com" if lane == Lane.WEB else "Mail", title="Mail")
    return FakeDriver([s], lane=lane)


class NoModel:
    """A planner and a decision call that fail the test if anything calls them."""
    calls = 0

    def stream(self, req):
        NoModel.calls += 1
        raise AssertionError("a model was called on an instant command")

    async def ask(self, *a, **k):
        NoModel.calls += 1
        raise AssertionError("a decision model was called on an instant command")


async def _run(words, d, mode=None, pointer=None, planner=None, host=None):
    NoModel.calls = 0
    actor = DirectActor(d)
    eng = Engine(goal=words, driver=d, planner=planner or NoModel(), host=host or RecHost(), actor=actor,
                 quick=NoModel(), instant=match(words, memory=Memory()), pointer=(lambda: pointer))
    return await eng.run(), actor, eng


async def test_a_match_makes_zero_model_calls_and_acts_through_the_actor():
    acting()
    res, actor, eng = await _run("scroll down 2", screen())
    assert res.outcome == DONE and NoModel.calls == 0
    assert [c[0].kind for c in actor.calls] == [CommandKind.SCROLL, CommandKind.SCROLL]
    lines = [r for r in eng.trace.records if r["event"] == "line"]
    assert lines and all(r["origin"] == "instant:scroll" for r in lines) and eng.credits == 0


async def test_dry_run_acts_on_nothing_and_shows_the_plan():
    host = RecHost()
    res, actor, _ = await _run("type hello", screen(), host=host)
    assert res.outcome == PLANNED and actor.calls == [] and NoModel.calls == 0
    assert any('Type into "To"' in ln for ln in host.plans[0])


async def test_type_into_a_secure_field_types_nothing():
    acting()
    res, actor, eng = await _run("type hunter2", screen(focused="Password"))
    assert res.outcome == REFUSED and actor.calls == []
    assert "hunter2" not in str(eng.trace.records)


async def test_background_refuses_a_click_at_the_pointer():
    acting(Mode.BACKGROUND)
    res, actor, _ = await _run("click", screen(), pointer=(10, 45))
    assert res.outcome == REFUSED and actor.calls == [] and "pointer" in res.line


async def test_click_at_the_pointer_is_judged_like_any_click():
    acting()
    host = RecHost(confirm=False)
    res, actor, _ = await _run("click", screen(), pointer=(10, 45), host=host)  # the pointer is over "Send"
    assert res.outcome == "declined" and actor.calls == [] and any('"Send"' in c for c in host.cards)  # 20 Dec: a Send press's card says to whom, or which button it presses (asked_send.send_card)


async def test_browser_phrases_need_a_supported_browser_else_the_planner():
    acting()
    res, actor, _ = await _run("reload", screen(lane=Lane.WEB))
    assert res.outcome == DONE and [c[0].key for c in actor.calls] == ["cmd+r"]
    plan = ScriptedPlanner(['done "ok"\n'])
    res, actor, _ = await _run("reload", screen(), planner=plan)
    assert actor.calls == [] and len(plan.requests) == 1  # not a browser: the planner decided


async def test_no_focused_field_or_nothing_under_the_pointer_goes_to_the_planner():
    acting()
    plan = ScriptedPlanner(['done "ok"\n'])
    res, actor, _ = await _run("type hi", screen(focused=""), planner=plan)
    assert len(plan.requests) == 1 and actor.calls == []
    plan = ScriptedPlanner(['done "ok"\n'])
    res, actor, _ = await _run("click", screen(), pointer=(500, 500), planner=plan)
    assert len(plan.requests) == 1


async def test_open_app_goes_through_the_actor_and_falls_back_to_the_planner_when_it_cant():
    acting()
    d = screen()
    res, actor, eng = await _run("open Notes", d)
    assert [c[0].kind for c in actor.calls] == [CommandKind.OPEN_APP] and res.outcome == DONE
    from backend.companion.autopilot.types import ActResult

    d2 = screen()
    d2.results = [ActResult(False, reason="not_supported")]
    plan = ScriptedPlanner(['done "ok"\n'])
    res, actor, _ = await _run("open Notes", d2, planner=plan)
    assert len(plan.requests) == 1  # this lane couldn't open it: the planner decided


async def test_esc_twice_stops_instant_commands():
    acting()
    d = screen()
    eng = Engine(goal="scroll down 5", driver=d, planner=NoModel(), host=RecHost(), actor=DirectActor(d),
                 quick=NoModel(), instant=match("scroll down 5", memory=Memory()))
    orig = eng.actor

    async def esc_after_first(cmd, ctl, obs, confirmed):
        r = await orig(cmd, ctl, obs, confirmed)
        eng.escape(at=1.0)
        eng.escape(at=1.2)
        return r

    eng.actor = esc_after_first
    res = await eng.run()
    assert res.outcome == "stopped" and len(orig.calls) == 1


def test_the_entry_matches_before_the_planner():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "backend" / "companion" / "engine" / "entry.py").read_text()
    assert "inst = instant_mod.match(words)" in src and "instant=inst," in src


def test_the_exception_is_engine_only():
    """Autopilot's Decide and the intent router don't use the instant grammar."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "backend" / "companion"
    for f in ("autopilot/decide.py", "autopilot/loop.py", "intent_call.py", "router.py"):
        assert "instant" not in (root / f).read_text(encoding="utf-8").lower().replace("instant_", ""), f


@pytest.mark.parametrize("words,url", [("open youtube.com", "https://youtube.com"),
                                       ("open youtube", "https://www.youtube.com"),
                                       ("youtube kholo", "https://www.youtube.com")])
def test_g1_open_a_site_reuses_the_old_fast_paths_site_table(words, url):
    got = match(words, now=0, memory=Memory())
    assert got is not None and got.kind == "open_site" and got.commands[0].url == url

