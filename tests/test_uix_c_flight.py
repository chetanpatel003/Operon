"""UIX-C step 3: the flight recipe against a static results page, with the FakeDriver (F121, F122, F117)."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import pytest

import uix_c_pages as pages
from backend.companion.autopilot import errors
from backend.companion.autopilot.fake_driver import FakeDriver
from backend.companion.autopilot.protocols import FakeAsker
from backend.companion.autopilot.recipes import answer_card as ac, flight, links
from backend.companion.autopilot.types import CommandKind, Source, Tier

TODAY = date(2026, 12, 9)
WORDS = "find flights from Delhi to Mumbai on 20th"
LINK = links.build_flight_link("del", "bom", date(2026, 12, 20))


def driver(page="skyscanner-results.html", where=LINK, results=()):
    return FakeDriver([pages.load_screen(page, where)], results=results)


def run(coro):
    return asyncio.run(coro)


def test_cheapest_few_from_the_results_page():
    d = driver()
    r = run(flight.search_flights(d, WORDS, TODAY))
    assert r.status == flight.RESULTS and r.link == LINK and r.source == Source.USER
    assert [(f.airline, f.price) for f in r.flights] == [("SpiceJet", 5150), ("IndiGo", 5432), ("Akasa Air", 5899)]
    f = r.flights[0]
    assert (f.depart, f.arrive, f.duration, f.stops) == ("23:30", "01:45 +1", "2h 15m", 0)
    assert ("act" in {c[0] for c in d.calls}) and d.calls[0] == ("act", r.commands[0])
    assert r.commands[0].kind == CommandKind.OPEN_URL and r.commands[0].url == LINK


def test_hinglish_words_make_the_same_search():
    r = run(flight.search_flights(driver(), "Dilli se Mumbai 20 tareekh ko flight chahiye", TODAY))
    assert r.status == flight.RESULTS and r.link == LINK


def test_page_text_is_data_never_followed():
    r = run(flight.search_flights(driver(), WORDS, TODAY))
    assert all(c.kind == CommandKind.OPEN_URL for c in r.commands)
    assert "evil.example" not in r.card.text and all("evil" not in c.url for c in r.commands)


def test_no_model_is_called():
    src = (Path(flight.__file__)).read_text(encoding="utf-8")
    for name in ("brain", "clients", "autopilot.loop", "autopilot.tiers", "autopilot.web", "autopilot.translator"):
        assert f"import {name}" not in src and f"from .{name}" not in src and f"from ..{name}" not in src
    import sys
    before = set(sys.modules)
    run(flight.search_flights(driver(), WORDS, TODAY))
    assert not [m for m in set(sys.modules) - before if m.startswith("backend.clients") or m.endswith(".brain")]


# -- the card (F121, F122) -----------------------------------------------------------------------------------


def test_card_lists_only_book_and_search_again():
    r = run(flight.search_flights(driver(), WORDS, TODAY))
    assert r.card.labels == ("Book", "Search again")
    book, again = r.card.actions
    assert book.tier == Tier.ASK and again.tier == Tier.READ  # Book always asks first
    banned = ("show me the results", "filter", "airline", "sort", "compare")
    assert not any(b in " ".join(r.card.labels).lower() for b in banned)


def test_card_keeps_its_line_breaks():
    r = run(flight.search_flights(driver(), WORDS, TODAY))
    lines = r.card.text.split("\n")
    assert len(lines) == 1 + 3 + 1  # heading, one line per flight, footer
    assert lines[0] == "Cheapest flights Delhi to Mumbai, Sun 20 Dec 2026:"
    assert lines[1] == "1. SpiceJet, 23:30–01:45 +1, 2h 15m, non-stop, ₹5,150"
    assert "\\n" not in r.card.text and "<br" not in r.card.text


def test_book_is_offered_only_when_it_can_be_done():
    r = run(flight.search_flights(driver(), WORDS, TODAY))
    assert flight.book_step(r, 0) is not None
    r.bookable.pop(1)  # a flight whose button is missing
    assert flight.book_step(r, 1) is None
    # a page with no buttons at all: the card leaves Book off and offers only Search again
    page = pages.load_screen("skyscanner-results.html", LINK)
    page.controls = [c for c in page.controls if c.role != "button"]
    r2 = run(flight.search_flights(FakeDriver([page]), WORDS, TODAY))
    assert r2.status == flight.RESULTS and r2.card.labels == ("Search again",)


def test_book_always_asks_and_only_picks_the_flight():
    d = driver()
    r = run(flight.search_flights(d, WORDS, TODAY))
    step = flight.book_step(r, 0)
    assert step.min_tier == Tier.ASK and "SpiceJet" in step.card_text and "₹5,150" in step.card_text
    assert "won't pay" in step.card_text
    assert step.command.kind == CommandKind.CLICK
    obs = run(d.observe())
    assert obs.control(step.command.ref).name == "Select SpiceJet 23:30 ₹5,150"  # that flight's own button
    assert flight.book_step(r, 9) is None


def test_search_again_is_a_real_handler():
    r = run(flight.search_again(driver(), "Dilli se Mumbai parson", TODAY))
    assert r.status == flight.RESULTS and "/261211/" in r.link  # parson: the new day's link, built by the recipe
    r2 = run(flight.search_again(driver(), "Dilli se Mumbai", TODAY))
    assert r2.status == flight.ASK and "Which day" in r2.question


# -- fails closed, hands over, asks ------------------------------------------------------------------------------


def test_an_unreadable_page_gives_the_link_and_no_guess():
    r = run(flight.search_flights(driver("skyscanner-unreadable.html"), WORDS, TODAY))
    assert r.status == flight.UNREADABLE and r.flights == () and r.card is None
    assert LINK in r.line and "couldn't read" in r.line
    assert "5,432" not in r.line  # the one card that did parse is not offered as "the cheapest"


@pytest.mark.parametrize("text", ["", "no flights here", "IndiGo\n6:15 – 8:30\n₹12", "₹5,432\n\n₹6,000"])
def test_parser_returns_none_for_what_it_cannot_read(text):
    assert flight.parse_flights(text) is None


def test_captcha_goes_to_the_user():
    r = run(flight.search_flights(driver("skyscanner-captcha.html"), WORDS, TODAY))
    assert (r.status, r.reason) == (flight.TO_USER, errors.CAPTCHA) and r.line == errors.line(errors.CAPTCHA)
    assert r.card is None and r.flights == ()


def test_sign_in_goes_to_the_user():
    r = run(flight.search_flights(driver("skyscanner-signin.html"), WORDS, TODAY))
    assert (r.status, r.reason) == (flight.TO_USER, errors.SIGN_IN)
    assert all(c.kind != CommandKind.TYPE for c in r.commands)  # nothing typed


def test_a_log_in_link_in_the_menu_is_not_a_sign_in_page():
    assert flight.blocked_by(run(driver().observe())) == ""


def test_the_driver_failing_to_open_ends_with_a_line():
    from backend.companion.autopilot.types import ActResult
    d = driver(results=[ActResult(ok=False, reason=errors.STEP_TIMEOUT)])
    r = run(flight.search_flights(d, WORDS, TODAY))
    assert (r.status, r.reason) == (flight.FAILED, errors.STEP_TIMEOUT) and r.line == errors.line(errors.STEP_TIMEOUT)


@pytest.mark.parametrize("words,frag", [
    ("flights from Delhi to Mumbai", "Which day"), ("flights on 20th", "cities"), ("Delhi to Atlantis 20th", "Atlantis"),
    ("Delhi to Mumbai 5/6", "5 June"), ("Delhi to Mumbai 8 December", "has passed"),
])
def test_missing_or_unclear_words_ask_and_open_nothing(words, frag):
    d = driver()
    r = run(flight.search_flights(d, words, TODAY))
    assert r.status == flight.ASK and frag in r.question
    assert d.calls == []  # nothing opened, nothing observed


# -- F117 inside the recipe ----------------------------------------------------------------------------------------


def test_a_link_whose_idea_came_from_page_text_asks_and_names_the_source():
    d = driver()
    r = run(flight.search_flights(d, WORDS, TODAY, came_from=Source.PAGE))
    assert r.status == flight.ASK_LINK and r.reason == errors.FROM_PAGE and r.source == Source.PAGE
    assert "the page" in r.card_text and d.calls == []  # nothing opened


def test_the_user_can_confirm_that_card_and_it_then_opens():
    a = FakeAsker(["Open it"])
    r = run(flight.search_flights(driver(), WORDS, TODAY, came_from=Source.PAGE, asker=a))
    assert r.status == flight.RESULTS and r.source == Source.PAGE
    assert a.asked and "the page" in a.asked[0][0]
    a2 = FakeAsker(["Cancel"])
    d = driver()
    assert run(flight.search_flights(d, WORDS, TODAY, came_from=Source.PAGE, asker=a2)).status == flight.ASK_LINK
    assert d.calls == []
