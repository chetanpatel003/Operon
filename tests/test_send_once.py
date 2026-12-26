"""The user, 20 Dec 2026: "once I ask it to send something to someone, it should ask a confirmation once, and once I
confirm, voila". Live, "take a screenshot and send it to Chetan on WhatsApp" asked about "Attach", then about the same
Attach clicked by its point ("Attach paperclip"), then about "Send 1 selected", and never sent. Now:

- attaching a file to what the words ask to send is a step of the send: no card (Check, the trust gate);
- the Send press asks once, saying to whom; that yes covers the Send presses that follow in the same place in this
  task (a retry, "Send 1 selected", the button by its point); never pay, delete or another app;
- a click and a click on a point at the same name are one action.
Fakes only."""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from backend.companion import gate, scope as gate_scope, tasks as tasks_mod
from backend.companion.autopilot import scope as task_scope, tiers
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
from backend.companion.engine import approvals, asked_send, modes
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

WA = NS(where="WhatsApp")
GOAL = "take a screenshot of the Amazon page and send that screenshot to Chetan on WhatsApp"


def _c(name, role="button"):
    return NS(name=name, role=role)


CLICK = Command(kind=CommandKind.CLICK, ref=1)


def _at(label):
    return Command(kind=CommandKind.CLICK_AT, x=10, y=10, text=label)


# -- one yes per purpose ------------------------------------------------------------------------------------------------
def test_a_yes_to_send_covers_the_other_send_presses_here():
    a = approvals.Approvals()
    a.grant(CLICK, _c("Send"), WA, "check:needs_confirm")
    assert a.has(Command(kind=CommandKind.CLICK, ref=7), _c("Send 1 selected"), WA, "check:needs_confirm")
    assert a.has(_at("Send"), None, WA, "risk")


def test_a_yes_to_send_is_never_a_yes_to_pay_delete_or_another_app():
    a = approvals.Approvals()
    a.grant(CLICK, _c("Send"), WA, "check:needs_confirm")
    for name in ("Pay", "Send money", "Delete chat", "Remove attachment", "Send payment request"):
        assert not a.has(CLICK, _c(name), WA, "check:needs_confirm"), name
    assert not a.has(CLICK, _c("Send"), NS(where="Telegram"), "check:needs_confirm")
    assert not a.has(CLICK, _c("Send"), NS(where=""), "check:needs_confirm")  # nowhere known: never widened


def test_a_click_and_a_click_on_its_point_are_one_action():
    a = approvals.Approvals()
    a.grant(CLICK, _c("Book Now"), NS(where="https://irctc.co.in/"))
    assert a.has(_at("Book Now"), None, NS(where="https://irctc.co.in/"))


def test_attaching_again_after_a_yes_to_attach_is_not_asked():
    a = approvals.Approvals()
    a.grant(CLICK, _c("Attach"), WA, "check:upload")
    assert a.has(_at("Attach paperclip"), None, WA, "check:upload")
    assert not a.has(CLICK, _c("Send"), WA, "check:needs_confirm")  # attaching is not sending


# -- attaching is a step of the asked send ---------------------------------------------------------------------------
def _attach_obs(name="Attach"):
    return Observation(lane=Lane.DESKTOP, controls=(Control(ref=1, role="button", name=name),), where="WhatsApp",
                       title="WhatsApp")


@pytest.mark.parametrize("name", ["Attach", "Attach paperclip", "Upload"])
def test_attach_in_a_request_that_sends_asks_nothing(name):
    v = tiers.check(CLICK, _attach_obs(name), task_scope.build(GOAL))
    assert v.allowed, v


def test_attach_in_a_request_that_does_not_send_still_asks():
    v = tiers.check(CLICK, _attach_obs(), task_scope.build("open whatsapp"))
    assert not v.allowed and v.reason_code == "upload"


def test_a_name_that_attaches_and_sends_still_asks():
    v = tiers.check(CLICK, _attach_obs("Upload and send"), task_scope.build(GOAL))
    assert not v.allowed


