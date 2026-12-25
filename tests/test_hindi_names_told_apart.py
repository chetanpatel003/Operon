"""Bugs 140 to 142: a vowel sign of Hindi (Thai, Arabic, ...) is no \\w, so "रमेश" and "रमा" were read as one name: the
check that the open chat is the right person's took one for the other, a search link in Hindi the user never said was
theirs, and "राम" was said in "रामा". Every reader here may only ask more than before: the old rule is kept below and
compared. Made-up names, fakes only."""

from __future__ import annotations

import datetime
import itertools
import re
from urllib.parse import quote_plus

import pytest

from backend.companion import commits
from backend.companion.autopilot import scope
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.recipes import links
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation, Tier
from backend.companion.autopilot import tiers
from backend.companion.engine import asked_send, modes
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.same_name import visible
from tests.engine_fakes import DirectActor, RecHost

APART = [("रमेश", "रमा"), ("रमा", "रमेश"), ("कमला", "कमल"), ("कमल", "कमला"), ("सीता", "सोता"), ("राम", "रामा"),
         ("मोहन", "मोहिनी"), ("กาน", "กานต์"), ("مُحمد", "مَحمد"), ("சீதா", "சோதா")]


def old_fold(s):
    return " ".join(re.findall(r"\w+", visible(s).casefold()))


def old_said(value, text):
    fold = lambda s: re.sub(r"\s+", " ", (s or "").casefold()).strip()  # noqa: E731
    v, t = fold(value), fold(text)
    tail = r"(?:st|nd|rd|th)?(?![\w])" if v.isdigit() else r"(?![\w])"
    return bool(v) and re.search(r"(?<![\w])" + re.escape(v) + tail, t) is not None


def old_named(words, person, text):
    rest = re.sub(re.escape(text), " ", words, count=1, flags=re.I) if text else words
    full = old_fold(person)
    first = full.split(" ")[0] if full else ""
    return bool(first) and first not in asked_send._NOT_A_NAME and len(first) > 1 \
        and (old_said(full, rest) or old_said(first, rest))


# -- a whole send, chats made up ----------------------------------------------------------------------------------------
async def send(to, chat, rows=()):
    """(cards, was Send pressed) for "send hi to <to>" with <chat>'s chat open and <rows> in the list. The user says no."""
    modes.set_consent(Mode.DRIVE, True)
    try:
        d = FakeDriver([Screen("s", [
            FakeControl("textbox", f"Type a message to {chat}", state=frozenset({"focused"}), box=(300, 700, 400, 40)),
            FakeControl("button", "Send", box=(720, 700, 40, 40)),
            *[FakeControl("listitem", r, box=(0, 60 * i, 200, 50)) for i, r in enumerate(rows)]],
            where="WhatsApp", title="WhatsApp")], lane=Lane.DESKTOP)
        host, actor = RecHost(confirm=False), DirectActor(d)
        res = await Engine(goal=f"send hi to {to} on whatsapp", driver=d, host=host, actor=actor, mode=Mode.DRIVE,
                           planner=ScriptedPlanner(['type @1 "hi"\nclick @2\n', 'done "Sent"\n'])).run()
        return host.cards, res.outcome
    finally:
        modes.set_consent(Mode.DRIVE, False)


@pytest.mark.parametrize("to, chat", APART)
async def test_another_persons_chat_always_asks(every_card, to, chat):
    assert await send(to, chat) == ([f'Send "hi" to {chat}?'], "declined")


async def test_two_people_of_one_first_name_ask(every_card):
    cards, _ = await send("रमेश", "रमेश शर्मा", ["रमेश शर्मा 10:02 ok", "रमेश वर्मा 09:00 ok"])
    assert cards == ['Send "hi" to रमेश शर्मा?']


@pytest.mark.parametrize("to, chat", [("Tarun", "Tarun Mehra"), ("कमल", "कमल"), ("रमेश", "रमेश"), ("Sam", "Sam ❤️"),
                                      ("Иван", "Иван Петров"), ("José", "José Ruiz"), ("สมชาย", "สมชาย")])
async def test_the_right_person_is_as_before(every_card, to, chat):
    assert await send(to, chat) == ([], "done")


@pytest.mark.parametrize("to, chat", [*APART, ("रमेश", "रमेश"), ("Tarun", "Tarun Mehra")])
async def test_with_the_real_apps_cards_every_send_asks_and_names_the_open_chat(monkeypatch, to, chat):
    monkeypatch.setattr(commits, "ONLY", True)
    assert (await send(to, chat))[0] == [f'Send "hi" to {chat}?']


# -- 140, the pieces ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("a, b", APART)
def test_a_name_is_not_another_with_other_signs(a, b):
    assert not asked_send.named_in(f"send hi to {a}", b, "hi")
    assert not asked_send._is(f"{b} 10:02 ok", a) and asked_send._is(f"{a} 10:02 ok", a)


@pytest.mark.parametrize("name", ["❤️", "🔥🔥", "...", "", " ", "\u200e", "ा"])
def test_a_name_with_no_letters_is_nobodys(name):
    for other in ("❤️", "🔥🔥", "", "Sam", "सीता"):
        assert not asked_send._is(other, name) and not asked_send._is(name, other)
        assert not asked_send.named_in(f"send hi to {other}", name, "")


