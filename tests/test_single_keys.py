"""Fix 5 (Chetan, 15 Dec 2026; contract change approved in the builder's session): single letters a-z, digits 0-9 and
Space are keys Decide may press (a site's own shortcuts: YouTube's "f" for full screen, "k" to pause), only when the
focused element isn't a text field, never a secure one; focus unknown: a code-written card first. Fakes only."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import act
from backend.companion.autopilot import errors, translator
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.types import CHAR_KEYS, KEYS, Command, CommandKind
from tests.test_desktop_driver import Turn as _Turn
from tests.test_uix_own_browser import WIN, fb  # noqa: F401

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


def test_the_keys_decide_may_use():
    assert set("abcdefghijklmnopqrstuvwxyz0123456789") <= set(KEYS) and "Space" in KEYS
    for bad in ("F1", "cmd+alt+escape", "cmd+shift+q", "ab", "!", "é", "ctrl+alt+delete"):  # PR G adds the KEY_COMBOS table
        assert bad not in KEYS


@pytest.mark.parametrize("text,key", [('key "f"', "f"), ("key F", "f"), ('key "7"', "7"), ("key Space", "Space"),
                                      ('key "/"', "/"), ('key "?"', "shift+/"), ('key "F1"', "f1")])
def test_the_translator_reads_them(text, key):
    got = translator.translate(text)
    assert got.ok and got.command.kind == CommandKind.KEY and got.command.key == key


@pytest.mark.parametrize("text", ['key "F13"', 'key "cmd+shift+q"', 'key "ab"', 'key "é"'])
def test_the_translator_refuses_anything_else(text):
    got = translator.translate(text)
    assert not got.ok and got.reason == errors.BAD_ARGUMENT


def press_cards(turn):
    """Fix 5's own card ("Press f in Google Chrome?"); the gate's card for an action outside a task's scope is apart
    (these fakes have no task scope, so act() asks for every key: as before fix 5)."""
    return [e for e in turn.of("confirm") if str(e.get("summary", "")).startswith("Press ")]


class Turn(_Turn):
    def __init__(self, answer="confirm"):
        super().__init__()
        self.answer = answer

    def emit(self, ev):
        self.events.append(ev)
        if ev.get("type") == "confirm" and self.answer:
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], self.answer)


def _driver(turn=None):
    return BrowserDriver(turn or Turn(), dict(WIN), bundle="com.google.Chrome", poll=False, watch=False)


async def test_f_goes_to_the_page_when_a_player_has_focus(fb):  # noqa: F811
    fb.page = dict(fb.page, focus_role="AXGroup")
    d = _driver()
    await d.observe()
    r = await d.act(Command(CommandKind.KEY, key="f"))
    assert r.ok and fb.inputs[-1] == {"kind": "browser", "what": "key", "key": "f", "pid": 70}
    assert press_cards(d.turn) == []
    await d.close()


@pytest.mark.parametrize("role", ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"])
async def test_never_into_a_text_field(fb, role):  # noqa: F811
    fb.page = dict(fb.page, focus_role=role)
    d = _driver()
    await d.observe()
    for key in ("f", "7", "Space"):
        r = await d.act(Command(CommandKind.KEY, key=key))
        assert not r.ok and r.reason == errors.NOT_SUPPORTED
    assert fb.inputs == []
    await d.close()


async def test_never_into_a_secure_field(fb):  # noqa: F811
    fb.page = dict(fb.page, focus_role="AXSecureTextField", secure_focus=True)
    d = _driver()
    await d.observe()
    r = await d.act(Command(CommandKind.KEY, key="k"))
    assert not r.ok and r.reason == errors.SECURE_FIELD and fb.inputs == []
    await d.close()


@pytest.mark.parametrize("answer,ok", [("confirm", True), ("cancel", False)])
async def test_focus_unknown_asks_first_on_a_code_card(fb, answer, ok):  # noqa: F811
    fb.page = dict(fb.page, focus_role="")
    d = _driver(Turn(answer))
    await d.observe()
    r = await d.act(Command(CommandKind.KEY, key="f"))
    cards = press_cards(d.turn)
    assert len(cards) == 1 and cards[0]["summary"] == "Press f in Google Chrome?"
    assert r.ok is ok and (ok or r.reason == errors.DECLINED)
    assert bool(fb.inputs) is ok
    await d.close()


async def test_the_old_keys_dont_ask_or_check_focus(fb):  # noqa: F811
    """Enter, Tab, the arrows and the page keys are as before (no card, no role check beyond PR B's)."""
    fb.page = dict(fb.page, focus_role="AXTextField")
    d = _driver()
    await d.observe()
    assert (await d.act(Command(CommandKind.KEY, key="Enter"))).ok and press_cards(d.turn) == []
    await d.close()


def test_every_char_key_maps_to_the_shell_and_the_shell_list_matches():
    from backend.companion.autopilot.browser.driver import KEY_MAP
    from backend.companion.platform.base import BROWSER_KEYS, is_combo

    assert all(KEY_MAP[c] == c for c in CHAR_KEYS) \
        and all(v in BROWSER_KEYS or is_combo(v) for v in KEY_MAP.values())


async def test_f_in_a_youtube_task_goes_with_no_card_of_any_kind(fb):  # noqa: F811
    """The real case: a task play (or Autopilot) started on youtube.com seeds its scope (F237: click/type/open on the
    site). Key "f" with the player focused is sent with no card at all: not fix 5's, not the gate's."""
    from backend.companion import tasks
    from backend.companion.autopilot.loop import seed_gate_scope

    fb.page = dict(fb.page, url="https://www.youtube.com/watch?v=abcdefghijk", focus_role="AXGroup")
    turn = Turn(answer=None)  # any card would hang unanswered: the test fails on it
    turn.task = tasks.TaskRecord("play spider man trailer on youtube", "autopilot")
    seed_gate_scope(turn.task, {"youtube.com"})
    d = _driver(turn)
    await d.observe()
    r = await asyncio.wait_for(d.act(Command(CommandKind.KEY, key="f")), 5)
    assert r.ok and turn.of("confirm") == [] and fb.inputs[-1]["key"] == "f"
    await d.close()