def test_the_trust_gate_agrees_attach_is_a_step_of_the_send():
    sc = tasks_mod.Scope(rules=gate_scope.send_to_person(GOAL))
    assert any(r.action == "send" for r in sc.rules)
    assert gate.control_tier("click", {"role": "button", "name": "Attach"}, "Attach", sc) == "reversible"
    assert gate.control_tier("click", {"role": "button", "name": "Send"}, "Send", sc) == "irreversible"
    assert gate.control_tier("click", {"role": "button", "name": "Attach"}, "Attach",
                             tasks_mod.Scope(rules=())) == "irreversible"


@pytest.mark.parametrize("goal,who", [(GOAL, "message to Chetan"), ("share the file with Priya", "message to Priya"),
                                      ("send the photo to Chetan Patel please", "message to Chetan Patel")])
def test_a_send_to_a_person_is_read_by_code_when_the_model_gives_nothing(goal, who):
    assert gate_scope.send_to_person(goal) == (tasks_mod.ScopeRule("send", who),)


@pytest.mark.parametrize("goal", ["open whatsapp", "don't send anything to chetan", "send it to the team"])
def test_no_send_rule_from_other_words(goal):
    assert gate_scope.send_to_person(goal) == ()


async def test_a_model_timeout_still_leaves_the_send_rule(monkeypatch):
    import asyncio

    async def slow(goal):
        await asyncio.sleep(1)

    monkeypatch.setattr(gate_scope, "_ask", slow)
    monkeypatch.setattr(gate_scope, "TIMEOUT_S", 0.01)
    s, info = await gate_scope.build(GOAL)
    assert info["outcome"] == "timeout" and s.rules == (tasks_mod.ScopeRule("send", "message to Chetan"),)


# -- the whole task: one card ---------------------------------------------------------------------------------------
@pytest.fixture
def drive():
    modes.set_consent(Mode.DRIVE, True)
    yield Mode.DRIVE
    modes.set_consent(Mode.DRIVE, False)


async def test_screenshot_to_chetan_asks_once_and_sends(drive):
    s = Screen("chat", [FakeControl("button", "Attach"), FakeControl("textbox", "Type a message to Chetan De Gea"),
                        FakeControl("button", "Send 1 selected")],
               data_text="Chetan De Gea", title="WhatsApp", where="WhatsApp")
    d = FakeDriver([s], lane=Lane.DESKTOP)
    host = RecHost()
    # the live run: Attach, Attach again (the menu had moved), then Send, then Send again (a missed click)
    plan = ScriptedPlanner(["click @1\n", "click @1\n", "click @3\n", 'click @3\ndone "Sent it to Chetan."\n'])
    res = await Engine(goal=GOAL, driver=d, planner=plan, host=host, actor=DirectActor(d), mode=drive).run()
    assert res.outcome == "done", res
    assert len(host.cards) == 1, host.cards
    assert host.cards[0].startswith("Send it to Chetan De Gea"), host.cards


async def test_saying_no_to_the_send_sends_nothing(drive):
    s = Screen("chat", [FakeControl("textbox", "Type a message to Chetan De Gea"), FakeControl("button", "Send")],
               data_text="Chetan De Gea", title="WhatsApp", where="WhatsApp")
    d = FakeDriver([s], lane=Lane.DESKTOP)
    host = RecHost(confirm=False)
    plan = ScriptedPlanner(["click @2\n"])
    res = await Engine(goal=GOAL, driver=d, planner=plan, host=host, actor=DirectActor(d), mode=drive).run()
    assert res.outcome == "declined" and not any(c[0] == "act" for c in d.calls)


def test_the_send_card_says_to_whom():
    obs = Observation(lane=Lane.DESKTOP, controls=(Control(ref=1, role="textbox", name="Type a message to Chetan De Gea"),),
                      where="WhatsApp", title="WhatsApp")
    assert asked_send.send_card(obs, "Send 1 selected") == \
        "Send it to Chetan De Gea on WhatsApp now? I can't read the message box."
    bare = Observation(lane=Lane.DESKTOP, controls=(), where="WhatsApp", title="WhatsApp")
    assert asked_send.send_card(bare, "Send") == (
        'Send it now? Oculiz will press "Send" on WhatsApp. I can\'t read the message box. I can\'t see who it goes to.')


