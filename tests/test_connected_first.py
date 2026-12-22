"""PR D2 (feature/connected-first): the connected account first, for "play" and "open". Fakes only: no Composio call,
no worker, no app, no browser."""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.companion import act, connected, play, router, tasks
from backend.companion.terminal import words
from tests.test_desktop_driver import Turn as _Turn

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

VID = "dQw4w9WgXcQ"
TRACK = "4uLU6hMCjMI75M1A2tKUQC"
SUBJECTS = ["Zorvex quarterly numbers", "Zorvex invoice 448", "Re: Zorvex launch"]


class Turn(_Turn):
    def __init__(self, text, pick=None, card="confirm"):
        super().__init__()
        self.user_text, self.tinfo, self.pick, self.card = text, {}, pick, card
        self.task = tasks.TaskRecord(text, "files")
        self.answer = None

    def emit(self, ev):
        self.events.append(ev)
        if ev.get("type") == "confirm":
            ans = self.pick if ev.get("kind") == "choice" else self.card
            if ans:
                asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], ans)


class Host:
    def __init__(self):
        self.opened = []

    def open_url(self, url):
        self.opened.append(url)


@pytest.fixture
def composio(monkeypatch):
    """A fake Composio: answers by slug; records every call (slug, arguments)."""
    calls, answers = [], {}

    async def run(slug, arguments):
        calls.append((slug, arguments))
        a = answers.get(slug, {"ok": True, "data": {}})
        return a(arguments) if callable(a) else a
    monkeypatch.setattr(connected, "RUN", run)
    monkeypatch.setattr(connected, "ready", _ready(set()))
    said = []

    async def say(turn, host, line):
        said.append(line)
    monkeypatch.setattr(play, "_say", say)
    monkeypatch.setattr(connected, "_say", say)
    monkeypatch.setattr(play, "_connectable", lambda site: False)
    yield type("C", (), {"calls": calls, "answers": answers, "said": said,
                         "connect": lambda self, *s: monkeypatch.setattr(connected, "ready", _ready(set(s)))})()


def _ready(services):
    async def f(service):
        return service in services
    return f


def _no_d1(monkeypatch):
    async def never(site, q):
        raise AssertionError("D1's lookup ran although the connected account found it")
    monkeypatch.setattr(play, "LOOKUP", never)


# -- the allowlist --------------------------------------------------------------------------------------------------------
def test_only_read_only_searches_and_spotify_play_pause_are_allowed():
    from backend.connected_apps import service as apps

    assert all(not apps.needs_approval(slug) for slug in connected.READS.values())
    assert set(connected.CHANGES.values()) == {"SPOTIFY_START_RESUME_PLAYBACK", "SPOTIFY_PAUSE_PLAYBACK"}


async def test_a_slug_outside_the_allowlist_is_never_called(composio):
    out = await connected.call("GMAIL_SEND_EMAIL", {"to": "x"})
    assert out["ok"] is False and composio.calls == []


# -- play ------------------------------------------------------------------------------------------------------------------
async def test_youtube_connected_finds_it_first_with_no_credits(composio, monkeypatch):
    composio.connect("youtube")
    _no_d1(monkeypatch)
    composio.answers["YOUTUBE_SEARCH_YOU_TUBE"] = {"ok": True, "data": {"items": [{"id": {"videoId": VID}}]}}
    turn, host = Turn("play spider man trailer on youtube"), Host()
    await play.run(turn, host)
    assert host.opened == [f"https://www.youtube.com/watch?v={VID}&t=0s"] and turn.of("confirm") == []
    assert turn.tr.rec["play"]["via"] == "connected" and turn.tr.rec["play"]["credits"] == 0
    reads = turn.steps("app_read")
    assert reads[0]["result"] == "found" and reads[0]["service"] == "youtube" and reads[0]["count"] == 1
    assert reads[0]["tier"] == "read_only" and reads[0]["args"] == {}


async def test_not_connected_never_calls_composio_and_d1_carries_on(composio, monkeypatch):
    called = []

    async def d1(site, q):
        called.append(site)
        return {"url": f"https://www.youtube.com/watch?v={VID}", "via": "yt_api", "credits": 0}
    monkeypatch.setattr(play, "LOOKUP", d1)
    turn, host = Turn("play spider man trailer"), Host()
    await play.run(turn, host)
    assert composio.calls == [] and called == ["youtube"] and turn.steps("app_read")[0]["result"] == "not_connected"


async def test_a_renamed_or_failing_slug_just_skips_to_d1(composio, monkeypatch):
    composio.connect("youtube")
    composio.answers["YOUTUBE_SEARCH_YOU_TUBE"] = {"ok": False, "error": "Tool YOUTUBE_SEARCH_YOU_TUBE not found"}
    called = []

    async def d1(site, q):
        called.append(site)
        return {"url": "", "reason": "none"}
    monkeypatch.setattr(play, "LOOKUP", d1)
    monkeypatch.setattr(play, "_settings_on", lambda name: False)
    turn, host = Turn("play spider man trailer"), Host()
    await play.run(turn, host)
    assert called == ["youtube"] and turn.steps("app_read")[0]["result"] == "error"
    assert host.opened == [play.results_url("youtube", "spider man trailer")]


