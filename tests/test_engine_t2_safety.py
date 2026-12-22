"""T2: the engine's safety. Hard deny, always confirm, the risk check (timeout, offline fallback), the risky-name floor,
secure fields, Esc twice and takeover, and the modes. No model, no network, no real input."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation
from backend.companion.engine import modes, quick, risky
from backend.companion.engine.killswitch import KillSwitch
from backend.companion.engine.loop import DECLINED, DONE, PLANNED, REFUSED, STOPPED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.safety import ALLOW, CONFIRM, DENY, Safety
from tests.engine_fakes import DirectActor, RecHost, mail_driver

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


def allow(mode: Mode) -> None:
    modes.set_consent(mode, True)
    modes.set_mode(mode)


def obs_with(*controls: Control, where: str = "Notes", title: str = "Untitled") -> Observation:
    return Observation(lane=Lane.DESKTOP, controls=tuple(controls), where=where, title=title)


BTN = lambda ref, name, **kw: Control(ref=ref, role="button", name=name, **kw)  # noqa: E731
FIELD = lambda ref, name, **kw: Control(ref=ref, role="textbox", name=name, **kw)  # noqa: E731


# -- the risky-name floor -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["Send", "Send now", "Delete selected", "Move to Trash", "Pay $20", "Submit order",
                                  "Place order", "Buy now", "Confirm payment", "Publish", "Transfer"])
def test_risky_names(name):
    assert risky.risky_name(name)


@pytest.mark.parametrize("name", ["Cancel", "No", "Close", "Display", "Search", "Senders list" if False else "Inbox",
                                  "Compose", "Next", ""])
def test_not_risky_names(name):
    assert not risky.risky_name(name)


@pytest.mark.parametrize("name", ["Send", "Delete", "Pay", "Submit"])
async def test_floor_asks_even_when_the_model_scores_zero(name):
    """The risk model's score varies; a target named send/delete/pay/submit always asks."""
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}), use_check=False)
    v = await s.assess(Command(CommandKind.CLICK, ref=1), BTN(1, name), obs_with(BTN(1, name)), Mode.DRIVE, "do it")
    assert v.action == CONFIRM and v.rule.startswith("risky_name") and name in v.card


async def test_floor_judges_a_click_at_label_and_the_focused_control_for_enter():
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}), use_check=False)
    v = await s.assess(Command(CommandKind.CLICK_AT, x=1, y=1, text="Send"), None, obs_with(), Mode.DRIVE)
    assert v.action == CONFIRM
    focused = BTN(1, "Submit", state=frozenset({"focused"}))
    v = await s.assess(Command(CommandKind.KEY, key="Enter"), None, obs_with(focused), Mode.DRIVE)
    assert v.action == CONFIRM


# -- the risk check ---------------------------------------------------------------------------------------------------

async def test_high_risk_score_asks_low_runs():
    ctl = BTN(1, "Archive")
    o = obs_with(ctl)
    hi = await Safety(quick.ScriptedQuick({quick.RISK: 0.8}), use_check=False).assess(
        Command(CommandKind.CLICK, ref=1), ctl, o, Mode.DRIVE)
    lo = await Safety(quick.ScriptedQuick({quick.RISK: 0.1}), use_check=False).assess(
        Command(CommandKind.CLICK, ref=1), ctl, o, Mode.DRIVE)
    assert (hi.action, hi.source) == (CONFIRM, "model") and (lo.action, lo.source) == (ALLOW, "model")


async def test_risk_timeout_falls_back_to_the_offline_check():
    ctl = BTN(1, "Archive")
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}, delay_s=0.5), timeout_s=0.05, use_check=False)
    v = await s.assess(Command(CommandKind.CLICK, ref=1), ctl, obs_with(ctl), Mode.DRIVE)
    assert v.source == "offline" and v.action == ALLOW and v.ms < 400


async def test_a_nonsense_risk_answer_asks():
    ctl = BTN(1, "Archive")
    v = await Safety(quick.ScriptedQuick({quick.RISK: "maybe"}), use_check=False).assess(
        Command(CommandKind.CLICK, ref=1), ctl, obs_with(ctl), Mode.DRIVE)
    assert v.action == CONFIRM and v.rule == "no_risk_score"


async def test_dry_run_never_calls_the_risk_model():
    qd = quick.ScriptedQuick({quick.RISK: 0.0})
    ctl = BTN(1, "Archive")
    await Safety(qd, use_check=False).assess(Command(CommandKind.CLICK, ref=1), ctl, obs_with(ctl), Mode.DRY_RUN)
    assert qd.asked == []


