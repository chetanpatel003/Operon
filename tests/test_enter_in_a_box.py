"""Bugs 72 and 98 (25 Dec 2026): two needless "Send?" cards. Enter in a "Post code" box asked as if it posted, and a new
line in an email's text asked as if it sent the email: commits.py and autopilot/keys.py each had a word list, and the
gate a third rule. commits.enter_in is now the one answer, by where the sending word stands in the box's name; when that
doesn't say, the engine's quick check does, and any doubt asks. Made-up names, fakes only."""

import asyncio

import pytest

from backend.companion import commits, platform
from backend.companion.autopilot import keys, tiers
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.gated import focus_of
from backend.companion.autopilot.scope import build
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
from backend.companion.engine import asked_send, modes, quick
from backend.companion.engine.actor import GateActor
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import Safety
from tests.engine_fakes import RecHost
from tests.test_browser_enter_send import _driver, _press
from tests.test_send_card_only_when_it_matters import Screen
from tests.test_single_keys import Turn

BOTH = pytest.mark.parametrize("cls", [BrowserDriver, DesktopDriver])
FIND, SEND, FORM, BUY = ("find a jacket on the shop", "send an email to Sam saying hi",
                         "fill in this form and submit it", "buy the jacket")
SURE = ["Message", "Type a message", "Type a message to Tarun Mehra", "Add a comment", "Write a reply", "Comments",
        "Order comments", "Comment (optional)", "Message (Tarun)", "Message #general", "Message @Tarun", "Reply to thread",
        "Write a message here", "Message…", "Reply, or press Esc", "Start a post", "Nachricht", "Message to Tarun"]
UNSURE = ["Post code", "Comment ID", "Reply-to", "Message type", "Message ID", "Chat name", "Post title", "Message Tarun",
          "Comment as Chetan", "Send date"]
TEXTS = ["Message Body", "Body", "Email body", "Message body, press Alt+F10 to exit"]
NOTHING = ["Postcode", "Postal address", "Search messages", "Subject", "To", "City", "", "Reply-to address", "Body type"]


def screen(*names, on=0, title="App", role="textbox"):
    return Observation(lane=Lane.DESKTOP, where="App", title=title, controls=tuple(
        Control(i + 1, role, n, frozenset({"focused"} if i == on else ()), "", (0, i * 30, 200, 20))
        for i, n in enumerate(names)))


def kinds(key, obs, goal):
    """What the engine, the older Autopilot's Check and the gate each make of a key."""
    return {Safety().commit_of(Command(CommandKind.KEY, key=key), None, obs, goal),
            tiers.commit_of(Command(CommandKind.KEY, key=key), obs, build(goal)),
            commits.of_focused_key(key, focus_of(obs), build(goal))}


# -- the one answer ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("names, want", [(SURE, commits.SENDS), (UNSURE, commits.UNSURE), (TEXTS, commits.NEW_LINE),
                                         (NOTHING, "")])
def test_where_the_word_stands_says_what_enter_does(names, want):
    assert {n: commits.enter_in(n) for n in names} == {n: want for n in names}


@pytest.mark.parametrize("goal", [FIND, SEND, FORM, BUY])
@pytest.mark.parametrize("name", SURE + UNSURE + TEXTS)
def test_the_engine_the_gate_and_the_drivers_agree(name, goal):
    sends = name not in TEXTS
    assert kinds("Enter", screen(name), goal) == ({commits.SEND} if sends else {""})
    assert keys.sends(name) is sends


@pytest.mark.parametrize("mark", ["\u200b", "\u200e"])
def test_a_mark_nobody_sees_never_makes_a_box_harmless(mark):
    assert commits.enter_in(f"Type a mess{mark}age") == commits.SENDS
    assert commits.enter_in(f"Add a{mark}comment") == commits.SENDS
    assert commits.enter_in(f"Message Bo{mark}dy") != commits.NEW_LINE


# -- an email ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("goal", [FIND, SEND, FORM])
@pytest.mark.parametrize("key", ["cmd+enter", "ctrl+enter"])
@pytest.mark.parametrize("on", range(4))
def test_ctrl_enter_sends_an_email_from_any_of_its_boxes(key, goal, on):
    assert kinds(key, screen("To", "Cc", "Subject", "Message Body", on=on), goal) == {commits.SEND}