@pytest.fixture
def spotify(composio):
    composio.connect("spotify")
    composio.answers["SPOTIFY_SEARCH_FOR_ITEM"] = {"ok": True, "data": {"tracks": {"items": [
        {"type": "track", "id": TRACK, "uri": f"spotify:track:{TRACK}"}]}}}
    return composio


def _devices(kind, active=True):
    return {"ok": True, "data": {"devices": [{"id": "dev-1", "name": "Kitchen speaker" if kind != "Computer" else "Mac",
                                              "type": kind, "is_active": active}]}}


async def test_spotify_plays_on_this_computer_with_no_card_and_undo_pauses(spotify, monkeypatch):
    _no_d1(monkeypatch)
    spotify.answers["SPOTIFY_GET_AVAILABLE_DEVICES"] = _devices("Computer")
    turn, host = Turn("play blinding lights on spotify"), Host()
    await play.run(turn, host)
    played = [c for c in spotify.calls if c[0] == "SPOTIFY_START_RESUME_PLAYBACK"]
    assert played and played[0][1] == {"device_id": "dev-1", "uris": [f"spotify:track:{TRACK}"]}
    assert host.opened == [] and turn.of("confirm") == [] and spotify.said == [connected.PLAYING_ON]
    step = turn.steps("app_play")[0]
    assert step["result"] == "ok" and step["tier"] == "reversible" and turn.of("undo_ready")
    res = await act.run(turn, host, act.Action("app_play", {"device": "dev-1"}, undoing=True), "reversible")
    assert res.ok and spotify.calls[-1] == ("SPOTIFY_PAUSE_PLAYBACK", {"device_id": "dev-1"})


@pytest.mark.parametrize("card,played", [("confirm", True), ("cancel", False)])
async def test_another_device_asks_first_naming_it_on_the_card_only(spotify, monkeypatch, card, played):
    _no_d1(monkeypatch)
    spotify.answers["SPOTIFY_GET_AVAILABLE_DEVICES"] = _devices("Speaker")
    turn = Turn("play blinding lights on spotify", card=card)
    await play.run(turn, Host())
    cards = turn.of("confirm")
    assert len(cards) == 1 and cards[0]["summary"] == "Play on Kitchen speaker?"
    assert bool([c for c in spotify.calls if c[0] == "SPOTIFY_START_RESUME_PLAYBACK"]) is played
    assert "Kitchen" not in json.dumps(turn.tr.rec)  # the device's name: on the card only


async def test_no_active_device_opens_the_track_as_d1_does(spotify, monkeypatch):
    from backend.companion.platform import apps

    _no_d1(monkeypatch)
    monkeypatch.setattr(apps, "find_app", lambda name, os_name=None: None)
    spotify.answers["SPOTIFY_GET_AVAILABLE_DEVICES"] = _devices("Computer", active=False)
    turn, host = Turn("play blinding lights on spotify"), Host()
    await play.run(turn, host)
    assert host.opened == [f"https://open.spotify.com/track/{TRACK}"]
    assert not [c for c in spotify.calls if c[0] == "SPOTIFY_START_RESUME_PLAYBACK"]


# -- open an email or a Drive file --------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("open the email from Sam", ("gmail", "from:Sam")),
    ("open the latest mail from Priya in gmail", ("gmail", "from:Priya")),
    ("open the email about the invoice", ("gmail", 'subject:"invoice"')),
    ("open my budget file on drive", ("googledrive", "name contains 'budget'")),
    ("open budget 2026 from google drive", ("googledrive", "name contains 'budget 2026'")),
])
def test_open_words(text, want):
    assert words.connected_open(text) == want


@pytest.mark.parametrize("text", ["open youtube", "open the pdf from last week", "open my downloads", "send an email to Sam"])
def test_not_open_words(text):
    assert words.connected_open(text) is None


def test_the_router_uses_the_connected_account_only_when_it_is_connected(monkeypatch):
    monkeypatch.setattr(connected, "ready_cached", lambda s: s == "gmail")
    r = router.route(router.Request(text="open the email from Sam"))
    assert (r.profile, r.rule) == ("connected", "words:open_connected")
    assert router.route(router.Request(text="open my budget file on drive")).profile != "connected"
    monkeypatch.setattr(connected, "ready_cached", lambda s: False)
    assert router.route(router.Request(text="open the email from Sam")).profile != "connected"


def _gmail(n):
    return {"ok": True, "data": {"messages": [{"threadId": f"18c{i}aa{i}f00", "messageId": f"m{i}", "subject": SUBJECTS[i],
                                               "sender": "Sam <sam@example.com>"} for i in range(n)]}}


