"""Bugs the live run of 18 Dec 2026 found, each as it happened on the user's PC."""
import asyncio
import time

import pytest

from backend.agents import jobs
from backend.companion.engine import direct
from backend.companion.engine.lines import LineReader, answer
from backend.companion.engine.loop import live_question
from backend.companion.platform import media


def _read(text, size=7):
    r, out = LineReader(), []
    for i in range(0, len(text), size):
        out += r.feed(text[i:i + size])
    return out + r.flush()


def test_a_list_in_an_answer_is_one_answer():
    reply = 'done "Trains tomorrow:\n• 12310 Rajdhani, 17:10\n• 12394 Sampoorn Kranti, 17:30"\n'
    [line] = _read(reply)
    assert answer(line) == "Trains tomorrow:\n• 12310 Rajdhani, 17:10\n• 12394 Sampoorn Kranti, 17:30"


def test_quotes_code_marks_and_length_never_break_an_answer():
    assert answer('done "It means "Where is it?" (kahan hai; $5 & up)"') == 'It means "Where is it?" (kahan hai; $5 & up)'
    assert answer('done "Say \\"hello\\""') == 'Say "hello"'
    long = "a word " * 200
    assert answer(_read(f'done "{long}"\n')[0]) == long.strip()


def test_commands_are_still_one_line_each():
    assert _read('say "On it"\nclick @2 "Play"\ndone "Playing."\n') == ['say "On it"', 'click @2 "Play"', 'done "Playing."']
    assert _read('say "broken\nclick @2\n') == ['say "broken', "click @2"]  # only the answer runs over lines
    assert answer("click @2") == "" and answer('type @3 "done"') == ""


@pytest.mark.parametrize("q,live", [
    ("when is the next india match?", True), ("list trains from delhi to patna tomorrow with timings", True),
    ("weather in pune today", True), ("latest news headlines in india", True),
    ("cheapest flights from delhi to mumbai tomorrow", True), ("who is ratan tata", False),
    ("open the news on bbc", False), ("what's the price in this cell", False), ("book a flight to goa", False),
    ("compare flight prices and make a sheet", False), ("play match point on netflix", False)])
def test_what_is_only_a_live_question(q, live):
    assert live_question(q) is live


def test_the_card_gets_plain_text():
    md = ("**India** play [Sri Lanka](https://x.test/a).\n\n| Train | Time |\n| --- | --- |\n| 12310 | 17:10 |\n\n"
          "Sources:\nhttps://www.espn.com/a\nhttps://bbc.co.uk/b")
    out = jobs.card_text(md)
    assert "**" not in out and "|" not in out and "](" not in out and "• 12310 · 17:10" in out
    assert "Sources:" in out and "espn.com" in out
    assert jobs.card_text("Rain at 5.\nSources: imd.gov.in\n\nSources:\nhttps://imd.gov.in/x").count("Sources:") == 1


def test_the_card_search_keeps_its_not_available_line(monkeypatch):
    async def none(q, card=False):
        return jobs.SEARCH_UNAVAILABLE

    monkeypatch.setattr(jobs, "_oculiz_search", none)
    monkeypatch.setattr(jobs, "search_provider", lambda: "oculiz_ai")
    assert asyncio.run(jobs.search("x", card=True)) == jobs.SEARCH_UNAVAILABLE


class _P:
    def __init__(self, id, status):
        self.id, self.status = id, status

    def can(self, _what):
        return True


def test_forward_goes_to_the_player_just_used(monkeypatch):
    ps = [_P("Spotify.exe", "Paused"), _P("MSEdge", "Paused")]
    monkeypatch.setattr(media, "_used", {"id": "MSEdge", "at": time.monotonic()})
    assert media._pick(ps, "Spotify.exe", "forward").id == "MSEdge"
    assert media._pick(ps, "Spotify.exe", "play").id == "MSEdge"
    ps[0].status = "Playing"
    assert media._pick(ps, "Spotify.exe", "forward").id == "Spotify.exe"  # what is playing is still meant first


@pytest.mark.parametrize("words,kind,what", [
    ("open my downloads folder", "folder", "Downloads"), ("open downloads", "folder", "Downloads"),
    ("open the pictures folder", "folder", "Pictures"), ("open my videos", "folder", "Movies"),
    ("make it full screen", "window", "full screen"), ("full screen", "window", "full screen"),
    ("exit full screen", "window", "leave full screen"), ("maximize", "window", "maximize")])
def test_folders_and_full_screen_are_done_at_once(words, kind, what):
    [c] = direct.match(words)
    assert (c.kind, c.what) == (kind, what)


def test_a_folder_named_after_something_else_is_not_one_of_these():
    for words in ("open my goa trip folder", "open music", "open desktop"):
        got = direct.match(words)
        assert not got or got[0].kind != "folder", words
