"""Instant commands (terminal/instant.py): everyday requests done by code with no model call, and a Word
document from one model reply. Offline: nothing is opened or changed for real (tests/conftest.py)."""

from __future__ import annotations

import zipfile

import pytest

import context_harness as C
from backend.companion import flights, router
from backend.companion.platform import base, fake, mac, win
from backend.companion.terminal import instant, writing


@pytest.fixture(autouse=True)
def _no_flights_left_over(monkeypatch):
    flights.clear()
    monkeypatch.setattr(flights, "READ_S", 1.2)
    yield
    flights.clear()


@pytest.mark.parametrize("text,kind,site,what", [
    ("play tum hi ho on spotify", "play", "spotify", "tum hi ho"),
    ("Play fairytale in Spotify", "play", "spotify", "fairytale"),
    ("play the latest spider man trailer", "play", "youtube", "the latest spider man trailer"),
    ("can you play stranger things on netflix please", "play", "netflix", "stranger things"),
    ("watch the boys on prime video", "play", "prime", "the boys"),
    ("play music on spotify", "play", "spotify", ""),
    ("give me some t shirts from myntra", "shop", "myntra", "t shirts"),
    ("search amazon for usb c hub", "shop", "amazon", "usb c hub"),
    ("order biryani on zomato", "shop", "zomato", "biryani"),
])
def test_what_it_takes(text, kind, site, what):
    ask = instant.match(text)
    assert ask and (ask.kind, ask.site, ask.what) == (kind, site, what), ask


@pytest.mark.parametrize("text,kind,value", [
    ("pause", "media", "play-pause"), ("pause the video", "media", "play-pause"), ("next song", "media", "next"),
    ("volume up", "volume", "up"), ("increase the volume", "volume", "up"), ("set volume to 40", "volume", "40"),
    ("mute", "volume", "mute"), ("make it quieter", "volume", "down"),
    ("set brightness to 60", "brightness", "60"), ("dim the screen", "brightness", "down"),
])
def test_media_volume_and_brightness(text, kind, value):
    ask = instant.match(text)
    assert ask and (ask.kind, ask.value) == (kind, value), ask


@pytest.mark.parametrize("text", [
    "how do I play a song on spotify", "play this video", "play it on youtube", "play my liked songs on spotify",
    "find my amazon invoice from amazon", "show me my orders on amazon", "get the receipt from flipkart",
    "cancel my flight from delhi to patna tomorrow", "what is a flight simulator", "mute this chat",
    "pause my automation", "next", "skip", "resume", "set the volume to 400", "write an email to Asha about the meeting",
    "what does this button do", "open my downloads folder",
])
def test_what_it_leaves_alone(text):
    assert instant.match(text) is None


def test_the_executor_keeps_flights_and_shopping_while_it_is_on():
    for text in ("cheapest flight from delhi to patna tomorrow", "search amazon for usb c hub"):
        assert router.route(router.Request(text=text)).rule == "words:instant"
        assert router.route(router.Request(text=text, autopilot=True)).rule != "words:instant"
    assert router.route(router.Request(text="volume up", autopilot=True)).rule == "words:instant"


def _run(monkeypatch, text, replies=()):
    turns, home, rec = C.run_script({"turns": [{"text": text, "replies": list(replies)}]}, monkeypatch,
                                    dialect="powershell")
    return turns[0], home, rec


@pytest.mark.parametrize("text,url,said", [
    ("play tum hi ho on spotify", "https://open.spotify.com/search/tum%20hi%20ho", "Pick the one you want"),
    ("play stranger things on netflix", "https://www.netflix.com/search?q=stranger+things", "Netflix"),
    ("give me some t shirts from myntra", "https://www.myntra.com/t-shirts?rawQuery=t%20shirts", "budget or brand"),
    ("Open Skyscanner link", "https://www.skyscanner.co.in", "Skyscanner"),
])
def test_opens_with_no_model(monkeypatch, text, url, said):
    turn, home, rec = _run(monkeypatch, text)
    try:
        assert not turn.calls and said in turn.said, turn.said
        assert [a for argv in rec.opened for a in argv if str(a).startswith("http")] == [url], rec.opened
    finally:
        C.cleanup(home)


# Names read off a real Google Flights page, Delhi to Patna (2026-12-11).
def _name(price, airline, dep, arr, dur, day):
    return (f"From {price} Indian rupees. Nonstop flight with {airline}. Leaves Indira Gandhi International Airport "
            f"at {dep} on Saturday, {day} and arrives at Jay Prakash Narayan International Airport at {arr} on "
            f"Saturday, {day}. Total duration {dur}.   Select flight")


def _page(day):
    d = f"{day:%B} {day.day}"
    rows = [(8170, "IndiGo", "11:05\u202fAM", "12:40\u202fPM", "1 hr 35 min"),
            (8444, "Air India Express", "9:25 AM", "11:10 AM", "1 hr 45 min"),
            (7750, "IndiGo", "7:40 PM", "9:15 PM", "1 hr 35 min"),
            (8642, "Air India", "1:40 PM", "3:10 PM", "1 hr 30 min"),
            (8695, "IndiGo", "6:20 AM", "8:00 AM", "1 hr 40 min"),
            (9324, "Air India", "10:00 AM", "11:40 AM", "1 hr 40 min")]
    return [_name(*r, d) for r in rows] + [_name(*rows[0], d), "Cheapest from 7750 Indian rupees"]


def _tomorrow():
    import datetime

    from backend.companion.autopilot.recipes import dates

    return dates.ist_today() + datetime.timedelta(days=1)


