"""PR D1 (feature/play-media): "play X on youtube / spotify" by code. Fakes only: no worker, no app, no browser."""

from __future__ import annotations

import asyncio
import json

import pytest

from backend import settings
from backend.companion import act, play, router, tasks
from backend.companion.terminal import words
from tests.test_desktop_driver import Turn as _Turn

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

VID = "dQw4w9WgXcQ"
TRACK = "4uLU6hMCjMI75M1A2tKUQC"
YT_URL = f"https://www.youtube.com/watch?v={VID}"
SP_URL = f"https://open.spotify.com/track/{TRACK}"


# -- the words ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("play latest spider man trailer on youtube", ("latest spider man trailer", "youtube")),
    ("play spider man trailer", ("spider man trailer", "youtube")),          # no site named: YouTube
    ("play blinding lights on spotify", ("blinding lights", "spotify")),
    ("can you play despacito on yt", ("despacito", "youtube")),
    ("please play lofi beats for me", ("lofi beats", "youtube")),
    ("put on interstellar soundtrack on youtube music", ("interstellar soundtrack", "youtube")),
    ("spider man trailer chalao", ("spider man trailer", "youtube")),
    ("arijit singh ke gaane spotify pe bajao", ("arijit singh ke gaane", "spotify")),
    ("youtube pe arijit ke gaane chalao", ("arijit ke gaane", "youtube")),
    ("spotify pe arijit ke gaane chalao", ("arijit ke gaane", "spotify")),
])
def test_play_requests(text, want):
    assert words.play_request(text) == want


@pytest.mark.parametrize("text", ["play it", "play this", "play the next song", "play the previous song", "play music",
                                  "play something else", "play the latest", "play chess", "how do I play a dvd",
                                  "play stranger things on netflix", "play", "pause", "open youtube", "gaana chala do",
                                  "play the latest song in my music folder", "play song.mp3", "koi gaana bajao",
                                  "agla wala chalao", "pichla wala bajao", "play the next one"])
def test_not_play_requests(text):
    assert words.play_request(text) is None


def _req(text, **kw):
    return router.Request(text=text, **kw)


def test_the_router_sends_play_to_code_and_the_intent_call_is_skipped():
    from backend.companion import session

    r = router.route(_req("play spider man trailer on youtube"))
    assert (r.profile, r.rule, r.capture) == ("play", "words:play_media", False)  # the back-up rule (rules mode)
    assert "words:play_media" not in session._CODE_RULES  # PR E1: the intent call decides play
    assert router.route(_req("search spider man trailer on youtube")).rule != "words:play_media"  # results, no credits


# -- a play turn -------------------------------------------------------------------------------------------------------
class Turn(_Turn):
    def __init__(self, text, pick=None):
        super().__init__()
        self.user_text, self.tinfo, self.pick = text, {}, pick
        self.task = tasks.TaskRecord(text, "files")
        self.answer = None

    def emit(self, ev):
        self.events.append(ev)
        if ev.get("type") == "confirm":
            ans = self.pick if ev.get("kind") == "choice" else "cancel"  # any other card: the test fails on it below
            if ans:
                asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], ans)


class Host:
    def __init__(self):
        self.opened = []

    def open_url(self, url):
        self.opened.append(url)


@pytest.fixture
def said(monkeypatch):
    lines = []

    async def say(turn, host, line):
        lines.append(line)
    monkeypatch.setattr(play, "_say", say)
    monkeypatch.setattr(play, "_connectable", lambda site: False)
    yield lines


def _lookup(**got):
    async def f(site, q):
        f.asked = (site, q)
        return {"url": "", "via": "", "credits": 0, "reason": "none", **got}
    return f


async def test_found_on_youtube_opens_it_with_no_card_and_costs_nothing(monkeypatch, said):
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=YT_URL, via="yt_api"))
    turn, host = Turn("play latest spider man trailer on youtube"), Host()
    await play.run(turn, host)
    assert host.opened == [YT_URL + "&t=0s"] and turn.of("confirm") == [] and said == ["Playing it on YouTube."]
    assert play.LOOKUP.asked == ("youtube", "latest spider man trailer")
    rec = turn.tr.rec["play"]
    assert rec["via"] == "yt_api" and rec["outcome"] == "played" and rec["credits"] == 0 and rec["site"] == "www.youtube.com"


async def test_the_trace_keeps_no_words_ids_or_links(monkeypatch, said):
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=YT_URL, via="yt_api"))
    turn = Turn("play latest spider man trailer on youtube")
    await play.run(turn, Host())
    dumped = json.dumps(turn.tr.rec)
    assert "spider" not in dumped and VID not in dumped and "watch?v" not in dumped


async def test_a_link_of_another_kind_is_never_opened(monkeypatch, said):
    monkeypatch.setattr(play, "LOOKUP", _lookup(url="https://evil.example/watch?v=" + VID, via="search", credits=3))
    turn, host = Turn("play spider man trailer"), Host()
    await play.run(turn, host)
    assert host.opened == [play.results_url("youtube", "spider man trailer")]
    assert turn.tr.rec["play"]["credits"] == 0 and turn.tr.rec["play"]["outcome"] == "results"