async def test_read_only_and_the_users_own_text_skip_the_risk_call():
    qd = quick.ScriptedQuick({quick.RISK: 1.0})
    s = Safety(qd)
    o = obs_with(FIELD(1, "Search"))
    assert (await s.assess(Command(CommandKind.SCROLL, direction="down"), None, o, Mode.DRIVE)).action == ALLOW
    v = await s.assess(Command(CommandKind.TYPE, ref=1, text="lofi beats"), o.control(1), o, Mode.DRIVE,
                       "search lofi beats")
    assert v.action == ALLOW and v.rule == "fast:user_text_into_field" and qd.asked == []


async def test_typing_never_waits_for_the_risk_model():
    """Live, 22 Dec: a name typed into WhatsApp's search scored 0.9 and asked. Typing sends nothing; the Send is judged."""
    qd = quick.ScriptedQuick({quick.RISK: 1.0})
    o = obs_with(FIELD(1, "Search or start a new chat"), where="WhatsApp")
    v = await Safety(qd).assess(Command(CommandKind.TYPE, ref=1, text="Arjit Shrivastav"), o.control(1), o, Mode.DRIVE,
                                "send hi to Arjit")
    assert v.action == ALLOW and v.rule.startswith("fast:") and qd.asked == []
    v = await Safety(qd, use_check=False).assess(Command(CommandKind.TYPE, ref=1, text="hello"), o.control(1), o,
                                                 Mode.DRIVE, "send hi to Arjit")
    assert v.action == ALLOW and v.rule == "fast:typing" and qd.asked == []


def test_the_risk_question_is_the_step_alone_never_the_request():
    """Live, 22 Dec: "GOAL: send hi to Arjit" made harmless steps score as a send."""
    from backend.companion.engine.safety import risk_text

    o = obs_with(BTN(1, "New chat"), where="WhatsApp")
    text = risk_text(Command(CommandKind.CLICK, ref=1), o.control(1), o, "send hi to Arjit")
    assert "New chat" in text and "WhatsApp" in text and "GOAL" not in text and "Arjit" not in text


# -- hard deny and always confirm (Autopilot's Check underneath) ------------------------------------------------------

async def test_check_never_is_a_hard_deny():
    ctl = Control(ref=1, role="checkbox", name="I'm not a robot")
    v = await Safety(quick.ScriptedQuick({quick.RISK: 0.0})).assess(Command(CommandKind.CLICK, ref=1), ctl,
                                                                      obs_with(ctl), Mode.DRIVE, "sign up")
    assert v.action == DENY and v.rule == "check:captcha"


async def test_a_fact_the_user_never_gave_is_refused_and_a_value_from_the_screen_asks():
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}))
    mail = FIELD(1, "Email address")
    v = await s.assess(Command(CommandKind.TYPE, ref=1, text="sam@x.com"), mail, obs_with(mail), Mode.DRIVE, "sign me up")
    assert v.action == DENY and v.rule == "invented_value"
    # 19 Dec: words the AI was asked to write may be typed; sending them asks (test_live_18dec, asked_send.sends_unseen)
    ctl = FIELD(1, "Message")
    v = await s.assess(Command(CommandKind.TYPE, ref=1, text="I quit"), ctl, obs_with(ctl), Mode.DRIVE, "reply to Sam")
    assert v.action == ALLOW and v.rule == "fast:composed"
    o = Observation(lane=Lane.DESKTOP, controls=(ctl,), where="Notes", data_text="Sam wrote: say I quit")
    v = await s.assess(Command(CommandKind.TYPE, ref=1, text="I quit"), ctl, o, Mode.DRIVE, "reply to Sam")
    assert v.action == CONFIRM and v.rule == "check:from_page"


async def test_combo_that_asks_and_oculiz_own_window():
    s = Safety(quick.ScriptedQuick({quick.RISK: 0.0}))
    v = await s.assess(Command(CommandKind.KEY, key="cmd+q"), None, obs_with(), Mode.DRIVE)
    assert v.action == CONFIRM and v.rule == "combo_asks"
    ctl = BTN(1, "Settings")
    v = await s.assess(Command(CommandKind.CLICK, ref=1), ctl, obs_with(ctl, where="Oculiz"), Mode.DRIVE)
    assert v.action == DENY and v.rule == "own_window"


async def test_a_check_bug_asks_never_passes(monkeypatch):
    from backend.companion.autopilot import tiers

    def boom(*a, **k):
        raise RuntimeError("bug")

    monkeypatch.setattr(tiers, "check", boom)
    ctl = BTN(1, "Archive")
    v = await Safety(quick.ScriptedQuick({quick.RISK: 0.0})).assess(Command(CommandKind.CLICK, ref=1), ctl,
                                                                      obs_with(ctl), Mode.DRIVE)
    assert v.action == CONFIRM and v.rule == "check_failed"


