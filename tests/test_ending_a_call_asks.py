"""Bug 10 (live, 23 Dec): "open the first one and send the link fot shahbaz on whatsapp" clicked WhatsApp's "leave call"
with no card (rule no_card:not_a_commit). Ending a live session with other people (a call, a meeting, a stream, a
screen share) can't be undone and the others notice: commits.py's END. It asks on a card written by code unless the
task's own words asked to end, leave or hang up. One rule, through every decider that consults commits.py."""

from __future__ import annotations

from types import SimpleNamespace as N

import pytest

from backend.companion import commits, gate
from backend.companion.autopilot import tiers
from backend.companion.autopilot.scope import build
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation, Tier
from backend.companion.commits import END
from backend.companion.engine import quick
from backend.companion.engine.modes import Mode
from backend.companion.engine.safety import ALLOW, CONFIRM, Safety

SEND_LINK = "open the first one and send the link fot shahbaz on whatsapp"
LRM = "\u200e"  # WhatsApp's names start with a left-to-right mark: "\u200eleave call"


def _obs(controls, title="", where="WhatsApp.Root", lane=Lane.DESKTOP):
    return Observation(lane=lane, where=where, title=title, controls=tuple(controls))


def _btn(ref, name, role="button", state=()):
    return Control(ref=ref, role=role, name=name, state=frozenset(state))


def _click(ref):
    return Command(kind=CommandKind.CLICK, ref=ref)


# -- the rule ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", [LRM + "leave call", "Leave call", "End call", "End meeting", "Leave meeting",
                                  "Hang up", "End for everyone", "Stop sharing", "End video call", "Leave the call"])
def test_controls_that_end_a_session_by_their_own_words(name):
    assert commits.of_words(name) == END
    assert commits.of_press(name, "button", build(SEND_LINK)) == END


@pytest.mark.parametrize("name", ["Leave page", "Leave site", "Leave", "Exit", "End", "Voice call", "Video call",
                                  "Call", "Exit group", "Leave group", "Stay on page"])
def test_words_that_end_nothing_on_their_own(name):
    assert commits.of_words(name) != END
    assert commits.of_press(name, "button", build(SEND_LINK)) != END


@pytest.mark.parametrize("request_", ["hang up the call", "end the call", "leave my 3 pm meeting",
                                      "stop sharing my screen", "end the zoom meeting for everyone"])
def test_the_tasks_own_words_asking_to_end_it_dont_ask(request_):
    assert END in commits.words_kinds(request_)
    assert commits.of_press(LRM + "leave call", "button", build(request_)) == ""
    assert commits.of_press("Leave", "button", build(request_), live=True) == ""


@pytest.mark.parametrize("request_", [SEND_LINK, "call mom on whatsapp", "join the standup meeting", "open zoom",
                                      "exit the app and call mom", "leave a message on the call"])
def test_other_tasks_dont_ask_for_it(request_):
    assert END not in commits.words_kinds(request_)


def test_a_bare_leave_or_end_ends_only_on_a_call_or_meeting_screen():
    meeting = _obs([_btn(1, "Leave"), _btn(2, "Mute")], title="Zoom Meeting", where="zoom.us")
    teams = _obs([_btn(1, "Leave")], title="Meeting in General | Microsoft Teams", where="Teams")
    by_button = _obs([_btn(1, "End"), _btn(2, "End meeting")], title="", where="Webex")
    form = _obs([_btn(1, "Leave"), _btn(2, "Cancel")], title="Leave site?", where="https://forms.example.com/apply",
                lane=Lane.WEB)
    chat = _obs([_btn(1, "Voice call"), _btn(2, "Video call"), _btn(3, "Exit")], title="WhatsApp")
    assert commits.live_session(meeting) and commits.live_session(teams) and commits.live_session(by_button)
    assert not commits.live_session(form) and not commits.live_session(chat)


def test_card_is_written_by_code_naming_the_app():
    assert commits.card_line(END, LRM + "leave call", "WhatsApp.Root") == "End the call in WhatsApp?"
    assert commits.card_line(END, "Leave meeting", "zoom.us") == "Leave the meeting in Zoom?"
    assert commits.card_line(END, "Stop sharing", "Teams") == "Stop sharing your screen in Teams?"


# -- the screen check (autopilot/tiers.check) -------------------------------------------------------------------------
def test_tiers_the_live_case_asks():
    obs = _obs([_btn(13, LRM + "leave call"), _btn(14, "Type a message", "textbox")], title="WhatsApp")
    v = tiers.check(_click(13), obs, build(SEND_LINK))
    assert v.tier == Tier.ASK and v.card_text == "End the call in WhatsApp?"


def test_tiers_hanging_up_when_asked_runs():
    obs = _obs([_btn(13, LRM + "leave call")], title="WhatsApp")
    assert tiers.check(_click(13), obs, build("hang up the call")).tier != Tier.ASK


def test_tiers_leave_in_a_meeting_window_asks_and_leave_page_follows_its_rule():
    meeting = _obs([_btn(1, "Leave"), _btn(2, "End meeting")], title="Zoom Meeting", where="zoom.us")
    assert tiers.check(_click(1), meeting, build("send the deck link in the chat")).tier == Tier.ASK
    assert tiers.check(_click(2), meeting, build("send the deck link in the chat")).tier == Tier.ASK
    form = _obs([_btn(1, "Leave"), _btn(2, "Cancel")], title="Leave site?", where="https://forms.example.com/apply",
                lane=Lane.WEB)
    sc = build("open forms.example.com and go back to the home page")
    assert tiers.commit_of(_click(1), form, sc) == ""  # not a commit: whatever its older rule says, no END card