@pytest.mark.parametrize("key", ["cmd+enter", "ctrl+enter"])
def test_a_box_called_subject_is_no_email_by_itself(key):
    assert kinds(key, screen("Subject", "Description"), FIND) == {""}
    assert kinds(key, screen("Search mail", "Message Body"), SEND) == {""}
    assert kinds(key, screen("Go to", "Message Body"), SEND) == {""}


def test_enter_in_an_emails_subject_or_to_sends_nothing():
    for on in range(3):
        assert kinds("Enter", screen("To", "Subject", "Message Body", on=on), SEND) == {""}


@BOTH
@pytest.mark.parametrize("key, asks", [("Enter", 0), ("cmd+enter", 1)])
async def test_the_drivers_ask_for_an_emails_text_only_when_it_sends(cls, key, asks):
    p = Screen("Message Body", "AXTextArea")
    prev = platform.install(p)
    try:
        _d, _r, cards = await _press(p, cls, key=key)
    finally:
        platform.install(prev)
    assert len(cards) == asks and len(p.inputs) == 1 - asks


@pytest.mark.parametrize("role, name", [("button", "Post code lookup"), ("checkbox", "Send me offers"), ("tab", "Message type")])
def test_a_control_that_is_no_box_isnt_read_as_one(role, name):
    assert kinds("Enter", screen(name, role=role), FIND) == {""}


# -- the quick check, through the engine, the gate and the real drivers ---------------------------------------------------
async def run(name, cls=DesktopDriver, answer=None, goal=FIND, plan='key "Enter"\n', quick_=True, moves_to="", yes=False,
              mode=Mode.DRIVE):
    """(all the cards, how many keys went, the questions asked)"""
    p = Screen(name, "AXTextArea")
    prev = platform.install(p)
    try:
        modes.set_consent(Mode.DRIVE, True)
        turn, host = Turn(answer="confirm" if yes else "cancel"), RecHost(confirm=yes)
        turn.user_text = turn.heard = goal
        d = _driver(cls, turn)
        read = d.typing_in

        async def then_moves():
            at = await read()
            if moves_to:  # the keyboard goes to another box right after the engine read where it is
                p.focus_el = dict(p.focus_el, name=moves_to)
                p.page, p.quick = dict(p.page, focus_name=moves_to), dict(p.quick, focus_name=moves_to)
            return at
        d.typing_in = then_moves
        q = quick.ScriptedQuick({quick.COMMITS: answer, quick.STEP_DONE: True, quick.RISK: 0.0, quick.DO_IT: False,
                                 quick.KIND: "none"})
        await Engine(goal=goal, driver=d, host=host, actor=GateActor(turn, None, d), quick=q if quick_ else None,
                     mode=mode, planner=ScriptedPlanner([plan, 'done "Done."\n', 'done "Done."\n'])).run()
        sent = [i for i in p.inputs if "enter" in str(i.get("key") or "").lower()]
        return host.cards + [e["summary"] for e in turn.of("confirm")], len(sent), \
            [t for k, t in q.asked if k == quick.COMMITS]
    finally:
        platform.install(prev)


PLANS = ['key "Enter"\n', 'type "jacket"\nkey "Enter"\n', 'type "a line the planner wrote"\nkey "Enter"\n']


@BOTH
@pytest.mark.parametrize("plan", PLANS, ids=["enter", "their words", "its own words"])
@pytest.mark.parametrize("name", UNSURE)
async def test_a_no_takes_the_card_away_everywhere(cls, plan, name):
    cards, sent, asked = await run(name, cls, False, plan=plan)
    assert cards == [] and sent == 1 and len(asked) == 1
    assert f"FIELD: {name}" in asked[0]