def test_the_page_names_are_read_into_flights_cheapest_first():
    day = _tomorrow()
    found = flights.parse(_page(day), day)
    assert [(f.price, f.airline, f.dep) for f in found[:3]] == [
        (7750, "IndiGo", "7:40 PM"), (8170, "IndiGo", "11:05 AM"), (8444, "Air India Express", "9:25 AM")]
    assert len(found) == 6  # the repeated row once, the summary line not at all
    assert flights.parse(_page(day), day.replace(year=day.year + 1, month=1, day=1)) == []  # another day's page


@pytest.mark.parametrize("text,rows", [
    ("cheapest flight for tomorrow from delhi to patna", 5), ("show me 3 flights from delhi to patna tomorrow", 3),
    ("find the top 8 flights from delhi to patna tomorrow", 8),
])
def test_how_many_flights(text, rows):
    assert instant.match(text).kind == "flight" and flights.count(text) == rows


def test_flights_come_back_as_a_card_with_no_model(monkeypatch):
    day = _tomorrow()
    seen = []
    for cls in (base.NoPlatform, fake.FakePlatform, mac.MacPlatform, win.WinPlatform):  # whichever the harness installs
        monkeypatch.setattr(cls, "page_lines",
                            lambda self, title, needle, timeout=3.0: seen.append(title) or _page(day))
    cards = []
    turns, home, rec = C.run_script({"turns": [{"text": "cheapest flight for tomorrow from delhi to patna"},
                                               {"text": "open it"}]}, monkeypatch, dialect="powershell",
                                    setup=None)
    try:
        first, again = turns
        urls = [a for argv in rec.opened for a in argv if str(a).startswith("http")]
        assert not first.calls and not again.calls
        assert len(urls) == 2 and urls[0] == urls[1] and "DEL%20to%20PAT%20on%20" + day.isoformat() in urls[0], urls
        assert "IndiGo at ₹7,750, leaving 7:40 PM" in first.said, first.said
        cards = [e for e in first.events if e.get("type") == "mark" and e.get("kind") == "card"]
        assert len(cards) == 1 and len(cards[0]["lines"]) == 5 and cards[0]["title"].endswith("Google Flights")
        assert cards[0]["lines"][0] == "₹7,750 · IndiGo · 7:40 PM → 9:15 PM · 1 hr 35 min, nonstop"
        assert seen[0] == ("Google Flights", "Patna")
    finally:
        C.cleanup(home)


def test_a_list_that_cannot_be_read_is_said_so(monkeypatch):
    turn, home, _ = _run(monkeypatch, "cheapest flight from delhi to patna tomorrow")
    try:
        assert "couldn't read the list" in turn.said and "₹" not in turn.said, turn.said
        assert not [e for e in turn.events if e.get("kind") == "card"]
    finally:
        C.cleanup(home)


def test_open_it_means_the_flights_only_after_their_card():
    assert router.route(router.Request(text="open it")).rule != "words:instant"
    assert router.route(router.Request(text="open it", results=True)).rule == "words:instant"


def test_a_document_is_one_model_call_and_a_real_word_file(monkeypatch):
    reply = "Why India lost\n\n" + "\n\n".join(["India’s batting slowed after a quick start. " * 12] * 3)
    turn, home, rec = _run(monkeypatch, "write a 300 word essay on why india lost the 2023 wc final in word", [reply])
    try:
        assert len(turn.calls) == 1 and turn.calls[0]["max_tokens"] == writing.MAX_TOKENS
        made = home / "Documents" / "Why India lost.docx"
        xml = zipfile.ZipFile(made).read("word/document.xml").decode("utf-8")
        assert "India's batting slowed" in xml or "India&apos;s batting slowed" in xml
        assert any("Why India lost.docx" in str(a) for argv in rec.opened for a in argv), rec.opened
        assert "252 words, short of the 300" in turn.said, turn.said  # it says how long it really is
    finally:
        C.cleanup(home)


def test_a_reply_that_is_not_a_document_makes_no_file(monkeypatch):
    turn, home, _ = _run(monkeypatch, "write a 500 word essay on cricket", ["I can't help with that."])
    try:
        assert "couldn't write it" in turn.said and not list(home.rglob("*.docx"))
    finally:
        C.cleanup(home)


# -- the Mac's page reader (flights.py): same answer as the Windows one, through Accessibility ---------------------------
def test_mac_reads_flight_names_from_the_matching_window(monkeypatch):
    from backend.companion.platform.mac import MacPlatform

    p = object.__new__(MacPlatform)
    p.src = type("Src", (), {"dock_frame": staticmethod(lambda: None)})()
    wins = type("W", (), {"stack": [{"hwnd": 1, "title": "Notes", "rect": [0, 0, 5, 5]},
                                    {"hwnd": 2, "title": "Flights to Mumbai | Google Flights", "rect": [0, 0, 9, 9]}]})()
    monkeypatch.setattr(p, "windows", lambda *a, **k: wins)
    monkeypatch.setattr(p, "snapshot", lambda w, area, timeout=0.9, keep_unnamed=False: [
        {"name": "From 7750 Indian rupees. Nonstop flight with IndiGo. Select flight"}, {"name": "Search"}]
        if w["hwnd"] == 2 else [{"name": "Select flight"}])
    assert p.page_lines(("Google Flights", "Mumbai"), "Select flight") == [
        "From 7750 Indian rupees. Nonstop flight with IndiGo. Select flight"]
    assert p.page_lines(("Google Flights", "Goa"), "Select flight") == []


def test_mac_page_reader_never_reads_a_recorded_source():
    from backend.companion.platform.mac import MacPlatform

    p = object.__new__(MacPlatform)
    p.src = object()  # no dock_frame: a recorded source
    assert p.page_lines(("Google Flights",), "Select flight") == []