@pytest.mark.parametrize("reason,line", [("none", play.MISS), ("off", play.MISS), ("busy", play.BUSY),
                                         ("signed_out", play.BUSY), ("limit", play.BUSY), ("credits", play.BUSY)])
async def test_not_found_opens_the_results_page_with_a_code_line(monkeypatch, said, reason, line):
    monkeypatch.setattr(play, "LOOKUP", _lookup(reason=reason))
    monkeypatch.setattr(play, "_settings_on", lambda name: False)
    turn, host = Turn("play blinding lights on spotify"), Host()
    await play.run(turn, host)
    assert host.opened == ["https://open.spotify.com/search/blinding%20lights"]
    assert said == [line.format(name="Spotify")] and turn.tr.rec["play"]["reason"] == reason


async def test_not_found_with_autopilot_on_starts_it_on_the_results_page(monkeypatch, said):
    from backend.companion.autopilot import turn as ap_turn

    monkeypatch.setattr(play, "LOOKUP", _lookup(reason="none"))
    monkeypatch.setattr(play, "_settings_on", lambda name: name == "autopilot_enabled")
    seen = {}

    async def fake_run(turn, host):
        seen["goal"] = turn.user_text
    monkeypatch.setattr(ap_turn, "run", fake_run)
    turn, host = Turn("play spider man trailer on youtube"), Host()
    await play.run(turn, host)
    results = play.results_url("youtube", "spider man trailer")
    assert host.opened == [results]  # the task's page: Autopilot in the user's browser carries on in that tab
    assert seen["goal"] == "play spider man trailer on youtube"  # the user's words, unchanged (the task's goal too)
    assert turn.tr.rec["play"]["outcome"] == "autopilot"


# -- Spotify, the app ----------------------------------------------------------------------------------------------------
@pytest.fixture
def spotify_app(monkeypatch):
    from backend.companion.platform import apps, media, opener

    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: "/Applications/Spotify.app" if name == "Spotify" else None)
    monkeypatch.setattr(opener, "os_kind", lambda os_name=None: "mac")
    monkeypatch.setattr(play, "SPOTIFY_WAIT_S", 0)
    calls = {"state": ("paused", f"spotify:track:{TRACK}"), "played": 0}
    monkeypatch.setattr(media, "spotify_state", lambda os_name="mac": calls["state"])

    def press(os_name="mac"):
        calls["played"] += 1
        return True
    monkeypatch.setattr(media, "spotify_play", press)
    yield calls


async def test_a_track_opens_in_the_spotify_app_and_plays_when_it_is_ours_and_paused(monkeypatch, said, spotify_app):
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=SP_URL, via="sp_api"))
    turn, host = Turn("play blinding lights on spotify"), Host()
    await play.run(turn, host)
    assert host.opened == [f"spotify:track:{TRACK}"] and turn.of("confirm") == []  # the gate judged it as its web page
    assert spotify_app["played"] == 1 and turn.tr.rec["play"]["key"] == "key" and said == [play.PLAYING_APP]


@pytest.mark.parametrize("state,key,played,line", [
    (("playing", f"spotify:track:{TRACK}"), "started", 0, play.PLAYING_APP),   # it started by itself: no key
    (("paused", "spotify:track:" + "B" * 22), "unknown", 0, play.OPEN_IN_APP),  # another track loaded: never resume it
    (None, "unknown", 0, play.OPEN_IN_APP),                                     # no answer from Spotify
])
async def test_the_play_key_only_for_our_paused_track(monkeypatch, said, spotify_app, state, key, played, line):
    spotify_app["state"] = state
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=SP_URL, via="sp_api"))
    turn = Turn("play blinding lights on spotify")
    await play.run(turn, Host())
    assert turn.tr.rec["play"]["key"] == key and spotify_app["played"] == played and said == [line]


async def test_windows_sends_no_key(monkeypatch, said, spotify_app):
    from backend.companion.platform import opener

    monkeypatch.setattr(opener, "os_kind", lambda os_name=None: "win")
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=SP_URL, via="sp_api"))
    turn = Turn("play blinding lights on spotify")
    await play.run(turn, Host())
    assert turn.tr.rec["play"]["key"] == "unknown" and spotify_app["played"] == 0


async def test_no_spotify_app_opens_the_web_page(monkeypatch, said):
    from backend.companion.platform import apps

    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: None)
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=SP_URL, via="sp_api"))
    turn, host = Turn("play blinding lights on spotify"), Host()
    await play.run(turn, host)
    assert host.opened == [SP_URL] and said == ["Playing it on Spotify."]


def test_only_a_track_link_becomes_an_app_address():
    assert play.spotify_uri(SP_URL) == f"spotify:track:{TRACK}"
    assert play.spotify_uri(f"https://open.spotify.com/album/{TRACK}") == ""
    assert play.spotify_uri(f"https://evil.example/track/{TRACK}") == ""


