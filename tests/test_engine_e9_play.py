"""E9: the engine's play command. The play lane's own lookup (connected account, then the worker's /ai/play) through
the engine: the instant shape makes no planner call, the lookup starts in parallel with the first look, a hit opens
through act() with no card and no planner round, a miss opens the results page and the planner carries on there, a dry
run acts on nothing, and the trace keeps each phase's time. Fakes only; made-up names."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import loop as agent_loop
from backend.companion import play
from backend.companion.engine import config as engine_config, entry, modes
from backend.companion.engine.instant import Memory, match
from backend.companion.engine.loop import DONE, PLANNED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver

YT = "https://www.youtube.com/watch?v=abcdefghijk"


def drive():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


class Player:
    def __init__(self, found, order=None, delay=0.0):
        self.found, self.order, self.delay = found, order if order is not None else [], delay
        self.finds, self.opened, self.results = [], [], []

    async def find(self, site, q, dry=False):
        self.order.append("find_start")
        self.finds.append((site, q, dry))
        if self.delay:
            await asyncio.sleep(self.delay)
        self.order.append("find_end")
        return {"ms": 42, **self.found}

    async def open(self, site, url):
        self.opened.append(url)
        return {"ok": True, "status": "ok", "line": "Playing it on YouTube."}

    async def open_results(self, site, q):
        self.results.append((site, q))
        return "ok"


class NoPlanner:
    calls = 0

    def stream(self, req):
        NoPlanner.calls += 1
        raise AssertionError("the planner was called")


def engine(words, player, planner=None, d=None, host=None):
    NoPlanner.calls = 0
    d = d or mail_driver()
    return Engine(goal=words, driver=d, planner=planner or NoPlanner(), host=host or RecHost(),
                  actor=DirectActor(d), instant=match(words, memory=Memory()), player=player)


# -- the instant shape: no planner ---------------------------------------------------------------------------------

async def test_a_hit_on_the_instant_shape_makes_no_planner_call_and_opens_through_the_player():
    drive()
    p = Player({"url": YT, "via": "yt_api", "credits": 0})
    eng = engine("play lumora dreams on youtube", p)
    res = await eng.run()
    assert res.outcome == DONE and res.line == "Playing it on YouTube." and NoPlanner.calls == 0
    assert p.finds == [("youtube", "lumora dreams", False)] and p.opened == [YT]


async def test_the_lookup_starts_in_parallel_with_the_first_look():
    drive()
    order: list = []
    d = mail_driver()
    real = d.observe

    async def observe():
        order.append("observe")
        return await real()

    d.observe = observe
    p = Player({"url": YT}, order=order, delay=0.05)
    await engine("play lumora dreams on youtube", p, d=d).run()
    assert order.index("find_start") < order.index("observe") < order.index("find_end")


async def test_the_trace_has_each_phases_time_and_never_the_words_or_link():
    drive()
    eng = engine("play lumora dreams on youtube", Player({"url": YT, "via": "yt_api", "credits": 0}))
    await eng.run()
    plays = [r for r in eng.trace.records if r["event"] == "play"]
    assert [r["phase"] for r in plays] == ["start", "lookup", "open"]
    assert plays[1]["lookup_ms"] == 42 and plays[1]["hit"] is True and "open_ms" in plays[2]
    text = str(eng.trace.records)
    assert "lumora" not in text and "abcdefghijk" not in text


async def test_a_hinglish_shape():
    drive()
    p = Player({"url": "https://open.spotify.com/track/" + "a" * 22, "via": "sp_api"})
    res = await engine("lumora dreams spotify pe bajao", p).run()
    assert res.outcome == DONE and p.finds == [("spotify", "lumora dreams", False)] and NoPlanner.calls == 0


# -- a miss: the results page, then the planner --------------------------------------------------------------------

async def test_a_miss_opens_the_results_page_and_the_planner_carries_on_there():
    drive()
    p = Player({"url": "", "reason": "none"})
    plan = ScriptedPlanner(['done "Playing the first match."\n'])
    res = await engine("play lumora dreams on youtube", p, planner=plan).run()
    assert p.results == [("youtube", "lumora dreams")] and p.opened == []
    assert len(plan.requests) == 1 and "SEARCH RESULTS FOR \"lumora dreams\" ARE OPEN" in plan.requests[0].history
    assert res.outcome == DONE


# -- dry run acts on nothing ----------------------------------------------------------------------------------------

async def test_a_dry_run_hit_opens_what_the_words_named_and_touches_nothing_on_screen():
    """G2 (Chetan): opening what the user's own words named runs in every mode, dry run included; dry run still never
    clicks, types, presses keys or scrolls."""
    p = Player({"url": YT})
    eng = engine("play lumora dreams on youtube", p)
    res = await eng.run()
    assert res.outcome == DONE and p.opened == [YT] and eng.actor.calls == []
    assert p.finds[0][2] is True  # the lookup knows it's a dry run (never plays on a connected device)


async def test_a_dry_run_miss_opens_the_results_page_and_only_plans_the_pick():
    p = Player({"url": "", "reason": "none"})
    host = RecHost()
    eng = engine("play lumora dreams on youtube", p, host=host)
    res = await eng.run()
    assert res.outcome == PLANNED and p.opened == [] and p.results == [("youtube", "lumora dreams")]
    assert host.plans[0] == ["  Open the YouTube results page", "  Pick the first match"]
    assert eng.actor.calls == []  # the pick is never clicked in a dry run


# -- the planner's own play line -------------------------------------------------------------------------------------

async def test_the_planner_can_write_a_play_line():
    drive()
    p = Player({"url": YT})
    plan = ScriptedPlanner(['play "lumora dreams" on youtube\n'])
    eng = Engine(goal="put on that lumora song", driver=mail_driver(), planner=plan, host=RecHost(),
                 actor=DirectActor(mail_driver()), player=p)
    res = await eng.run()
    assert res.outcome == DONE and p.finds == [("youtube", "lumora dreams", False)] and p.opened == [YT]
    assert len(plan.requests) == 2  # back to the planner once, which writes done


async def test_without_a_player_the_play_line_is_a_bad_line_and_the_shape_goes_to_the_planner():
    drive()
    plan = ScriptedPlanner(['done "ok"\n'])
    eng = Engine(goal="play lumora dreams on youtube", driver=mail_driver(), planner=plan, host=RecHost(),
                 actor=DirectActor(mail_driver()), instant=match("play lumora dreams on youtube", memory=Memory()))
    await eng.run()
    assert len(plan.requests) == 1


def test_joiners_still_go_to_the_planner():
    assert match("play lumora and zephyr on youtube", memory=Memory()) is None
    assert match("play lumora, then pause it on youtube", memory=Memory()) is None


# -- the real path: PlayHost -> the play lane's own steps ------------------------------------------------------------

@pytest.mark.engine_routing
async def test_the_engine_reuses_the_play_lanes_lookup(monkeypatch):
    from tests.test_play_media import Host, Turn

    engine_config.set_disclosure_seen()

    async def quiet(turn, host, msg, wait_s=30):
        pass

    async def lookup(site, q):
        lookup.asked = (site, q)
        return {"url": YT, "via": "yt_api", "credits": 0, "reason": ""}

    monkeypatch.setattr(agent_loop, "_say", quiet)
    monkeypatch.setattr(play, "LOOKUP", lookup)
    d = mail_driver()

    async def driver_factory(turn, mode):
        return d

    monkeypatch.setattr(entry, "DRIVER_FACTORY", driver_factory)
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: NoPlanner())
    t = Turn("play lumora dreams on youtube")
    t.turn_id = "t-e9"
    t.answer = "dismiss"
    t.emit = lambda ev: (t.events.append(ev), ev.get("type") == "confirm" and asyncio.get_running_loop().call_soon(
        __import__("backend.companion.act", fromlist=["CONFIRMS"]).CONFIRMS.answer, ev["id"], "dismiss"))
    host = Host()
    res = await entry.run(t, host, "play lumora dreams on youtube")
    assert lookup.asked == ("youtube", "lumora dreams") and res.outcome == DONE and host.opened == [YT + "&t=0s"]  # G2; a video asked for plays from its start (19 Dec)
    assert NoPlanner.calls == 0


# -- a play, then more (live, 22 Dec: "play the F1 theme and send the URL to … on WhatsApp" stopped at the play) ------

async def test_a_planner_play_then_send_plans_the_rest_with_the_link():
    drive()
    p = Player({"url": YT})
    plan = ScriptedPlanner(['play "lumora dreams" on youtube\nstep "Send the link"\n', 'done "Sent."\n'])
    host = RecHost()
    goal = "play lumora dreams and send the link to Sam on WhatsApp"
    eng = Engine(goal=goal, driver=mail_driver(), planner=plan, host=host, actor=DirectActor(mail_driver()), player=p)
    res = await eng.run()
    assert p.opened == [YT] and res.outcome == DONE and res.line == "Sent."  # not "Playing it on YouTube."
    assert len(plan.requests) == 2 and YT in str(plan.requests[1])  # the second plan was told the link
    assert eng.safety.scope(goal).user_said(YT)  # the link may be typed


async def test_a_second_play_line_after_the_play_is_not_a_second_search():
    drive()
    p = Player({"url": YT})
    plan = ScriptedPlanner(['play "lumora dreams" on youtube\n', 'play "lumora dreams" on youtube\n', 'done "Sent."\n'])
    eng = Engine(goal="play lumora dreams and send it to Sam", driver=mail_driver(), planner=plan, host=RecHost(),
                 actor=DirectActor(mail_driver()), player=p)
    res = await eng.run()
    assert p.finds == [("youtube", "lumora dreams", False)] and res.outcome == DONE and res.line == "Sent."
