"""Live, 20 Dec 2026 (Windows): "on Wikipedia, scroll down a bit, then ask me ..." showed a card reading 'Click ""?'
0.4 s in. Three causes, all fixed:
1. the code's own Wikipedia lookup opens the page before the engine has looked at the screen (obs is None), and
   Check crashed on None, so every such open asked (rule check_failed; last night's "open doom on wikipedia" too);
2. the fallback card's wording was a click's, with an empty name;
3. "Wikipedia," (with a comma) never counted as naming wikipedia.org, so the open wasn't taken as asked for.
"""

from __future__ import annotations

import types

import pytest

from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine import safety as safety_mod
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.safety import CONFIRM, Safety

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

WIKI = "https://en.wikipedia.org/w/index.php?search=doom"


async def test_an_open_before_the_first_look_is_checked_not_crashed():
    v = await Safety(None, use_check=True).assess(Command(CommandKind.OPEN_URL, url=WIKI), None, None, Mode.DRIVE,
                                                  "open doom on wikipedia", use_model=False)
    assert v.rule != "check_failed"


async def test_if_check_ever_fails_an_open_card_names_the_site(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("a Check bug")

    monkeypatch.setattr(safety_mod.tiers, "check", boom)
    v = await Safety(None, use_check=True).assess(Command(CommandKind.OPEN_URL, url=WIKI), None, None, Mode.DRIVE,
                                                  "x", use_model=False)
    assert v.action == CONFIRM and v.rule == "check_failed" and v.card == 'Open "en.wikipedia.org"?'
    v = await Safety(None, use_check=True).assess(Command(CommandKind.OPEN_APP, app="Notepad"), None, None,
                                                  Mode.DRIVE, "x", use_model=False)
    assert v.card == 'Open "Notepad"?'


@pytest.mark.parametrize("goal", ["on Wikipedia, scroll down a bit", "open doom on wikipedia", "Wikipedia: doom",
                                  "the doom page (wikipedia)", "open wikipedia page of doom"])
def test_the_site_is_named_whatever_punctuation_is_around_it(goal):
    fake = types.SimpleNamespace(goal=goal)
    assert Engine.named(fake, Command(CommandKind.OPEN_URL, url=WIKI))


def test_a_site_not_in_the_words_is_still_not_named():
    fake = types.SimpleNamespace(goal="open doom, the game page")
    assert not Engine.named(fake, Command(CommandKind.OPEN_URL, url=WIKI))