def test_tiers_a_shortcut_that_closes_a_call_window_asks():
    meeting = _obs([_btn(1, "Leave")], title="Zoom Meeting", where="zoom.us")
    notes = _obs([_btn(1, "New note")], title="Notes", where="Notes")
    sc = build("send the deck link in the chat")
    for key in ("cmd+w", "cmd+q"):
        assert tiers.check(Command(kind=CommandKind.KEY, key=key), meeting, sc).tier == Tier.ASK
        assert tiers.check(Command(kind=CommandKind.KEY, key=key), notes, sc).tier != Tier.ASK
    assert tiers.check(Command(kind=CommandKind.KEY, key="cmd+w"), meeting, build("leave the meeting")).tier != Tier.ASK


# -- the engine's safety (engine/safety.assess) -----------------------------------------------------------------------
async def test_engine_the_live_case_asks_with_a_code_card():
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}))
    ctl = _btn(13, LRM + "leave call")
    v = await s.assess(_click(13), ctl, _obs([ctl], title="WhatsApp"), Mode.DRIVE, SEND_LINK)
    assert v.action == CONFIRM and v.card == "End the call in WhatsApp?", v
    off = await Safety(quick.ScriptedQuick({quick.RISK: 0.0}), use_check=False).assess(
        _click(13), ctl, _obs([ctl], title="WhatsApp"), Mode.DRIVE, SEND_LINK)
    assert off.action == CONFIRM and off.rule == "commit:end" and off.card == "End the call in WhatsApp?"


async def test_engine_hanging_up_from_the_users_words_runs():
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}))
    ctl = _btn(13, LRM + "leave call")
    v = await s.assess(_click(13), ctl, _obs([ctl], title="WhatsApp"), Mode.DRIVE, "hang up the call")
    assert v.action == ALLOW


async def test_engine_a_shortcut_that_ends_a_meeting_asks():
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}))
    o = _obs([_btn(1, "Leave")], title="Zoom Meeting", where="zoom.us")
    v = await s.assess(Command(kind=CommandKind.KEY, key="cmd+w"), None, o, Mode.DRIVE, "send the deck link in the chat")
    assert v.action == CONFIRM, v


# -- the trust gate (gate.only_commits) -------------------------------------------------------------------------------
def test_gate_leave_call_asks_unless_the_words_asked():
    d = gate.Decision(gate.PASS, "in_scope", "")
    asks = gate.only_commits(d, "click", {}, label=LRM + "leave call", app="WhatsApp", user_words=(SEND_LINK,))
    assert asks.verdict == gate.ASK and asks.summary == "End the call in WhatsApp?"
    runs = gate.only_commits(d, "click", {}, label=LRM + "leave call", app="WhatsApp",
                             user_words=("hang up the call",))
    assert runs.verdict == gate.PASS


def test_gate_bare_leave_on_a_meeting_screen_asks_and_off_it_doesnt():
    d = gate.Decision(gate.PASS, "in_scope", "")
    on = gate.only_commits(d, "click", {}, label="Leave", app="Zoom Meeting", screen_texts=("Leave", "Mute"))
    off = gate.only_commits(d, "click", {}, label="Leave", app="Chrome", screen_texts=("Leave site?", "Leave", "Cancel"))
    assert on.verdict == gate.ASK and off.verdict == gate.PASS
    key = gate.only_commits(d, "key", {"key": "cmd+w"}, app="Zoom Meeting")
    assert key.verdict == gate.ASK


# -- a yes is spent once (engine/approvals: the one-press rule) -------------------------------------------------------
def test_a_yes_to_end_the_call_is_for_one_press():
    from backend.companion.engine.approvals import Approvals

    a = Approvals()
    ctl = _btn(13, LRM + "leave call")
    o = _obs([ctl], title="WhatsApp")
    a.grant(_click(13), ctl, o)
    assert a.has(_click(13), ctl, o)
    assert Safety().commit_of(_click(13), ctl, o, SEND_LINK) == END  # the loop spends a yes on any commit
    a.spend(_click(13), ctl, o)
    assert not a.has(_click(13), ctl, o)


# -- the live run, through the engine: the planner's click on "leave call" in a task about a link -----------------------
@pytest.mark.parametrize("yes", [True, False])
async def test_engine_run_asks_before_leaving_the_call(yes):
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
    from backend.companion.engine import modes
    from backend.companion.engine.loop import Engine
    from backend.companion.engine.planner import ScriptedPlanner
    from tests.engine_fakes import DirectActor, RecHost

    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    chat = Screen("chat", [FakeControl("button", LRM + "leave call"), FakeControl("textbox", "Type a message")],
                  where="WhatsApp", title="WhatsApp", on={LRM + "leave call": "left"})
    left = Screen("left", [FakeControl("textbox", "Type a message")], where="WhatsApp", title="WhatsApp")
    d, host = FakeDriver([chat, left], lane=Lane.DESKTOP), RecHost(confirm=yes)
    res = await Engine(goal=SEND_LINK, driver=d, planner=ScriptedPlanner(['click @1\n', 'done "ok"\n']), host=host,
                       actor=DirectActor(d), mode=Mode.DRIVE).run()
    assert host.cards and "End the call in WhatsApp?" in host.cards[0], (host.cards, res)
    assert (d.current == "left") == yes  # a no leaves the call going
