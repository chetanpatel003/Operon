"""Bug 62 (24 Dec 2026): in the user's own browser, Enter in a box that sends (a message box) went through with no card.
The engine and Check judge a key by the control marked "focused" on their last look, and a real window's look marks none
(only Oculiz's own web page does), so a task whose words don't say "send" is caught only by the driver, which reads
where the keyboard is. The desktop driver gave keys.check that field's name; the browser driver didn't. Both do now, from the
key press's one read. Made-up names, fakes only."""

from __future__ import annotations

import pytest

from backend.companion import ax, platform
from backend.companion.autopilot import errors, keys
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import Command, CommandKind
from backend.companion.engine import modes
from backend.companion.engine.actor import GateActor
from backend.companion.engine.loop import DECLINED, DONE, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import RecHost
from tests.test_key_speed import IN_PAGE, WIN, Counting
from tests.test_single_keys import Turn

BOX = "Type a message to Tarun Mehra"
KIND = {"AXTextArea": "edit", "AXTextField": "edit", "AXComboBox": "combobox", "AXButton": "button", "AXLink": "link"}


def _focus(name, role="AXTextArea", **kw):
    return dict(IN_PAGE, focus_role=role, focus_name=name, **kw)


class Page(Counting):
    """The browser with the keyboard on one thing, said the same way by the browser's reads and by focused()."""

    def __init__(self, name=BOX, role="AXTextArea", quick=True, **kw):
        super().__init__(quick=_focus(name, role) if quick else None,
                         focused={"kind": KIND.get(role, "control"), "name": name}, **kw)
        self.page = dict(self.page, focus_role=role, focus_name=name)

    def confirm_focused(self, pid, cancel=False):
        return "unsupported"

    def input(self, kind, **args):
        ok = super().input(kind, **args)
        self.page = dict(self.page, url=self.page["url"] + "#sent")  # the key did something: no wait for a change
        return ok


@pytest.fixture
def world():
    made = []

    def make(*a, **kw):
        p = Page(*a, **kw)
        made.append(platform.install(p))
        return p

    yield make
    for prev in reversed(made):
        platform.install(prev)


def _driver(cls, turn):
    kw = {"bundle": "com.google.Chrome"} if cls is BrowserDriver else {}
    return cls(turn, dict(WIN), poll=False, watch=False, **kw)


async def _press(p, cls=BrowserDriver, key="Enter", answer="cancel", confirmed=False):
    turn = Turn(answer=answer)
    d = _driver(cls, turn)
    await d.observe()
    p.calls.clear()
    cmd = Command(CommandKind.KEY, key=key)
    if confirmed:
        d.confirm_next(cmd)
    r = await d.act(cmd)
    await d.close()
    return d, r, [e["summary"] for e in turn.of("confirm")]


BOTH = pytest.mark.parametrize("cls", [BrowserDriver, DesktopDriver])


# -- the two drivers ask alike ---------------------------------------------------------------------------------------
@BOTH
async def test_enter_in_a_message_box_asks_and_no_means_nothing_is_pressed(world, cls):
    p = world()
    _d, r, cards = await _press(p, cls)
    assert not r.ok and r.reason == errors.DECLINED and p.inputs == []
    assert len(cards) == 1 and BOX in cards[0]


@BOTH
async def test_one_yes_sends_it_and_is_the_only_card(world, cls):
    p = world()
    _d, r, cards = await _press(p, cls, answer="confirm")
    assert r.ok and len(p.inputs) == 1 and len(cards) == 1


@BOTH
async def test_a_card_already_answered_higher_up_isnt_asked_again(world, cls):
    p = world()
    _d, r, cards = await _press(p, cls, confirmed=True)
    assert r.ok and len(p.inputs) == 1 and cards == []


@BOTH
@pytest.mark.parametrize("name, role", [("Search", "AXComboBox"), ("Search or start a new chat", "AXTextField"),
                                        ("Address and search bar", "AXTextField"), ("Message Body", "AXTextArea"),
                                        ("Send feedback", "AXLink"), ("Reply", "AXButton"),
                                        ("Message ChatGPT", "AXTextArea")])
async def test_a_search_an_address_an_emails_text_a_button_and_an_ai_prompt_dont(world, cls, name, role):
    p = world(name, role)
    _d, r, cards = await _press(p, cls)
    assert r.ok and len(p.inputs) == 1 and cards == []


@BOTH
async def test_a_field_with_no_name_that_can_be_read_goes_through_as_on_the_desktop(world, cls):
    p = world("")
    _d, r, cards = await _press(p, cls)
    assert r.ok and len(p.inputs) == 1 and cards == []


async def test_an_ai_assistants_own_page_never_asks_whatever_its_box_is_called(world):
    p = world("Write a reply")
    p.quick["url"] = p.page["url"] = "https://claude.ai/chat/1"
    _d, r, cards = await _press(p)
    assert r.ok and cards == []