async def test_one_email_opens_straight_away(composio):
    composio.connect("gmail")
    composio.answers["GMAIL_FETCH_EMAILS"] = _gmail(1)
    turn, host = Turn("open the email from Sam"), Host()
    assert await connected.open_run(turn, host)
    assert host.opened == ["https://mail.google.com/mail/u/0/#all/18c0aa0f00"] and turn.of("confirm") == []
    assert composio.calls == [("GMAIL_FETCH_EMAILS", {"query": "from:Sam", "max_results": 5, "include_payload": False})]
    assert composio.said == [connected.OPENED["gmail"]]


async def test_several_go_to_the_picker_and_never_to_the_trace_a_model_or_the_task_file(composio, monkeypatch, tmp_path):
    from companion_replay import isolate_data_dir

    from backend.companion import brain, task_file

    isolate_data_dir(monkeypatch, tmp_path)
    models = []
    monkeypatch.setattr(brain, "complete", lambda *a, **k: models.append(a) or "", raising=False)
    composio.connect("gmail")
    composio.answers["GMAIL_FETCH_EMAILS"] = _gmail(3)
    turn, host = Turn("open the email from Sam", pick="choice_1"), Host()
    assert await connected.open_run(turn, host)
    card = turn.of("confirm")[0]
    assert [c["label"] for c in card["choices"]] == SUBJECTS and card["summary"] == "Which email?"
    assert host.opened == ["https://mail.google.com/mail/u/0/#all/18c1aa1f00"]
    kept = json.dumps(turn.tr.rec) + json.dumps(task_file.clean(turn.task.to_dict()))
    assert not any(s in kept for s in SUBJECTS) and "Zorvex" not in kept and "sam@example.com" not in kept
    assert models == []
    pick = turn.steps("pick")[0]
    assert pick["result"] == "picked" and pick["count"] == 3


async def test_the_picker_cancelled_opens_nothing(composio):
    composio.connect("gmail")
    composio.answers["GMAIL_FETCH_EMAILS"] = _gmail(2)
    turn, host = Turn("open the email from Sam", pick="cancel"), Host()
    assert await connected.open_run(turn, host)
    assert host.opened == [] and turn.tinfo["outcome"] == "cancelled"


async def test_nothing_found_says_so_by_code(composio):
    composio.connect("googledrive")
    composio.answers["GOOGLEDRIVE_FIND_FILE"] = {"ok": True, "data": {"files": []}}
    turn, host = Turn("open my budget file on drive"), Host()
    assert await connected.open_run(turn, host)
    assert host.opened == [] and composio.said == [connected.NOT_FOUND["googledrive"]]


async def test_a_drive_file_opens_by_its_own_link_only(composio):
    composio.connect("googledrive")
    composio.answers["GOOGLEDRIVE_FIND_FILE"] = {"ok": True, "data": {"files": [
        {"id": "x", "name": "Budget", "webViewLink": "https://evil.example/d/x"},
        {"id": "y", "name": "Budget 2026", "webViewLink": "https://docs.google.com/spreadsheets/d/y/edit"}]}}
    turn, host = Turn("open my budget file on drive"), Host()
    assert await connected.open_run(turn, host)
    assert host.opened == ["https://docs.google.com/spreadsheets/d/y/edit"]  # the other link was never a choice


async def test_open_not_connected_hands_back_to_files_with_no_composio_call(composio):
    turn = Turn("open the email from Sam")
    assert await connected.open_run(turn, Host()) is False and composio.calls == []



# -- review of #58: exactly the hosts an open needs, never the rest of google.com ------------------------------------------
@pytest.mark.parametrize("service,text,answer", [
    ("googledrive", "open my budget file on drive",
     {"ok": True, "data": {"files": [{"name": "Budget", "webViewLink": "https://docs.google.com/spreadsheets/d/y/edit"}]}}),
    ("gmail", "open the email from Sam", None),
])
async def test_an_open_seeds_exact_hosts_and_accounts_google_com_still_asks(composio, service, text, answer):
    from backend.companion import gate, scope

    composio.connect(service)
    composio.answers["GOOGLEDRIVE_FIND_FILE" if service == "googledrive" else "GMAIL_FETCH_EMAILS"] = answer or _gmail(1)
    turn, host = Turn(text, card="cancel"), Host()
    assert await connected.open_run(turn, host)
    assert len(host.opened) == 1 and turn.of("confirm") == []  # its own open passed in scope
    sc = turn.task.scope
    for url in ("https://accounts.google.com/signin", "https://myaccount.google.com/", "https://www.google.com/search?q=x"):
        assert not scope.covers(sc, "open", url), url
    res = await act.act(turn, host, act.Action("open_url", {"url": "https://accounts.google.com/signin"}),
                        profile="connected")
    assert res.status != "ok" and len(turn.of("confirm")) == 1 and len(host.opened) == 1  # asked; the user said no
    ok = "https://drive.google.com/drive/my-drive" if service == "googledrive" else "https://mail.google.com/mail/u/0/"
    assert scope.covers(sc, "open", ok)
    assert gate.targets("open_url", {"url": ok}) == [("open", ok)]