@BOTH
@pytest.mark.parametrize("plan", PLANS, ids=["enter", "their words", "its own words"])
@pytest.mark.parametrize("answer", [True, None, "no", RuntimeError("busy"), asyncio.TimeoutError()])
async def test_a_yes_or_no_answer_asks_once(cls, plan, answer):
    for name in ("Post code", "Message Tarun", "Comment as Chetan"):
        cards, sent, asked = await run(name, cls, answer, plan=plan)
        assert len(cards) == 1 and sent == 0 and len(asked) == 1, name
        cards, sent, _ = await run(name, cls, answer, plan=plan, yes=True)
        assert len(cards) == 1 and sent == 1, name  # the user's yes: no second card further down


@BOTH
async def test_with_no_model_it_asks_as_before(cls):
    cards, sent, _ = await run("Post code", cls, quick_=False)
    assert len(cards) == 1 and sent == 0


@BOTH
@pytest.mark.parametrize("name", ["Message", "Add a comment", "Message #general", "Reply to thread"])
async def test_a_box_that_sends_asks_whatever_the_check_would_say(cls, name):
    cards, sent, asked = await run(name, cls, False)
    assert len(cards) == 1 and sent == 0 and asked == []


@BOTH
@pytest.mark.parametrize("plan", PLANS, ids=["enter", "their words", "its own words"])
async def test_a_new_line_in_an_email_costs_no_card_and_no_check(cls, plan):
    for goal in (FIND, SEND):
        assert await run("Message Body", cls, plan=plan, goal=goal) == ([], 1, [])
        assert await run("Message Body", cls, plan=plan, goal=goal, quick_=False) == ([], 1, [])


@BOTH
async def test_a_box_with_no_name_in_a_task_that_sends_still_asks(cls):
    cards, sent, _ = await run("", cls, False, goal=SEND)
    assert len(cards) == 1 and sent == 0


@BOTH
async def test_the_no_is_for_that_box_only(cls):
    """The keyboard moved after the check: the box it is in now asks."""
    for other in ("Message Tarun", "Type a message"):
        cards, sent, _ = await run("Post code", cls, False, moves_to=other)
        assert len(cards) == 1 and sent == 0


async def test_every_press_is_checked_again():
    cards, sent, asked = await run("Post code", answer=False, plan='type "411001"\nkey "Enter"\ntype "411002"\nkey "Enter"\n')
    assert cards == [] and sent == 2 and len(asked) == 2 and "411001" in asked[0] and "411002" in asked[1]
    assert commits.CHECKED.get() == ""


@BOTH
async def test_ctrl_enter_is_never_cleared(cls):
    cards, sent, asked = await run("Post code", cls, False, plan='key "cmd+enter"\n')
    assert len(cards) == 1 and sent == 0 and asked == []


@BOTH
@pytest.mark.parametrize("goal", [SEND, FORM])
async def test_a_task_that_sends_or_submits_asks_in_any_box_and_isnt_checked(cls, goal):
    cards, sent, asked = await run("Post code", cls, False, goal=goal)
    assert len(cards) == 1 and sent == 0 and asked == []


async def test_a_dry_run_asks_no_model():
    _cards, sent, asked = await run("Post code", answer=False, mode=Mode.DRY_RUN)
    assert sent == 0 and asked == []


# -- "Message Sam" -------------------------------------------------------------------------------------------------------
def test_a_name_the_words_or_the_window_say_needs_no_check():
    seen = lambda name, words="", title="App", *more: asked_send.to_someone(name, words, screen(name, title=title))  # noqa: E731
    assert seen("Message Tarun", "look at what tarun wrote") and seen("Message Tarun Mehra", title="Tarun Mehra - Chat")
    head = Observation(lane=Lane.DESKTOP, where="App", title="App", controls=(Control(1, "heading", "Tarun"),))
    assert asked_send.to_someone("Message Tarun", "", head)
    assert not seen("Message Tarun") and not seen("Message type", "what type of message is it")
    for words in ("put 411001 in the post code box", "Fill the Post Code with 411001"):
        assert not seen("Post code", words) and not seen("Post Code", words, "Post Code - Shop")


@BOTH
async def test_a_chat_with_someone_the_words_name_asks_without_a_check(cls):
    cards, sent, asked = await run("Message Tarun", cls, False, goal="look at what tarun wrote")
    assert len(cards) == 1 and sent == 0 and asked == []
