"""UIX-C step 2: places, dates, the link builder and whose a link is (F117)."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from backend.companion.autopilot import errors
from backend.companion.autopilot.recipes import dates, links, places
from backend.companion.autopilot.types import Source

TODAY = date(2026, 12, 9)  # a Wednesday


@pytest.mark.parametrize("words,o,d", [
    ("find flights from Delhi to Mumbai", "del", "bom"),
    ("flight from New Delhi to Goa", "del", "goi"),
    ("Delhi to Mumbai", "del", "bom"),
    ("DEL to BOM", "del", "bom"),
    ("Bombay to Bangalore", "bom", "blr"),
    ("from Madras to Calcutta", "maa", "ccu"),
    ("Dilli se Mumbai ki flight chahiye", "del", "bom"),
    ("Mumbai jaana hai Delhi se", "del", "bom"),
    ("Pune se Vizag", "pnq", "vtz"),
    ("mujhe Bengaluru jana hai Dilli se", "del", "blr"),
    ("book me a ticket to Goa from Chennai", "maa", "goi"),
])
def test_routes_in_english_and_hinglish(words, o, d):
    r = places.extract_route(words)
    assert (r.origin, r.destination, r.ask) == (o, d, "")


@pytest.mark.parametrize("words", [
    "from Pune to Atlantis", "Atlantis se Pune", "flights to Mumbai", "flights from Delhi", "flights somewhere",
    "Delhi to Delhi", "Delhi se Mumbai aur Pune",
])
def test_unknown_missing_or_unclear_places_ask(words):
    r = places.extract_route(words)
    assert r.ask and not (r.origin and r.destination)


def test_an_unknown_place_is_named_and_never_guessed():
    r = places.extract_route("flights from Pune to Atlantis")
    assert r.unknown == ("atlantis",) and "Atlantis" in r.ask


@pytest.mark.parametrize("words,expect", [
    ("on 20th", date(2026, 12, 20)),
    ("20 tareekh ko", date(2026, 12, 20)),
    ("the 9th", date(2026, 12, 9)),
    ("on the 5th", date(2027, 1, 5)),  # no month, the 5th has passed: next such day
    ("31st", date(2026, 12, 31)),
    ("today", TODAY),
    ("aaj", TODAY),
    ("tomorrow", date(2026, 12, 10)),
    ("kal", date(2026, 12, 10)),
    ("parson", date(2026, 12, 11)),
    ("day after tomorrow", date(2026, 12, 11)),
    ("friday", date(2026, 12, 11)),
    ("next monday", date(2026, 12, 14)),
    ("Wednesday", date(2026, 12, 16)),  # today is Wednesday: the next one
    ("shukravar ko", date(2026, 12, 11)),
    ("20 December", date(2026, 12, 20)),
    ("20th dec", date(2026, 12, 20)),
    ("december 25th", date(2026, 12, 25)),
    ("3 jan", date(2027, 1, 3)),
    ("12 January 2027", date(2027, 1, 12)),
    ("25/12", date(2026, 12, 25)),  # 25 can't be a month: the day is clear
    ("2026-12-20", date(2026, 12, 20)),
    ("20-12-2026", date(2026, 12, 20)),
])
def test_dates(words, expect):
    r = dates.parse_date(words, TODAY)
    assert (r.date, r.ask) == (expect, "")


@pytest.mark.parametrize("words", [
    "", "sometime next week", "5/6", "03/04", "8 December", "8 December 2026", "31 feb", "40th", "32 tareekh ko",
    "20 dec or 22 dec", "29 feb", "20 December 2029", "tomorrow or friday", "13/13",
])
def test_past_vague_invalid_or_ambiguous_dates_ask(words):
    r = dates.parse_date(words, TODAY)
    assert r.date is None and r.ask


def test_an_ambiguous_date_names_both_readings():
    assert "5 June 2027" in dates.parse_date("5/6", TODAY).ask and "6 May 2027" in dates.parse_date("5/6", TODAY).ask


def test_today_is_taken_in_ist():
    # 20:00 UTC on 8 Dec is 01:30 IST on 9 Dec
    assert dates.ist_today(datetime(2026, 12, 8, 20, 0, tzinfo=timezone.utc)) == date(2026, 12, 9)
    assert dates.ist_today(datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)) == date(2026, 12, 8)


# -- the builder ------------------------------------------------------------------------------------------------


def test_flight_link_is_exactly_the_agreed_shape():
    assert links.build_flight_link("DEL", "bom", date(2026, 12, 20)) == (
        "https://www.skyscanner.co.in/transport/flights/del/bom/261220/?adultsv2=1&cabinclass=economy&rtn=0")


@pytest.mark.parametrize("o,d", [("delhi", "bom"), ("del", "del"), ("", "bom"), ("d3l", "bom")])
def test_flight_link_refuses_bad_codes(o, d):
    with pytest.raises(links.BadLinkData):
        links.build_flight_link(o, d, TODAY)


def test_search_links():
    assert links.build_search_link("YouTube", "lofi beats") == "https://www.youtube.com/results?search_query=lofi+beats"
    assert links.build_search_link("amazon.in", "usb c cable") == "https://www.amazon.in/s?k=usb+c+cable"
    for bad in (("nosuchsite", "x"), ("amazon", ""), ("amazon", "x" * 101)):
        with pytest.raises(links.BadLinkData):
            links.build_search_link(*bad)


# -- whose link is it (F117) -------------------------------------------------------------------------------------

WORDS = "flights from Delhi to Mumbai on 20th"


def flight_url(o="del", d="bom", ymd="261220"):
    return f"https://www.skyscanner.co.in/transport/flights/{o}/{d}/{ymd}/?adultsv2=1&cabinclass=economy&rtn=0"


def test_a_link_built_from_the_users_words_is_theirs():
    c = links.check_link(flight_url(), WORDS, TODAY)
    assert (c.source, c.ask) == (Source.USER, False)
    built = links.build_flight_link("del", "bom", date(2026, 12, 20))
    assert not links.check_link(built, "Dilli se Mumbai 20 tareekh", TODAY).ask


@pytest.mark.parametrize("url", [
    flight_url(o="pnq"), flight_url(d="blr"), flight_url(ymd="261221"),  # a piece the user never said
    "https://www.skyscanner.co.in/transport/flights/del/bom/?x=1",
    "https://evil.example/transport/flights/del/bom/261220/",
    "http://www.skyscanner.co.in/transport/flights/del/bom/261220/",
    "https://www.skyscanner.co.in.evil.example/transport/flights/del/bom/261220/",
])
def test_a_link_with_data_not_in_the_users_words_asks_and_names_the_source(url):
    c = links.check_link(url, WORDS, TODAY)
    assert c.ask and c.reason == errors.FROM_PAGE and c.source == Source.PAGE
    assert "the page" in c.card_text and "not from you" in c.card_text


def test_a_link_whose_idea_came_from_page_text_asks_even_if_the_data_matches():
    c = links.check_link(flight_url(), WORDS, TODAY, came_from=Source.PAGE)
    assert c.ask and c.reason == errors.FROM_PAGE and "the page" in c.card_text
    assert "www.skyscanner.co.in" in c.card_text  # the host only
    s = links.check_link(flight_url(), WORDS, TODAY, came_from=Source.SCREEN)
    assert s.ask and "the screen" in s.card_text


def test_the_card_names_the_host_never_the_whole_link():
    c = links.check_link("https://x.example/a?token=SECRET&q=1", "hello", TODAY)
    assert "x.example" in c.card_text and "SECRET" not in c.card_text


def test_search_link_ownership():
    ok = links.build_search_link("youtube", "lofi beats")
    assert not links.check_link(ok, "search youtube for lofi beats", TODAY).ask
    assert links.check_link(ok, "search youtube for jazz", TODAY).ask  # words the user never said
    assert links.check_link("https://www.youtube.com/results?search_query=lofi+beats&x=1", "lofi beats", TODAY).ask is False
    assert links.check_link("https://example.com/search?q=lofi", "lofi", TODAY).ask  # an unknown site