def test_in_a_task_that_sends_a_link_on_another_site_never_asks():
    """Live, 21 Dec: the book's title link and its ratings link on Amazon asked, again and again, in "open the
    reviews ... and send it to Chetan on WhatsApp"; the Send press is the one card."""
    from backend.companion import act, gate

    sc = tasks_mod.Scope(rules=gate_scope.send_to_person(GOAL))
    for name in ("The Inner Game of Tennis: The Classic Guide", "10,714 ratings"):
        assert gate.control_tier("click", {"role": "link", "name": name}, name, sc) == act.REVERSIBLE
    assert gate.control_tier("click", {"role": "button", "name": "Send"}, "Send", sc) == act.IRREVERSIBLE


async def test_a_no_answer_on_the_gates_card_ends_the_task_instead_of_asking_again():
    """Live, 21 Dec: the gate's card got no answer, the planner tried the next link, the gate asked again, three
    times. A no (or no answer) on any card ends the task, once."""
    from backend.companion.engine.loop import DECLINED, Engine
    from backend.companion.engine.planner import ScriptedPlanner
    from backend.companion.autopilot.types import ActResult
    from tests.engine_fakes import RecHost, mail_driver
    from backend.companion.engine import modes
    from backend.companion.engine.modes import Mode

    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    d = mail_driver()
    calls = []

    async def actor(cmd, ctl, obs, confirmed):
        calls.append(cmd)
        return ActResult(False, reason="declined")

    res = await Engine(goal="open the reviews and send it to Chetan", driver=d,
                       planner=ScriptedPlanner(["click @1\n", "click @2\n", "click @3\n"]), host=RecHost(),
                       actor=actor).run()
    assert res.outcome == DECLINED and len(calls) == 1


def test_in_a_task_that_sends_opening_the_recipients_chat_never_asks():
    """Live, 21 Dec: 'Click "Chetan De Gea" in WhatsApp' asked, in "... send it to Chetan on WhatsApp". Any other
    button still asks (F19: an unknown word may be that language's Send)."""
    from backend.companion import act, gate

    sc = tasks_mod.Scope(rules=gate_scope.send_to_person(GOAL))
    for name in ("Chetan De Gea", "Chetan", "Attach"):
        assert gate.control_tier("click", {"role": "button", "name": name}, name, sc) == act.REVERSIBLE, name
    for name in ("Send", "", "Skicka", "Send to Chetan", "Sam Jones"):
        assert gate.control_tier("click", {"role": "button", "name": name}, name, sc) == act.IRREVERSIBLE, name


def test_a_form_still_asks_on_any_button():
    from backend.companion import act, gate

    sc = tasks_mod.Scope(rules=(tasks_mod.ScopeRule("submit", "the feedback form"),))
    assert gate.control_tier("click", {"role": "button", "name": "Next"}, "Next", sc) == act.IRREVERSIBLE


def test_files_is_told_it_is_one_step_and_never_speaks_for_the_rest():
    """Live, 21 Dec: Files said "I can't send WhatsApp messages, so you'll need to attach the screenshot to Chetan
    yourself" and the engine then pasted it into the chat."""
    from types import SimpleNamespace

    from backend.companion.terminal import engine as term

    rc = SimpleNamespace(cwd="C:/Users/me", home="C:/Users/me", os_name="win")
    st = SimpleNamespace(rc=rc, packet=None, office=None, rounds=1, max_rounds=4)
    turn = SimpleNamespace(user_text=GOAL, files_step="take a screenshot and save it in Downloads")
    text = term._user(turn, st, [])
    assert "YOUR STEP" in text and "take a screenshot and save it in Downloads" in text and "can't do the rest" in text
    turn.files_step = None
    assert "YOUR STEP" not in term._user(turn, st, [])


def test_a_task_may_spend_about_twenty_looks():
    from backend.companion.engine.loop import EngineLimits

    assert EngineLimits().max_credits >= 60
