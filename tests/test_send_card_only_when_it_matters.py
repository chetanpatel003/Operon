"""Bug 86 (Chetan, 25 Dec 2026: "not every send needs to be asked, something that is reversible doesn't need it"). The
words Oculiz typed at the cursor kept no box, so Enter in a YouTube search and in ChatGPT's and Claude's prompt asked
'Send "..."?'. The box is read again before Enter: a search or an AI prompt goes, a chat asks, and when its name
doesn't say, the decision call does (no answer or any doubt: the card). Made-up names, fakes only."""

import asyncio

import pytest

from backend.companion import platform
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.engine import modes, quick
from backend.companion.engine.actor import GateActor
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import RecHost
from backend.companion.platform.base import Held
from tests.test_browser_enter_send import KIND, Page, _driver
from tests.test_single_keys import Turn

BOTH = pytest.mark.parametrize("cls", [BrowserDriver, DesktopDriver])
WORDS = "a line the planner wrote"


class Screen(Page):
    """The keyboard on one thing, and on the button `then` once something was typed."""

    def __init__(self, name, role, then=""):
        super().__init__(name, role)
        self.then = then

    def hold_focused(self):
        return Held(dict(self.focus_el)) if self.focus_el else None

    def input(self, kind, **args):
        ok = super().input(kind, **args)
        if self.then:
            on = {"focus_role": "AXButton", "focus_name": self.then}
            self.page, self.quick = dict(self.page, **on), dict(self.quick, **on)
            self.focus_el = {"kind": KIND["AXButton"], "name": self.then}
        return ok


async def run(name, role="AXTextArea", cls=BrowserDriver, answer=None, url="", goal="look into the orbix lamp",
              key="Enter", driver_answer="cancel", quick_=True, unread=False, then=""):
    """(the engine's cards, the driver's cards, how many Enters went, the commits questions asked)"""
    p = Screen(name, role, then)
    if url:
        p.quick["url"] = p.page["url"] = url
    if unread:
        p.quick, p.focus_el, p.page = None, None, dict(p.page, focus_in_page=False, focus_role="")
    prev = platform.install(p)
    try:
        modes.set_consent(Mode.DRIVE, True)
        turn, host = Turn(answer=driver_answer), RecHost(confirm=False)
        d = _driver(cls, turn)
        q = quick.ScriptedQuick({quick.COMMITS: answer, quick.STEP_DONE: True, quick.RISK: 0.0, quick.DO_IT: False})
        await Engine(goal=goal, driver=d, host=host, actor=GateActor(turn, None, d), quick=q if quick_ else None, mode=Mode.DRIVE,
                     planner=ScriptedPlanner([f'type "{WORDS}"\nkey "{key}"\n', 'done "Done."\n', 'done "Done."\n'])).run()
        enters = [i for i in p.inputs if "enter" in str(i.get("key") or "").lower()]
        return host.cards, [e["summary"] for e in turn.of("confirm")], len(enters), [t for k, t in q.asked if k == quick.COMMITS]
    finally:
        platform.install(prev)


@BOTH
@pytest.mark.parametrize("name, role", [("Search or ask a question", "AXTextField"), ("Search", "AXComboBox"),
                                        ("Ask ChatGPT anything", "AXTextArea"), ("Write your prompt to Claude", "AXTextArea"),
                                        ("Filter the list", "AXTextField")])
async def test_a_search_and_a_prompt_to_an_ai_never_ask_and_cost_nothing(cls, name, role):
    assert await run(name, role, cls) == ([], [], 1, [])


async def test_an_ai_assistants_page_is_known_by_its_address_whatever_the_box_is_called():
    assert await run("Reply", url="https://claude.ai/chat/1") == ([], [], 1, [])


@BOTH
@pytest.mark.parametrize("name", ["Type a message to Tarun Mehra", "Add a comment", "Message", "Reply to thread"])
async def test_a_box_that_goes_to_people_asks_whatever_the_model_would_say(cls, name):
    cards, _d, enters, asked = await run(name, cls=cls, answer=False)
    assert len(cards) == 1 and cards[0].startswith(f'Send "{WORDS}"') and enters == 0 and asked == []
    # bug 180: who gets it, when the box's own name says it; else the card says it isn't known
    assert ("to Tarun Mehra" in cards[0]) if "Tarun" in name else "can't see who it goes to" in cards[0]


@BOTH
@pytest.mark.parametrize("name", ["", "Orbix box", "Email address"])
@pytest.mark.parametrize("answer, asks", [(False, False), (True, True), (None, True), ("no", True),
                                          (RuntimeError("busy"), True), (asyncio.TimeoutError(), True)])
async def test_a_box_that_doesnt_say_is_judged_and_any_doubt_asks(cls, name, answer, asks):
    cards, _d, enters, asked = await run(name, cls=cls, answer=answer)
    assert (len(cards), enters) == ((1, 0) if asks else (0, 1))
    assert len(asked) == 1 and WORDS in asked[0] and "KEY: Enter" in asked[0]


@BOTH
async def test_with_no_decision_call_a_box_that_doesnt_say_asks(cls):
    cards, _d, enters, _a = await run("", cls=cls, quick_=False)
    assert len(cards) == 1 and enters == 0


@pytest.mark.parametrize("answer, asks", [(True, True), (False, False)])
async def test_a_keyboard_that_cant_be_read_is_judged_too(answer, asks):
    cards, _d, _e, asked = await run("", cls=DesktopDriver, unread=True, answer=answer)
    assert len(cards) == int(asks) and len(asked) == 1 and "(no name)" in asked[0]


@BOTH
@pytest.mark.parametrize("name", ["Pay now", "Send", "Search"])
async def test_a_button_with_the_keyboard_is_never_waved_through(cls, name):
    cards, _d, enters, asked = await run("", cls=cls, answer=False, then=name)
    assert len(cards) == 1 and enters == 0 and asked == []


@BOTH
async def test_a_task_that_says_send_still_asks_in_a_box_that_doesnt_say(cls):
    cards, _d, enters, _a = await run("", cls=cls, answer=False, goal="send a line about the lamp to Tarun")
    assert len(cards) == 1 and enters == 0


async def test_the_offline_check_never_says_a_key_is_harmless():
    a = await quick.ask(None, quick.COMMITS, "KEY: Enter\nFIELD: Search")
    assert a.value is None
    a = await quick.ask(quick.ScriptedQuick({quick.COMMITS: False}, delay_s=0.3), quick.COMMITS, "x", timeout_s=0.05)
    assert a.value is None