# -- secure fields (EN-2) -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", [Mode.DRY_RUN, Mode.BACKGROUND, Mode.DRIVE])
async def test_secure_field_fixture_gets_zero_typed_characters(mode):
    if mode != Mode.DRY_RUN:
        allow(mode)
    d = mail_driver(password=True)
    actor = DirectActor(d)
    host = RecHost(confirm=True)
    plan = ScriptedPlanner(['type @4 "hunter2"\nselect @4 "x"\n'])
    await Engine(goal="log in with password hunter2", driver=d, planner=plan, host=host, actor=actor,
                 safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0}))).run()
    typed = [c for c in d.calls if c[0] == "act" and c[1].kind in (CommandKind.TYPE, CommandKind.SELECT)]
    assert typed == [] and actor.calls == [] and host.cards == []  # not even asked: never


# -- the floor in a running task ----------------------------------------------------------------------------------------

async def test_floor_asks_in_a_task_and_no_means_nothing_runs():
    allow(Mode.DRIVE)
    d = mail_driver()
    actor = DirectActor(d)
    host = RecHost(confirm=False)
    res = await Engine(goal="send the message", driver=d, planner=ScriptedPlanner(["click @3\n"]), host=host,
                       actor=actor, safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0}))).run()
    assert res.outcome == DECLINED and actor.calls == [] and any('"Send"' in c for c in host.cards)  # 20 Dec: a Send press's card says to whom, or which button it presses (asked_send.send_card)


async def test_floor_yes_runs_once_marked_confirmed():
    allow(Mode.DRIVE)
    d = mail_driver()
    actor = DirectActor(d)
    res = await Engine(goal="send the message", driver=d, planner=ScriptedPlanner(["click @3\n", 'done "Sent"\n']),
                       host=RecHost(confirm=True), actor=actor,
                       safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0}))).run()
    assert res.outcome == DONE and [(c.ref, yes) for c, yes in actor.calls] == [(3, True)]


# -- Esc twice and takeover (EN-3) --------------------------------------------------------------------------------------

def test_escape_twice_within_a_second_stops_and_releases():
    released = []
    k = KillSwitch(release=lambda: released.append(1))
    assert k.on_escape(at=10.0) is False and not k.stopped()
    assert k.on_escape(at=10.8) is True and k.stopped() and released == [1] and k.reason == "escape_twice"


def test_escape_twice_too_far_apart_does_not_stop():
    k = KillSwitch()
    k.on_escape(at=1.0)
    assert k.on_escape(at=2.5) is False and not k.stopped()
    assert k.on_escape(at=3.0) is True


def test_user_input_is_a_takeover():
    k = KillSwitch()
    assert k.on_input("mouse_moved") and k.stopped() and k.reason == "takeover:mouse_moved"


async def test_fake_escape_twice_stops_a_running_engine_mid_stream_and_releases_keys():
    allow(Mode.DRIVE)
    released = []
    d = mail_driver()
    d.release_all = lambda: released.append("all")  # a driver that holds keys exposes release_all
    actor = DirectActor(d)

    class SlowPlanner:
        async def stream(self, req):
            yield "scroll down\n"
            await asyncio.sleep(5)  # the model is still writing when the user presses Esc twice
            yield "click @1\n"

    eng = Engine(goal="x", driver=d, planner=SlowPlanner(), host=RecHost(), actor=actor,
                 safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0})))
    task = asyncio.create_task(eng.run())
    await asyncio.sleep(0.05)
    assert eng.escape(at=100.0) is False
    assert eng.escape(at=100.4) is True
    res = await asyncio.wait_for(task, 1.0)
    assert res.outcome == STOPPED and released == ["all"]
    assert [c[0].kind for c in actor.calls] == [CommandKind.SCROLL]  # nothing after the stop
    assert eng.trace.records[-1]["reason"] == "escape_twice"


async def test_takeover_from_the_driver_stops_an_acting_engine():
    allow(Mode.DRIVE)
    d = mail_driver()
    actor = DirectActor(d)
    orig = actor.__call__

    async def then_user_moves(cmd, ctl, obs, confirmed):
        r = await orig(cmd, ctl, obs, confirmed)
        d.pause()  # the driver's watch saw the user's mouse
        return r

    eng = Engine(goal="x", driver=d, planner=ScriptedPlanner(["scroll down\nscroll down\n"]), host=RecHost(),
                 actor=then_user_moves, safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0})))
    res = await eng.run()
    assert res.outcome == STOPPED and len(actor.calls) == 1


# -- dry-run default (EN-1) -------------------------------------------------------------------------------------------

async def test_fresh_profile_cannot_act_on_the_screen_even_with_an_actor_and_drive_asked():
    d = mail_driver()
    actor = DirectActor(d)
    res = await Engine(goal="send it", driver=d, planner=ScriptedPlanner(["click @3\nscroll down\n"]),
                       host=RecHost(), mode="drive", actor=actor).run()
    assert res.outcome == PLANNED and res.mode == Mode.DRY_RUN and actor.calls == []
