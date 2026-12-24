"""Bug 71 (25 Dec 2026): the trust gate never learned which key was pressed. gated.Gate gave act() no arguments for a
key, so the gate's own rule for Enter (gate.only_commits, through commits.py) could never fire: only the checks above it
stood before a send or a payment. These go through the real path: GateActor, Gate, act(), gate.py and the real drivers;
only the platform is a fake."""

from __future__ import annotations

import json

import pytest

from backend.companion import tasks
from backend.companion.autopilot.browser.driver import BrowserDriver
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Control, Lane, Observation
from backend.companion.engine.actor import GateActor
from tests.test_focused_control import mac, shop  # noqa: F401
from tests.test_single_keys import Turn

SEND, BUY, FORM, FIND = ("send hi to sam on whatsapp", "buy the lamp on shop.example.com",
                         "fill in this form and submit it", "find lofi beats on youtube")


def _turn(goal, answer="confirm"):
    t = Turn(answer)
    t.user_text = t.heard = goal
    t.task = tasks.TaskRecord(goal, "autopilot")
    t.done = []
    return t


def cards(turn):
    return [e["summary"] for e in turn.events if e.get("type") == "confirm"]


def look(name="", role="textbox", value=None, title="Shop", where="Shop", focused=True, more=()):
    on = Control(1, role, name, frozenset({"focused"} if focused else ()), value, (0, 0, 200, 20))
    return Observation(lane=Lane.DESKTOP, controls=(on, *more), where=where, title=title)


class Presses:
    def __init__(self):
        self.done, self.yes = [], []

    def confirm_next(self, cmd):
        self.yes.append(cmd)

    async def act(self, cmd):
        self.done.append(cmd.key)
        return ActResult(True)


async def _gate(key, obs, goal, answer="confirm", confirmed=False):
    """The engine let this key through (or, `confirmed`, the user said yes there): what the gate itself does."""
    t, d = _turn(goal, answer), Presses()
    await GateActor(t, None, d)(Command(CommandKind.KEY, key=key), None, obs, confirmed)
    return t, d


@pytest.mark.parametrize("key,obs,goal", [
    ("Enter", look("Pay now", "button"), FIND), ("Space", look("Pay now", "button"), FIND),
    ("Enter", look("Send", "button"), FIND), ("Enter", look("Type a message to Sam"), FIND),
    ("Enter", look(""), SEND), ("cmd+Enter", look(""), SEND), ("Enter", look("Customer name"), FORM),
    ("Enter", look("Confirm", "button"), BUY), ("cmd+Enter", look("Message Body"), SEND),
    ("cmd+w", look("Notes", title="Zoom Meeting"), FIND)])
async def test_the_gate_asks_for_a_key_that_commits(key, obs, goal):
    t, d = await _gate(key, obs, goal)
    assert len(cards(t)) == 1 and d.done == [key]
    assert cards(t)[0] not in ("key", "") and key not in cards(t)[0]  # its words say what happens, not the key's name
    t, d = await _gate(key, obs, goal, answer="cancel")
    assert len(cards(t)) == 1 and d.done == []


@pytest.mark.parametrize("key,obs,goal", [
    ("Enter", look("Search"), SEND), ("Enter", look("Address and search bar", value="x.example.com"), SEND),
    ("Enter", look("", "searchbox"), SEND), ("Enter", look("Search", "combobox", "lofi"), FIND),
    ("Enter", look("Write your prompt to Claude"), SEND), ("Enter", look("", title="New chat - Claude"), SEND),
    ("Enter", look("", where="https://chatgpt.com/"), SEND), ("Enter", look("", value="shop.example.com/a"), FORM),
    ("Enter", look("What do you want to play?"), FIND), ("Space", look("Pay now", "textbox"), BUY),
    ("Enter", look("Message Body"), SEND), ("Space", look("Show details", "button"), FIND), ("Tab", look("Pay now", "button"), BUY),
    ("a", look(""), SEND), ("cmd+w", look("Notes"), SEND), ("Enter", look("Pay now", "button", focused=False), FIND)])
async def test_the_gate_asks_nothing_for_a_key_that_doesnt(key, obs, goal):
    t, d = await _gate(key, obs, goal)
    assert cards(t) == [] and d.done == [key]


async def test_a_yes_above_isnt_asked_again_and_the_gates_own_yes_reaches_the_driver():
    t, d = await _gate("Enter", look("Pay now", "button"), BUY, confirmed=True)
    assert cards(t) == [] and d.done == ["Enter"] and len(d.yes) == 1
    t, d = await _gate("Enter", look("Pay now", "button"), BUY)
    assert len(cards(t)) == 1 and len(d.yes) == 1  # the driver's own gate judges the same press: it must not ask too
    t, d = await _gate("Enter", look("Search"), BUY)
    assert d.yes == []


# -- the real drivers: each has its own gate behind keys.check -----------------------------------------------------------
def _driver(shop, turn, browser):  # noqa: F811
    if browser:
        return BrowserDriver(turn, dict(shop.window), bundle="com.google.Chrome", poll=False, watch=False)
    return DesktopDriver(turn, dict(shop.window), poll=False, watch=False)


