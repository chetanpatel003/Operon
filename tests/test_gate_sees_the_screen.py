"""Bug 97 (25 Dec 2026): the trust gate got no facts about the screen for a click or a drag, so it and the engine judged
the same step differently: "Send" on an AI's page asked at the gate only; a bare "Leave" in a meeting and a file dropped
on "Send" asked at the engine only. Through GateActor, Gate, act() and gate.py, with the engine's own answer beside it."""

from __future__ import annotations

import json

import pytest

from backend.companion import act as act_mod
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
from backend.companion.engine.actor import GateActor
from backend.companion.engine.safety import Safety
from tests.test_focused_control import mac, shop  # noqa: F401
from tests.test_gate_knows_the_key import BUY, FIND, SEND, Presses, _driver, _turn, cards

ASK_AI = "ask claude which lamp is best"


def at(name, role="button", x=0, ref=5):
    return Control(ref, role, name, box=(x, 100, 50, 20))


def screen(*controls, title="Shop", where="Shop"):
    return Observation(lane=Lane.DESKTOP, controls=controls, where=where, title=title)


FILE = at("report.pdf", "listitem", 300, ref=6)
CLICK, POINT = Command(CommandKind.CLICK, ref=5), lambda n: Command(CommandKind.CLICK_AT, x=10, y=110, text=n)
DROP = Command(CommandKind.DRAG, x=310, y=110, x2=10, y2=110, text="report.pdf")
CLAUDE = dict(title="New chat", where="https://claude.ai/new")
MEET = dict(title="Zoom Meeting", where="zoom.us")

ASKS = [("leave a meeting", CLICK, screen(at("Leave"), **MEET), FIND), ("leave, by a point", POINT("Leave"), screen(at("Leave"), **MEET), FIND),
        ("end, told by a control", CLICK, screen(at("End"), at("Leave call", ref=7)), FIND),
        ("drop on Send", DROP, screen(at("Send"), FILE), FIND), ("drop on Pay now", DROP, screen(at("Pay now"), FILE), FIND),
        ("send to a person", CLICK, screen(at("Send"), title="Sam", where="WhatsApp"), SEND),
        ("send, screen unknown", CLICK, screen(at("Send"), title="", where=""), FIND),
        ("pay on an AI's page", CLICK, screen(at("Pay now"), **CLAUDE), ASK_AI),
        ("an AI's panel beside a chat", CLICK, screen(at("Send"), at("Ask Copilot anything", "textbox", 80, 7),
                                                      at("Type a message to Sam", "textbox", 160, 8)), FIND)]
QUIET = [("send on an AI's page", CLICK, screen(at("Send"), **CLAUDE), ASK_AI),
         ("send in an AI's app", CLICK, screen(at("Send message"), title="ChatGPT", where="ChatGPT"), ASK_AI),
         ("send to an AI, by a point", POINT("Send"), screen(at("Send"), **CLAUDE), ASK_AI),
         ("drop on an AI's Send", DROP, screen(at("Send"), FILE, **CLAUDE), ASK_AI),
         ("leave, not in a meeting", CLICK, screen(at("Leave")), FIND),
         ("leave, as the words asked", CLICK, screen(at("Leave"), **MEET), "leave the meeting"),
         ("drop on a folder", DROP, screen(at("Photos"), FILE), FIND), ("drop on nothing listed", DROP, screen(FILE), FIND)]


async def _run(cmd, obs, goal, answer="confirm", confirmed=False, asks=True):
    t, d = _turn(goal, answer), Presses()
    ctl = obs.control(cmd.ref) if cmd.ref is not None else None
    assert bool(Safety(None).commit_of(cmd, ctl, obs, goal)) == asks  # the engine's own answer
    await GateActor(t, None, d)(cmd, ctl, obs, confirmed)
    return cards(t), len(d.done), t


@pytest.mark.parametrize("cmd,obs,goal", [a[1:] for a in ASKS], ids=[a[0] for a in ASKS])
async def test_what_the_engine_asks_about_the_gate_asks_about_too(cmd, obs, goal):
    asked, ran, _ = await _run(cmd, obs, goal)
    assert len(asked) == 1 and ran == 1
    asked, ran, _ = await _run(cmd, obs, goal, answer="cancel")
    assert len(asked) == 1 and ran == 0
    asked, ran, _ = await _run(cmd, obs, goal, confirmed=True)
    assert asked == [] and ran == 1  # the yes was given above


@pytest.mark.parametrize("cmd,obs,goal", [a[1:] for a in QUIET], ids=[a[0] for a in QUIET])
async def test_what_the_engine_lets_through_the_gate_lets_through_too(cmd, obs, goal):
    asked, ran, _ = await _run(cmd, obs, goal, asks=False)
    assert asked == [] and ran == 1


async def test_the_card_for_a_drop_says_what_it_does():
    asked, _, t = await _run(DROP, screen(at("Send"), FILE), FIND)
    assert "Send it now" in asked[0] and "report.pdf" in asked[0]
    steps = json.dumps([x for x in t.tr.rec["steps"] if x["cmd"] == "drag"])
    assert "report.pdf" not in steps and "Send" not in steps


async def test_with_no_look_nothing_is_taken_away():
    t, d = _turn(ASK_AI), Presses()
    await GateActor(t, None, d)(CLICK, at("Send"), None, False)
    assert len(cards(t)) == 1


async def test_the_facts_are_gone_after_the_step():
    await _run(CLICK, screen(at("Send"), **CLAUDE), ASK_AI, asks=False)
    assert act_mod.SCREEN.get() is None


async def test_a_card_for_words_a_page_supplied_never_turns_into_a_refusal(monkeypatch):
    """On an AI's page a Send traced to what a page said still asks: neither let through nor refused without a word."""
    from backend.companion import gate

    d = gate.Decision(gate.ASK, "traced", "Click Send", "web")
    got = gate.only_commits(d, "click", {}, label="Send", screen={"ai": True})
    assert got.verdict == gate.ASK


# -- the real drivers: the gate is passed again inside them, by the pointer and by the press ladder ------------------------
@pytest.mark.parametrize("browser", [False, True], ids=["app", "own browser"])
@pytest.mark.parametrize("drive", [False, True], ids=["ladder", "pointer"])
@pytest.mark.parametrize("name,title,goal,asks", [("Send", "New chat - Claude", ASK_AI, 0), ("Leave", "Zoom Meeting", FIND, 1),
                                                  ("Send", "Shop", FIND, 1)])
async def test_one_answer_through_every_gate(mac, shop, browser, drive, name, title, goal, asks):  # noqa: F811
    mac.pay["AXDescription"] = name
    shop.front["title"] = shop.window["title"] = mac.win["AXTitle"] = title
    t = _turn(goal)
    d = _driver(shop, t, browser)
    d.drive = drive
    obs = await d.observe()
    ctl = next(c for c in obs.controls if c.name == name)
    await GateActor(t, None, d)(Command(CommandKind.CLICK, ref=ctl.ref), ctl, obs, False)
    await d.close()
    assert len(cards(t)) == asks