# -- one read per key ------------------------------------------------------------------------------------------------
async def test_the_name_comes_from_the_keys_one_quick_read(world):
    p = world()
    d, _r, cards = await _press(p)
    assert cards and p.calls["browser_focus"] == 1 and p.calls["browser_page"] == 0 and p.calls["focused"] == 0
    assert d.key_timing["focus_reads"] == 1 and "page_reads" not in d.key_timing


async def test_with_no_quick_read_the_whole_page_says_the_name_once(world):
    p = world(quick=False)
    _d, r, cards = await _press(p)
    assert r.reason == errors.DECLINED and len(cards) == 1 and p.calls["browser_page"] == 1


async def test_the_keyboard_coming_back_to_the_page_is_judged_where_it_lands(world):
    """The address bar has the keyboard; bringing the window forward gives it back to the message box: that box is the
    one Enter would send from."""
    p = world(quick=False)
    box = p.page
    p.page = dict(box, focus_in_page=False, focus_role="AXTextField", focus_name="Address and search bar")
    orig = p.show_window

    def show(window):
        p.page = box
        return orig(window)

    p.show_window = show
    _d, r, cards = await _press(p)
    assert r.reason == errors.DECLINED and len(cards) == 1 and p.inputs == [] and p.calls["show_window"] == 1


# -- the Mac's reads -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("read", ["_page_focus", "_page"])
def test_both_mac_reads_name_the_focused_field(monkeypatch, read):
    from tests.chrome_tree import node

    box = node("AXTextArea", BOX, (300, 700, 400, 40))
    web = node("AXWebArea", "Chat", (0, 116, 1470, 840), [box])
    win = node("AXWindow", "Chat", (0, 36, 1470, 920), [web])
    up = {id(box): web, id(web): win}
    app = {"AXFocusedUIElement": box}

    def attr(el, name):
        return up.get(id(el)) if name == "AXParent" else el.get(name)

    monkeypatch.setattr(ax, "_app", lambda pid: app)
    monkeypatch.setattr(ax, "_window_for", lambda *a: win)
    monkeypatch.setattr(ax, "_attr", attr)
    monkeypatch.setattr(ax, "_read", lambda el: el)
    monkeypatch.setattr(ax, "_equal", lambda a, b: a is b)
    got = getattr(ax, read)(1, None)
    assert got["focus_in_page"] and got["focus_role"] == "AXTextArea" and got["focus_name"] == BOX
    assert not got["secure_focus"]


# -- the whole way: the engine, act(), the gate, the driver ----------------------------------------------------------
async def _engine(p, goal, cls=BrowserDriver, driver_answer="cancel", engine_yes=True):
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    turn, host = Turn(answer=driver_answer), RecHost(confirm=engine_yes)
    d = _driver(cls, turn)
    eng = Engine(goal=goal, driver=d, planner=ScriptedPlanner(['key "Enter"\n', 'done "Done."\n', 'done "Done."\n']),
                 host=host, actor=GateActor(turn, None, d))
    res = await eng.run()
    return res, host.cards, [e["summary"] for e in turn.of("confirm")]


@BOTH
async def test_through_the_engine_a_task_that_never_said_send_asks_at_the_driver(world, cls):
    p = world()
    _res, above, cards = await _engine(p, "press enter here", cls)
    assert above == [] and len(cards) == 1 and p.inputs == []


@BOTH
async def test_through_the_engine_a_task_that_said_send_asks_once_above_and_never_again(world, cls):
    p = world()
    res, above, cards = await _engine(p, "send the message to tarun", cls)
    assert res.outcome == DONE and len(above) == 1 and cards == [] and len(p.inputs) == 1


@BOTH
async def test_through_the_engine_a_no_above_presses_nothing(world, cls):
    p = world()
    res, above, cards = await _engine(p, "send the message to tarun", cls, engine_yes=False)
    assert res.outcome == DECLINED and len(above) == 1 and cards == [] and p.inputs == []


async def test_through_the_engine_enter_in_a_search_box_never_asks(world):
    p = world("Search", "AXComboBox")
    _res, above, cards = await _engine(p, "press enter here")
    assert above == [] and cards == [] and len(p.inputs) == 1


# -- a look that does mark the focus: the check above and the driver's both apply, and there is one card -----------------
@BOTH
@pytest.mark.parametrize("name, role, kind", [(BOX, "AXTextArea", "edit"), ("Send", "AXButton", "button"),
                                              ("Pay now", "AXButton", "button")])
@pytest.mark.parametrize("yes", [True, False])
async def test_when_the_check_above_sees_the_focus_too_there_is_one_card_never_two(world, cls, name, role, kind, yes):
    p = world(name, role)
    p.controls = [*p.controls, {"kind": kind, "name": name, "rect": [300, 600, 400, 40], "state": ["focused"]}]
    _res, above, cards = await _engine(p, "press enter here", cls, driver_answer="confirm", engine_yes=yes)
    assert len(above) == 1 and cards == [] and len(p.inputs) == (1 if yes else 0)