def _focus(mac, role, name, **more):  # noqa: F811
    mac.pay.update(AXRole=role, AXDescription=name, **more)
    mac.attrs["AXFocusedUIElement"] = mac.pay


@pytest.mark.parametrize("browser", [False, True], ids=["app", "own browser"])
@pytest.mark.parametrize("through", ["driver alone", "engine's actor", "actor, no focus in its look"])
@pytest.mark.parametrize("key,role,name", [("Enter", "AXButton", "Pay now"), ("Space", "AXButton", "Pay now"),
                                           ("Enter", "AXTextArea", "Type a message to Sam")])
@pytest.mark.parametrize("answer", ["confirm", "cancel"])
async def test_one_card_and_one_press_through_every_gate(mac, shop, browser, through, key, role, name, answer):  # noqa: F811
    _focus(mac, role, name)
    t = _turn(FIND, answer)
    d = _driver(shop, t, browser)
    obs = await d.observe()
    cmd = Command(CommandKind.KEY, key=key)
    if through == "driver alone":
        await d.act(cmd)
    else:
        seen = look("Pay now", "button", focused=False) if "no focus" in through else obs
        await GateActor(t, None, d)(cmd, None, seen, False)
    await d.close()
    assert len(cards(t)) == 1 and shop.keys == ([key.lower()] if answer == "confirm" else [])


@pytest.mark.parametrize("browser", [False, True], ids=["app", "own browser"])
@pytest.mark.parametrize("name,title", [("Search", "Shop"), ("Write your prompt to Claude", "Shop"),
                                        ("", "New chat - Claude")])
async def test_a_search_or_an_ai_prompt_asks_nothing_through_every_gate(mac, shop, browser, name, title):  # noqa: F811
    _focus(mac, "AXTextArea", name)
    shop.front["title"] = shop.window["title"] = title
    mac.win["AXTitle"] = title
    t = _turn(SEND)
    d = _driver(shop, t, browser)
    await GateActor(t, None, d)(Command(CommandKind.KEY, key="Enter"), None, await d.observe(), False)
    await d.close()
    assert cards(t) == [] and shop.keys == ["enter"]


@pytest.mark.parametrize("answer", ["confirm", "cancel"])
async def test_nothing_new_is_written_down(answer):
    """What the box holds and is called, and the key, stay out of the turn trace, the task's file and the undo list."""
    from backend.companion import act as act_mod
    from backend.companion import session

    kept, seen, real = list(session.STATE.tasks._undos), [], act_mod.act

    async def spy(turn, host, action, **kw):
        seen.append(action)
        return await real(turn, host, action, **kw)
    act_mod.act = spy
    try:
        t, _ = await _gate("Enter", look("Zebrafield", value="quokkavalue.example.com"), SEND, answer)
        s, _ = await _gate("Enter", look("Zebrafield", value="quokkavalue"), SEND, answer)
    finally:
        act_mod.act = real
    assert "quokkavalue" not in repr(seen)  # a typed value never reaches the gate at all
    for turn in (t, s):
        assert cards(turn)
        out = json.dumps(turn.tr.rec, default=str) + repr(turn.done)
        assert "Zebrafield" not in out and "quokkavalue" not in out
        assert all(x["args"] == {} for x in turn.tr.rec["steps"] if x["cmd"] == "key")
        saved = json.dumps(turn.task.to_dict(), default=str)  # what the task's file is written from
        assert "Zebrafield" not in saved and "quokkavalue" not in saved and "Enter" not in saved
    assert session.STATE.tasks._undos == kept


async def test_a_secure_fields_contents_are_never_looked_at():
    c = Control(1, "textbox", "Password", frozenset({"focused"}), "hunter2.example.com", (0, 0, 200, 20), secure=True)
    from backend.companion.autopilot.gated import focus_of

    f = focus_of(Observation(lane=Lane.DESKTOP, controls=(c,), where="Shop", title="Shop"))
    assert "hunter2" not in repr(f) and not f["address"]


@pytest.mark.parametrize("browser", [False, True], ids=["app", "own browser"])
async def test_the_look_from_before_the_typing_doesnt_decide(mac, shop, browser):  # noqa: F811
    """The planner clicks the search box, types and presses Enter in one reply: the look still has the message box."""
    _focus(mac, "AXTextArea", "Type a message to Sam")
    t = _turn(SEND)
    d = _driver(shop, t, browser)
    before = await d.observe()
    _focus(mac, "AXTextField", "Search or start a new chat")
    await GateActor(t, None, d)(Command(CommandKind.KEY, key="Enter"), None, before, False)
    await d.close()
    assert cards(t) == [] and shop.keys == ["enter"]


@pytest.mark.parametrize("through", ["app", "own browser"])
async def test_a_focus_that_cant_be_read_is_not_guessed_at_the_gate(mac, shop, through):  # noqa: F811
    mac.attrs["AXFocusedUIElement"] = None
    t = _turn(SEND)
    d = _driver(shop, t, through == "own browser")
    await GateActor(t, None, d)(Command(CommandKind.KEY, key="Enter"), None, await d.observe(), False)
    await d.close()
    assert cards(t) == [] and shop.keys == (["enter"] if through == "app" else [])  # the browser refuses it, as before
