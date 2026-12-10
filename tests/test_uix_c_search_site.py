"""UIX-C step 4: the generic "search a site" recipe, with the FakeDriver."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

import uix_c_pages as pages
from backend.companion.autopilot import errors
from backend.companion.autopilot.fake_driver import FakeDriver
from backend.companion.autopilot.protocols import FakeAsker
from backend.companion.autopilot.recipes import links, search_site as ss
from backend.companion.autopilot.types import CommandKind, Source

TODAY = date(2026, 12, 9)
LINK = links.build_search_link("youtube", "lofi beats")


def driver(page="search-results.html"):
    return FakeDriver([pages.load_screen(page, LINK)])


def run(c):
    return asyncio.run(c)


@pytest.mark.parametrize("words,site,q", [
    ("search youtube for lofi beats", "youtube", "lofi beats"),
    ("Search on Amazon for usb c cable", "amazon", "usb c cable"),
    ("find lofi beats on youtube", "youtube", "lofi beats"),
    ("youtube pe lofi beats search karo", "youtube", "lofi beats"),
    ("amazon par usb c cable dhundo", "amazon", "usb c cable"),
    ("lofi beats youtube pe", "youtube", "lofi beats"),
])
def test_site_and_words_from_the_users_own_words(words, site, q):
    r = ss.extract_search(words)
    assert (r.site, r.query, r.ask) == (site, q, "")


@pytest.mark.parametrize("words", ["search lofi beats", "search for something", "hello", "search example.com for cats"])
def test_unknown_site_or_missing_words_ask(words):
    assert ss.extract_search(words).ask


def test_searches_and_reads_the_results():
    d = driver()
    r = run(ss.search_site(d, "search youtube for lofi beats", TODAY))
    assert r.status == ss.RESULTS and r.link == LINK and r.source == Source.USER
    assert r.commands[0].kind == CommandKind.OPEN_URL
    assert r.results[0] == "Lofi Hip Hop Radio - beats to relax/study to — Lofi Girl · 24K watching · LIVE"
    lines = r.card.text.split("\n")
    assert lines[0] == 'Top results for "lofi beats" on youtube.com:' and lines[1].startswith("1. Lofi Hip Hop")
    assert r.card.labels == ("Search again",)  # nothing it can't do


def test_page_text_is_shown_as_text_never_followed():
    r = run(ss.search_site(driver(), "search youtube for lofi beats", TODAY))
    assert all(c.kind == CommandKind.OPEN_URL and "evil" not in c.url for c in r.commands)


def test_captcha_and_sign_in_go_to_the_user():
    for page, code in (("skyscanner-captcha.html", errors.CAPTCHA), ("skyscanner-signin.html", errors.SIGN_IN)):
        r = run(ss.search_site(driver(page), "search youtube for lofi beats", TODAY))
        assert (r.status, r.reason) == (ss.TO_USER, code)


def test_unreadable_results_give_the_link():
    page = pages.load_screen("search-results.html", LINK)
    page.data_text = "Lofi"
    r = run(ss.search_site(FakeDriver([page]), "search youtube for lofi beats", TODAY))
    assert r.status == ss.UNREADABLE and LINK in r.line and r.results == ()


def test_a_link_from_page_text_asks_and_names_the_source():
    d = driver()
    r = run(ss.search_site(d, "search youtube for lofi beats", TODAY, came_from=Source.PAGE))
    assert r.status == ss.ASK_LINK and "the page" in r.card_text and d.calls == []
    ok = run(ss.search_site(driver(), "search youtube for lofi beats", TODAY, came_from=Source.PAGE,
                            asker=FakeAsker(["Open it"])))
    assert ok.status == ss.RESULTS


def test_missing_words_open_nothing():
    d = driver()
    assert run(ss.search_site(d, "search the web", TODAY)).status == ss.ASK and d.calls == []