def test_a_box_holding_other_words_is_not_what_was_typed():
    box = Control(1, "textbox", "Type a message to Tarun", value="सोता")
    obs = Observation(Lane.DESKTOP, (box, Control(2, "button", "Send")), where="WhatsApp")
    msg = asked_send.reading(Command(CommandKind.CLICK, ref=2), obs.control(2), obs, asked_send.Typed("सीता", box))
    assert msg is None or not msg.own


def test_a_box_for_a_person_is_still_a_chat():
    """to_someone skips the quick question and asks: a stricter name there would have asked less."""
    for a, b in APART:
        if old_named(f"send hi to {a}", b, ""):
            assert asked_send.to_someone(f"Message {b}", f"send hi to {a}", None)


# -- 142: what the user said ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value, text", [("राम", "रामा को भेजो"), ("कमल", "कमला को लिखो"), ("กานต", "กานต์"),
                                         ("सीत", "सीता को भेजो")])
def test_part_of_a_word_is_not_said(value, text):
    assert old_said(value, text) and not scope.said(value, text) and not scope.build(text).user_said(value)


@pytest.mark.parametrize("value, text, yes", [
    ("सीता", "सीता को भेजो", True), ("राम", "राम, रामा नहीं", True), ("राम", "रामा और राम", True),
    ("सीता", "सीता\u200cको भेजो", True), ("सीता", "सीताको भेजो", False), ("Sita", "Sita ko bhejo", True),
    ("Sita", "sitako bhejo", False), ("20", "on the 20th", True), ("❤️", "send ❤️ to sam", True), ("José", "to josé", True)])
def test_as_before(value, text, yes):
    assert scope.said(value, text) is yes is old_said(value, text)


def test_words_taken_from_the_page_are_still_seen_there(every_card):
    """Said by the page asks: that reading stays the wider one."""
    obs = Observation(Lane.WEB, (Control(1, "textbox", "City"),), where="https://example.com/", data_text="रामा")
    v = tiers.check(Command(CommandKind.TYPE, ref=1, text="राम"), obs, scope.build("fill in the form"))
    assert v.tier == Tier.ASK and v.reason_code == "from_page"


# -- 141: a search link ---------------------------------------------------------------------------------------------------
def link(q, words):
    url = links.SEARCH_SITES["youtube"][1].format(q=quote_plus(q))
    return links.check_link(url, words, datetime.date(2026, 12, 25)).ask


@pytest.mark.parametrize("q, words, asks", [
    ("सीता के गाने", "open youtube", True), ("lofi गाने", "search lofi on youtube", True), ("कमल", "search कमला on youtube", True),
    ("सीता के गाने", "youtube पर सीता के गाने खोजो", False), ("❤️", "open youtube", True), ("❤️", "search ❤️ on youtube", False),
    ("cats", "open youtube", True), ("lofi beats", "search youtube for lofi beats", False)])
def test_a_search_link_is_the_users_only_in_their_own_words(q, words, asks):
    assert link(q, words) is asks


# -- against the old rule: English as it was, and nothing ever asks less --------------------------------------------------
LATIN = ["Sam", "Sam Patel", "Samantha", "O'Neil", "Al", "Neha Rao", "neha", "Tarun Mehra", "Tarun's birthday", "sam_x", "20",
         "Sita", "Sita ji", "Ram", "Rama", "Ramesh ko", "Dr. Rao", "Jean-Luc", "A", "3rd Floor", "José", "Müller", "Zoë Ø"]
OTHER = [*{n for p in APART for n in p}, "सीता शर्मा", "सीता\u200cको", "Sam ❤️", "❤️", "राम Kumar", "王伟", "Иван", "ๆ", "سارة"]
TEXTS = ["send hi to {}", "{} ko bhejo", "tell {}'s team", "{}", "the {}th", "to{} now", "{} को भेजो", "ask {}, please"]


def test_english_and_hinglish_are_exactly_as_before():
    for a, b in itertools.product(LATIN, LATIN):
        assert asked_send._is(old_fold(a), old_fold(b)) == (old_fold(a) == old_fold(b)
                                                            or old_fold(a).startswith(old_fold(b) + " ")), (a, b)
        for t in TEXTS:
            assert scope.said(a, t.format(b)) == old_said(a, t.format(b)), (a, t, b)
            assert asked_send.named_in(t.format(b), a, "") == old_named(t.format(b), a, ""), (a, t, b)


def test_nothing_is_ever_taken_that_was_not_before():
    for a, b in itertools.product(LATIN + OTHER, LATIN + OTHER):
        for t in TEXTS:
            assert old_said(a, t.format(b)) or not scope.said(a, t.format(b)), (a, t, b)
            assert old_named(t.format(b), a, "") or not asked_send.named_in(t.format(b), a, ""), (a, t, b)
        old = set(re.findall(r"[a-z0-9]+", a.lower())) <= set(re.findall(r"[a-z0-9]+", b.lower()))
        assert old or link(a, b), (a, b)
