"""Answering Oculiz's own card is not taking over the mouse.

Live, 19 Dec 2026 (Windows): "open wikipedia page of doom" asked "Which Wikipedia page do you want? Doctor Doom /
Avengers: Doomsday". The user moved the mouse to the card and clicked Doctor Doom; the takeover watch saw the cursor
far from where Oculiz had left it (1568,530 -> 876,958) and the task stopped (takeover:mouse, "Stopped.") instead of
opening the page. While a card waits, and for a moment after it is answered, the mouse, clicks and keys are the user
answering Oculiz; a real takeover afterwards still stops the task.
"""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import act
from backend.companion.autopilot.desktop import signals as sig_mod
from backend.companion.autopilot.desktop.signals import Signals


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def world(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(act.time, "monotonic", clock)
    monkeypatch.setattr(act, "CONFIRMS", act.Confirms())
    cursor = {"p": (1568.0, 530.0)}
    s = Signals(lambda: cursor["p"], clock=clock)
    s.start(poll=False)  # Oculiz left the cursor here
    return s, cursor, clock


def _open_card():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    async def opened():
        return act.CONFIRMS.open(("choice_0", "choice_1", "cancel", "dismiss"))

    cid, fut = loop.run_until_complete(opened())
    return loop, cid, fut


def test_moving_to_the_card_and_clicking_it_is_not_a_takeover(world):
    s, cursor, clock = world
    loop, cid, fut = _open_card()
    try:
        for p in ((1400.0, 600.0), (1100.0, 800.0), (876.0, 958.0)):  # the hand goes to the card
            cursor["p"] = p
            clock.t += 0.25
            s.tick()
        s.on_event({"kind": "click", "x": 876, "y": 958})               # and clicks "Doctor Doom"
        assert act.CONFIRMS.answer(cid, "choice_0")
        loop.run_until_complete(asyncio.sleep(0))
        clock.t += 0.1
        s.on_event({"kind": "click", "x": 876, "y": 958})               # the click's event can come after the answer
        cursor["p"] = (900.0, 900.0)                                    # the hand drifts back
        clock.t += 0.5
        s.tick()
        assert not s.pause_requested()
        clock.t += sig_mod.CARD_GRACE_S
        s.tick()  # past the grace: the point is where the hand rested, so resting there is fine
        assert not s.pause_requested()
    finally:
        loop.close()


def test_enter_or_esc_on_a_card_is_not_a_takeover(world):
    s, _cursor, clock = world
    loop, cid, _fut = _open_card()
    try:
        s.on_event({"kind": "key_pressed"})
        act.CONFIRMS.close(cid)
        clock.t += 0.2
        s.on_event({"kind": "key_pressed"})
        assert not s.pause_requested()
    finally:
        loop.close()


def test_a_real_takeover_after_the_card_still_stops(world):
    s, cursor, clock = world
    loop, cid, _fut = _open_card()
    try:
        cursor["p"] = (876.0, 958.0)
        s.tick()
        act.CONFIRMS.answer(cid, "choice_0")
        clock.t += sig_mod.CARD_GRACE_S + 0.1
        s.tick()  # the new point: where the hand is after answering
        cursor["p"] = (300.0, 200.0)  # later, the user grabs the mouse while Oculiz drives
        clock.t += 0.25
        s.tick()
        assert s.pause_requested() and s.why == "mouse"
    finally:
        loop.close()


def test_a_click_after_the_grace_still_stops(world):
    s, _cursor, clock = world
    loop, cid, _fut = _open_card()
    try:
        act.CONFIRMS.answer(cid, "cancel")
        clock.t += sig_mod.CARD_GRACE_S + 0.1
        s.on_event({"kind": "click", "x": 10, "y": 10})
        assert s.pause_requested() and s.why == "click"
    finally:
        loop.close()


def test_with_no_card_moving_the_mouse_is_still_a_takeover(world):
    s, cursor, clock = world
    cursor["p"] = (876.0, 958.0)
    clock.t += 0.25
    s.tick()
    assert s.pause_requested() and s.why == "mouse"


# -- the whole engine: the "doom" request, end to end (no model, no real input) ----------------------------------------

from backend.companion.autopilot.fake_driver import FakeDriver  # noqa: E402
from backend.companion.engine import modes, quick  # noqa: E402
from backend.companion.engine.loop import DONE, STOPPED, Engine  # noqa: E402
from backend.companion.engine.modes import Mode  # noqa: E402
from backend.companion.engine.planner import ScriptedPlanner  # noqa: E402
from backend.companion.engine.safety import Safety  # noqa: E402
from tests.engine_fakes import DirectActor, RecHost, mail_driver  # noqa: E402


class WatchedDriver(FakeDriver):
    """A FakeDriver with the real takeover watch (Signals) on a fake cursor."""

    def __init__(self, base: FakeDriver, cursor: dict):
        self.__dict__.update(base.__dict__)
        self.cursor = cursor
        self.signals = Signals(lambda: cursor["p"])
        self.signals.start(poll=False)

    def pause_requested(self) -> bool:
        self.signals.tick()
        return self.signals.pause_requested()

    def carry_on(self) -> None:
        self.signals.carry_on()

    async def act(self, command):
        self.signals.expect()
        try:
            return await super().act(command)
        finally:
            self.signals.done_acting()


class CardHost(RecHost):
    """The overlay: a real card (act.CONFIRMS); the user moves the mouse to it and clicks the first choice."""

    def __init__(self, driver: WatchedDriver, after_s: float = 0.0):
        super().__init__()
        self.d, self.after_s = driver, after_s

    async def ask(self, question, choices):
        self.asked.append(question)
        cid, fut = act.CONFIRMS.open(("choice_0", "choice_1", "cancel", "dismiss"))
        for p in ((1400.0, 600.0), (876.0, 958.0)):
            self.d.cursor["p"] = p
            self.d.signals.tick()
            await asyncio.sleep(0)
        self.d.signals.on_event({"kind": "click", "x": 876, "y": 958})
        act.CONFIRMS.answer(cid, "choice_0")
        await fut
        act.CONFIRMS.close(cid)
        self.d.signals.on_event({"kind": "click", "x": 876, "y": 958})  # the click's event, after the answer
        self.d.cursor["p"] = (890.0, 940.0)                               # the hand drifts back
        if self.after_s:
            await asyncio.sleep(self.after_s)
        return list(choices)[0]


def _doom_engine(cursor, after_s=0.0, extra=""):
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    d = WatchedDriver(mail_driver(), cursor)
    host = CardHost(d, after_s)
    actor = DirectActor(d)
    plan = ScriptedPlanner(['scroll down\nask "Which Wikipedia page do you want?" ["Doctor Doom", "Avengers: Doomsday"]\n',
                            f'{extra}scroll down\ndone "Opened Doctor Doom."\n'])
    eng = Engine(goal="open wikipedia page of doom", driver=d, planner=plan, host=host, actor=actor,
                 safety=Safety(quick.ScriptedQuick({quick.RISK: 0.0})))
    return eng, actor, d


async def test_the_doom_request_carries_on_after_the_card_is_answered_with_the_mouse(monkeypatch):
    monkeypatch.setattr(act, "CONFIRMS", act.Confirms())
    eng, actor, _d = _doom_engine({"p": (1568.0, 530.0)})
    res = await eng.run()
    assert res.outcome == DONE, eng.trace.records[-3:]
    assert [c[0].kind.value for c in actor.calls].count("scroll") == 2  # it went on after the answer


async def test_grabbing_the_mouse_later_in_the_same_task_still_stops_it(monkeypatch):
    monkeypatch.setattr(act, "CONFIRMS", act.Confirms())
    monkeypatch.setattr(sig_mod, "CARD_GRACE_S", 0.05)
    cursor = {"p": (1568.0, 530.0)}
    eng, actor, d = _doom_engine(cursor, after_s=0.1)
    orig = actor.__call__

    async def user_grabs_it(cmd, ctl, obs, confirmed):
        r = await orig(cmd, ctl, obs, confirmed)
        if len(actor.calls) == 2:  # after the card, while Oculiz drives again
            cursor["p"] = (200.0, 150.0)
        return r

    eng.actor = user_grabs_it
    res = await eng.run()
    assert res.outcome == STOPPED


def test_a_card_left_by_a_turn_that_is_gone_never_holds_the_watch(world):
    s, cursor, clock = world
    loop, cid, fut = _open_card()
    loop.close()  # its turn ended without closing the card
    cursor["p"] = (876.0, 958.0)
    clock.t += 0.25
    s.tick()
    assert s.pause_requested() and s.why == "mouse"


def test_the_driving_bar_being_up_never_holds_the_watch(world):
    """The "Oculiz is driving" bar (Stop / Carry on) is a card that stays up the whole task: not a question."""
    s, cursor, clock = world
    loop = asyncio.new_event_loop()
    try:
        async def bar():
            return act.CONFIRMS.open(("stop", "carry_on"), status=True)

        cid, _fut = loop.run_until_complete(bar())
        cursor["p"] = (876.0, 958.0)
        clock.t += 0.25
        s.tick()
        assert s.pause_requested() and s.why == "mouse"
        act.CONFIRMS.answer(cid, "carry_on")
        assert not act.CONFIRMS.up(sig_mod.CARD_GRACE_S)  # answering the bar starts no grace either
    finally:
        loop.close()