# -- the nudge -----------------------------------------------------------------------------------------------------------
@pytest.fixture
def nudgeable(monkeypatch, said, tmp_path):
    from companion_replay import isolate_data_dir

    isolate_data_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(play, "_connectable", lambda site: True)
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=YT_URL, via="search", credits=3))
    yield


async def test_after_a_paid_search_the_connect_card_shows_once_the_task_is_done(nudgeable):
    turn, host = Turn("play spider man trailer", pick="choice_0"), Host()
    await play.run(turn, host)
    cards = turn.of("confirm")
    assert len(cards) == 1 and cards[0]["summary"] == "Connect YouTube to play without using credits."
    assert [c["label"] for c in cards[0]["choices"]] == ["Connect", "Not now", "Don't ask again"]
    assert turn.events.index(cards[0]) > max(i for i, e in enumerate(turn.events) if e.get("type") == "notice")  # after
    link = turn.of("settings_link")
    assert link and link[0]["section"] == "apps" and link[0]["now"] is True
    nudge = [s for s in turn.tr.rec["steps"] if s["cmd"] == "nudge"]
    assert nudge and nudge[0]["result"] == "connect" and nudge[0]["service"] == "youtube"


async def test_at_most_once_a_week_and_dont_ask_again_is_for_good(nudgeable):
    t0 = 1_000_000.0
    turn = Turn("play spider man trailer", pick="choice_1")  # Not now
    assert await play.nudge(turn, Host(), "youtube", now=lambda: t0) == "not_now"
    assert await play.nudge(Turn("x", pick="choice_1"), Host(), "youtube", now=lambda: t0 + 6 * 86400) == ""
    assert await play.nudge(Turn("x", pick="choice_2"), Host(), "youtube", now=lambda: t0 + 8 * 86400) == "never"
    assert await play.nudge(Turn("x", pick="choice_0"), Host(), "youtube", now=lambda: t0 + 400 * 86400) == ""
    assert await play.nudge(Turn("x", pick="choice_1"), Host(), "spotify", now=lambda: t0) == "not_now"  # per service


async def test_no_card_when_nothing_cost_credits_or_it_cant_be_connected(nudgeable, monkeypatch):
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=YT_URL, via="yt_api"))
    turn = Turn("play spider man trailer", pick="choice_0")
    await play.run(turn, Host())
    assert turn.of("confirm") == []
    monkeypatch.setattr(play, "LOOKUP", _lookup(url=YT_URL, via="search", credits=3))
    monkeypatch.setattr(play, "_connectable", lambda site: False)
    turn = Turn("play spider man trailer", pick="choice_0")
    await play.run(turn, Host())
    assert turn.of("confirm") == []


def test_the_nudge_state_is_local_and_never_set_by_the_generic_save(tmp_path, monkeypatch):
    from companion_replay import isolate_data_dir

    isolate_data_dir(monkeypatch, tmp_path)
    settings.save({"nudge_youtube_never": True})
    assert settings.nudge_due("youtube", 10**9)


async def test_the_play_key_goes_through_act_in_scope_with_no_card_and_pause_undoes_it(monkeypatch, said, spotify_app):
    from backend.companion.platform import media

    monkeypatch.setattr(play, "LOOKUP", _lookup(url=SP_URL, via="sp_api"))
    turn = Turn("play blinding lights on spotify")
    await play.run(turn, Host())
    step = [s for s in turn.tr.rec["steps"] if s["cmd"] == "media_play"]
    assert step and step[0]["result"] == "ok" and step[0]["tier"] == "reversible" and step[0]["app"] == "spotify"
    assert turn.of("confirm") == [] and turn.of("undo_ready")
    paused = []
    monkeypatch.setattr(media, "spotify_pause", lambda os_name="mac": paused.append(1) or True)
    res = await act.run(turn, Host(), act.Action("media_play", {"app": "spotify"}, undoing=True), "reversible")
    assert res.ok and paused == [1]


async def test_a_play_key_the_words_didnt_ask_for_asks(monkeypatch, spotify_app):
    """media_play outside a task whose words asked to play in Spotify: the gate's out_of_scope card."""
    turn = Turn("open my downloads folder")
    turn.answer = None
    res = await act.act(turn, Host(), act.Action("media_play", {"app": "spotify"}), profile="play")
    assert res.status != "ok" and len(turn.of("confirm")) == 1 and spotify_app["played"] == 0



@pytest.mark.parametrize("body,reason", [({"reason": "limit"}, "limit"), ({}, "credits"), ({"reason": "x"}, "credits")])
async def test_a_429_from_the_worker_is_the_daily_limit_or_credits(monkeypatch, body, reason):
    """Review of #57: the worker's per-account daily limit (429 "limit") reads as its own reason (said as BUSY)."""
    import httpx

    from backend import oculiz_account

    class R:
        status_code = 429

        def json(self):
            return body

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            return R()
    monkeypatch.setattr(httpx, "AsyncClient", C)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "t")
    assert (await play.lookup("youtube", "x"))["reason"] == reason
