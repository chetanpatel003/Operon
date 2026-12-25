"""Bug 126: in a task that orders, submits or pays, a button with no words (an icon, one letter, a symbol) was pressed
unasked. It gets bug 122's quick check now, unless the look knows it by another fact: a text inside it, the named group
it sits in, or a number pad's sign. A task that sends keeps its card. Scripted planner and fakes."""

from __future__ import annotations

import pytest

from backend.companion import commits
from backend.companion.autopilot import tiers
from backend.companion.autopilot.fake_driver import FakeControl
from backend.companion.autopilot.scope import build
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation, Tier
from backend.companion.engine.modes import Mode
from tests.test_unknown_language_send import run, screen

B = FakeControl
END = 'done "ok"\n'
GOALS = ["order a pizza", "submit the form", "pay the electricity bill"]
AROUND = (B("text", "Margherita"), B("textbox", "Street"))
FOCUSED = frozenset({"focused"})


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("name", ["", "A", "→", "\u200e", "买"])
@pytest.mark.parametrize("answer, cards_", [(True, 1), (None, 1), (False, 0)])
async def test_an_icon_is_checked_and_asks_unless_the_check_says_no(goal, name, answer, cards_):
    cards, pressed, asked, _e = await run(["click @1\n", END], [screen(B("button", name), *AROUND)], goal=goal,
                                          answer=answer, confirm=False)
    assert len(cards) == cards_ and len(pressed) == 1 - cards_ and len(asked) == 1
    assert "Margherita" in asked[0] and (visible(name) or "(no name)") in asked[0]


def visible(name):
    return name.replace("\u200e", "")


async def test_a_key_on_it_is_the_same_press():
    s = screen(B("button", "", state=FOCUSED), *AROUND)
    cards, pressed, asked, _e = await run(['key "Space"\n', END], [s], goal="order a pizza", confirm=False)
    assert len(cards) == 1 and "no name" in cards[0] and pressed == [] and len(asked) == 1


async def test_a_task_that_sends_keeps_its_card_and_makes_no_call():
    cards, pressed, asked, _e = await run(["click @1\n", END], [screen(B("button", ""), *AROUND)], answer=False,
                                          confirm=False)
    assert len(cards) == 1 and asked == [] and pressed == []


async def test_a_task_that_commits_to_nothing_asks_nothing():
    cards, pressed, asked, _e = await run(["click @1\n", END], [screen(B("button", ""), *AROUND)],
                                          goal="find a pizza place")
    assert cards == [] and asked == [] and len(pressed) == 1


async def test_a_dry_run_makes_no_call():
    _c, pressed, asked, _e = await run(["click @1\n", END], [screen(B("button", ""), *AROUND)], goal=GOALS[0],
                                       mode=Mode.DRY_RUN)
    assert pressed == [] and asked == []


# -- once for one icon on one page ---------------------------------------------------
async def test_one_icon_is_asked_about_once_and_the_next_one_on_its_own():
    s = screen(B("button", "", path=("form", "n:1")), B("button", "", path=("form", "n:2")), *AROUND)
    _c, pressed, asked, _e = await run(["click @1\n", "click @1\n", "click @2\n", "click @2\n", END], [s], answer=False,
                                       goal="order a pizza")
    assert len(pressed) == 4 and len(asked) == 2


# -- known by another fact ---------------------------------------------------
@pytest.mark.parametrize("icon, more", [
    (B("button", "+"), ()), (B("button", "×"), ()),  # a number pad's or a quantity's sign (safety._PAD)
    (B("button", "", path=("window", "group:Close", "button:0")), ()),
    (B("button", "", box=(10, 10, 60, 30)), (B("text", "Cancel", box=(20, 15, 30, 12)),))])
async def test_an_icon_known_by_another_fact_isnt_asked_about(icon, more):
    cards, pressed, asked, _e = await run(["click @1\n", END], [screen(icon, *more, *AROUND)], goal="order a pizza")
    assert cards == [] and asked == [] and len(pressed) == 1


@pytest.mark.parametrize("words", ["Pay now", "Bestelling plaatsen"])
async def test_a_fact_that_may_commit_is_checked_by_its_words(words):
    s = screen(B("button", "", box=(10, 10, 60, 30)), B("text", words, box=(20, 15, 30, 12)), *AROUND)
    cards, pressed, asked, _e = await run(["click @1\n", END], [s], goal="order a pizza", confirm=False)
    assert len(cards) == 1 and words in cards[0] and words in asked[0] and pressed == []


async def test_a_pay_text_inside_it_is_checked_in_any_task():
    """As a button named "Pay now" asks in every task."""
    s = screen(B("button", "", box=(10, 10, 60, 30)), B("text", "Pay now", box=(20, 15, 30, 12)), *AROUND)
    cards, _p, asked, _e = await run(["click @1\n", END], [s], goal="find a pizza place", confirm=False)
    assert len(cards) == 1 and len(asked) == 1


async def test_a_text_beside_it_says_nothing_about_it():
    s = screen(B("button", "", box=(10, 10, 60, 30)), B("text", "Cancel", box=(80, 15, 30, 12)), *AROUND)
    _c, _p, asked, _e = await run(["click @1\n", END], [s], goal="order a pizza")
    assert len(asked) == 1


# -- the older Autopilot and the gate ---------------------------------------------------
def test_the_older_autopilot_has_no_check_so_an_icon_gets_no_card_there():
    obs = Observation(lane=Lane.DESKTOP, controls=(Control(1, "button", ""), Control(2, "link", "")), title="S",
                      where="S")
    v = tiers.check(Command(CommandKind.CLICK, ref=1), obs, build("order a pizza"))
    assert v.tier == Tier.CHANGE and v.card_text == ""  # the 23 Dec table (test_uix_live_card_policy) holds
    assert tiers.unplaced(Command(CommandKind.CLICK, ref=2), obs, build("order a pizza")) is None  # bug 131


def test_the_gate_adds_no_card_of_its_own():
    icon = {"name": "", "role": "button"}
    assert commits.of_action("click", label="", control=icon, scope=build("order a pizza")) == ""
