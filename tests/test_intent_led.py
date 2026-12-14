"""PR E1 (feature/intent-led; Chetan, 15 Dec 2026: "let the LLM decide the intent"): play, open, the site and Files'
fast path are the intent call's to decide; the word rules route a turn only when it fails. Offline: the intent reply is
scripted; play's lookup, Composio and Autopilot are stubbed."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from companion_replay import Replay

from backend import settings
from backend.companion import intent_call, play, session

pytestmark = pytest.mark.intent_mode


def reply(**d) -> str:
    return json.dumps({"look_again": False, **d})


# -- the reply's new fields, checked by code ------------------------------------------------------------------------------
def test_play_open_and_site_are_checked():
    d = intent_call.parse(reply(lane="files", goal="g", play={"what": "orbix launch", "on": "YouTube"},
                                site="https://www.Railvista.example/x"))
    assert d["play"] == {"what": "orbix launch", "on": "youtube"} and d["site"] == "www.railvista.example"
    assert intent_call.parse(reply(lane="files", goal="g", play={"what": "x", "on": "netflix"}))["play"] is None
    assert intent_call.parse(reply(lane="files", goal="g", play={"what": "", "on": "youtube"}))["play"] is None
    o = intent_call.parse(reply(lane="files", goal="g", open={"what": "email", "by": "from", "text": "Tam'sin\""}))
    assert o["open"] == {"service": "gmail", "by": "from", "text": "Tamsin"}
    assert intent_call.parse(reply(lane="files", goal="g", open={"what": "email", "by": "name", "text": "x"}))["open"] is None
    assert intent_call.parse(reply(lane="files", goal="g", open={"what": "drive_file", "by": "name", "text": "budget"}))[
        "open"]["service"] == "googledrive"
    for junk in ("not a host", "javascript:alert(1)", "localhost", "a" * 200):
        assert intent_call.parse(reply(lane="autopilot", goal="g", site=junk))["site"] == ""


def test_the_trace_keeps_which_extra_never_its_text():
    r = intent_call.Result("label", lane="files", play={"what": "orbix launch", "on": "spotify"}, site="railvista.example")
    t = json.dumps(r.trace())
    assert '"play": "spotify"' in t and '"site": true' in t and "orbix" not in t and "railvista" not in t
    assert "play" not in intent_call.Result("label", lane="answer").trace()  # absent unless given


# -- through the session --------------------------------------------------------------------------------------------------
@pytest.fixture
def env(monkeypatch, tmp_path, play_stub):
    from backend.companion.autopilot import turn as ap_turn

    asked, ran = [], []

    async def lookup(site, q):
        asked.append((site, q))
        return {"url": "", "via": "", "credits": 0, "reason": "none"}
    monkeypatch.setattr(play, "LOOKUP", lookup)

    async def fake_autopilot(turn, host):
        ran.append(getattr(turn, "play_results", ""))
    monkeypatch.setattr(ap_turn, "run", fake_autopilot)
    box = {"r": None}
    monkeypatch.setattr(intent_call, "SCRIPT", lambda w: box["r"])
    rp = Replay(monkeypatch, tmp_path)

    def run(words, r, reply_text='say("ok")'):
        box["r"] = r
        return rp.run(None, words, reply_text)
    return SimpleNamespace(run=run, asked=asked, ran=ran, opened=play_stub)


def test_the_intent_call_decides_play_even_for_words_no_rule_reads(env):
    """No word rule reads this as a play request; the model does, and says what and where."""
    from backend.companion.terminal import words

    assert words.play_request("can you start that kelvara song from the ad") is None  # no word rule reads it
    r = env.run("can you start that kelvara song from the ad", reply(
        task="new", lane="files", goal="play the Kelvara song", play={"what": "kelvara song from the ad", "on": "spotify"}))
    assert r.trace["router"]["rule"] == "intent:play" and env.asked == [("spotify", "kelvara song from the ad")]
    assert r.trace["intent"]["play"] == "spotify"


def test_play_words_go_through_the_intent_call_now(env):
    r = env.run("play spider man trailer on youtube", reply(task="new", lane="files", goal="play the trailer",
                                                             play={"what": "spider man trailer", "on": "youtube"}))
    assert r.trace["intent"]["outcome"] == "label" and r.trace["router"]["rule"] == "intent:play"


def test_a_play_reply_on_another_service_is_not_played_by_code(env):
    r = env.run("play stranger things on netflix", reply(task="new", lane="files", goal="g",
                                                          play={"what": "stranger things", "on": "netflix"}))
    assert r.trace["router"]["rule"] == "intent:files" and env.asked == []


def test_when_the_intent_call_fails_the_word_rule_still_plays(env):
    r = env.run("play spider man trailer on youtube", "not json")
    assert r.trace["router"]["rule"] == "words:play_media" and env.asked == [("youtube", "spider man trailer")]


def test_the_guard_still_applies_to_play(env):
    """A play extra on words that ask for no action: the guard makes it Answer, and nothing is played."""
    r = env.run("what is the orbix song called", reply(task="new", lane="files", goal="g", say="It's Halcyon.",
                                                         play={"what": "orbix song", "on": "youtube"}))
    assert r.trace["router"]["rule"] != "intent:play" and env.asked == []


def test_open_from_the_intent_call_when_connected(env, monkeypatch):
    from backend.companion import connected

    seen = []

    async def open_run(turn, host, **k):
        seen.append(connected.query_of(turn.open_req))
        turn.tinfo["outcome"] = "answered"
        return True
    monkeypatch.setattr(connected, "ready_cached", lambda s: s == "gmail")
    monkeypatch.setattr(connected, "open_run", open_run)
    r = env.run("pull up what Tamsin sent about the lease", reply(
        task="new", lane="files", goal="open Tamsin's email", open={"what": "email", "by": "from", "text": "Tamsin"}))
    assert r.trace["router"]["rule"] == "intent:open" and seen == [("gmail", "from:Tamsin")]


def test_open_not_connected_stays_with_the_lane(env, monkeypatch):
    from backend.companion import connected

    monkeypatch.setattr(connected, "ready_cached", lambda s: False)
    r = env.run("open the email from Tamsin", reply(task="new", lane="files", goal="g",
                                                    open={"what": "email", "by": "from", "text": "Tamsin"}))
    assert r.trace["router"]["rule"] == "intent:files"


def test_files_fast_path_is_skipped_when_the_intent_call_routed_the_turn(env):
    """"open youtube": the Files model writes the command now (Replay's reply), not the fast path's word pattern."""
    r = env.run("open youtube", reply(task="new", lane="files", goal="open youtube"),
                "```bash\nopen 'https://www.youtube.com'\n```")
    assert r.trace["router"]["rule"] == "intent:files"
    assert (r.trace.get("terminal") or {}).get("budget_kind") != "rules" and r.calls


def test_files_fast_path_is_the_backup_when_the_intent_call_fails(env):
    r = env.run("open youtube", "not json", "```bash\nopen 'https://www.youtube.com'\n```")
    assert (r.trace.get("terminal") or {}).get("budget_kind") == "rules"


def test_a_play_miss_with_autopilot_on_hands_over_with_the_results_page(env):
    settings.save_raw({"autopilot_enabled": True})
    env.run("play spider man trailer", reply(task="new", lane="files", goal="g",
                                              play={"what": "spider man trailer", "on": "youtube"}))
    assert env.ran == ["YouTube"] and env.opened == [play.results_url("youtube", "spider man trailer")]


# -- Autopilot: the site, this turn's page, and no second window for play ------------------------------------------------
def test_autopilot_starts_on_the_intent_calls_site():
    from backend.companion.autopilot import loop as L
    from backend.companion.autopilot.types import CommandKind, Lane, Observation

    ap = L.Autopilot(goal="cheapest train to Lunford tomorrow", driver=None, decider=None, host=None,
                     start_site="railvista.example")
    cmd, *_ = asyncio.run(ap._next_command(Observation(Lane.WEB, (), title="", where="about:blank")))
    assert cmd.kind == CommandKind.OPEN_URL and cmd.url == "https://railvista.example"


async def test_the_own_browser_factory_uses_the_page_this_turn_opened(monkeypatch):
    from backend.companion import convlog, platform, tasks
    from backend.companion.autopilot import turn as ap_turn
    from backend.companion.autopilot.browser.driver import BrowserDriver
    from tests.test_desktop_driver import Turn
    from tests.test_uix_own_browser import FakeBrowser

    fb = FakeBrowser()
    results = "https://www.youtube.com/results?search_query=spider+man+trailer"
    fb.page = dict(fb.page, url=results)
    prev = platform.install(fb)
    try:
        turn = Turn()
        turn.user_text, turn.task = "play spider man trailer", tasks.TaskRecord("play spider man trailer", "files")
        turn.done = [convlog.Done("open_url", results, "ok", "user")]

        class NoOpen:
            def open_url(self, url):
                raise AssertionError("opened a second page")
        d = await ap_turn._own_browser_driver(turn, NoOpen(), sleep=lambda s: asyncio.sleep(0), wait_s=0.5)
        assert isinstance(d, BrowserDriver)
        await d.close()
    finally:
        platform.install(prev)


async def test_a_play_turn_never_opens_oculiz_window(monkeypatch):
    from backend.companion.autopilot import turn as ap_turn
    from tests.test_desktop_driver import Turn

    said = []

    class Host:
        pass

    async def no_own(turn, host=None):
        return None

    async def never(turn):
        raise AssertionError("Oculiz's own window was opened for a play turn")

    async def say(self, text):
        said.append(text)
    monkeypatch.setattr(settings, "autopilot_enabled", lambda: True)
    monkeypatch.setattr(ap_turn.OverlayHost, "say", say)
    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", never)
    for mode in ("yours", "own"):
        monkeypatch.setattr(settings, "autopilot_browser", lambda m=mode: m)
        monkeypatch.setattr(ap_turn, "OWN_BROWSER_FACTORY", no_own)
        turn = Turn()
        turn.user_text, turn.tinfo, turn.play_results = "play spider man trailer", {}, "YouTube"
        assert await ap_turn.run(turn, Host()) is None
    assert said == ["Here are the results on YouTube: pick the one you want."] * 2



def test_the_guard_still_downgrades_play_when_the_words_have_no_action_word(env):
    """Kept on purpose (Chetan chose items 1, 2, 3, 7; the guard is item 5): "get that song going" has no word from
    intent_call._ACTION_WORDS, so the model's play becomes Answer. Pinned so a change to the guard is a decision."""
    r = env.run("could you get that kelvara song going", reply(task="new", lane="files", goal="g", say="Sure.",
                                                              play={"what": "kelvara song", "on": "youtube"}))
    assert r.trace["router"]["rule"] != "intent:play" and env.asked == []
