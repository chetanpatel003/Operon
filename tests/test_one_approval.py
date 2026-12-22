"""One safety policy per task (architecture item 4, 18 Dec): the user's yes is asked once and honoured by every check
underneath (the engine's, the trust gate's, the opener's); never wider, and never over a refusal."""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from backend.companion import scope as gate_scope, tasks as tasks_mod
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Command, CommandKind, Lane
from backend.companion.engine import approvals, modes
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture
def drive():
    modes.set_consent(Mode.DRIVE, True)
    yield Mode.DRIVE
    modes.set_consent(Mode.DRIVE, False)


def _ctl(name, role="button"):
    return NS(name=name, role=role)


def test_a_yes_covers_exactly_that_action_on_that_control_on_that_site():
    a = approvals.Approvals()
    on_irctc = NS(where="https://www.irctc.co.in/booking")
    click = Command(kind=CommandKind.CLICK, ref=3)
    a.grant(click, _ctl("Book Now"), on_irctc)
    assert a.has(Command(kind=CommandKind.CLICK, ref=9), _ctl("book  now"), on_irctc)        # same control, new ref
    assert not a.has(click, _ctl("Pay Now"), on_irctc)                                       # another control
    assert not a.has(click, _ctl("Book Now"), NS(where="https://www.makemytrip.com/"))       # another site
    assert not a.has(Command(kind=CommandKind.TYPE, ref=3, text="x"), _ctl("Book Now"), on_irctc)  # another action
    a.grant(click, _ctl(""), on_irctc)
    assert not a.has(click, _ctl(""), on_irctc)                                              # nameless: never kept


def test_the_yes_reaches_the_trust_gate_as_the_same_narrow_rule():
    task = tasks_mod.TaskRecord("book the 6pm train", "engine")
    a = approvals.Approvals(task)
    a.grant(Command(kind=CommandKind.CLICK, ref=3), _ctl("Book Now"), NS(where="https://irctc.co.in/"))
    assert gate_scope.approved(task.scope, "click", "Book Now")
    assert not gate_scope.approved(task.scope, "click", "Pay Now")


async def test_the_same_risky_click_twice_in_a_task_asks_once(drive):
    s = Screen("drafts", [FakeControl("button", "Delete draft")], data_text="Drafts", title="Drafts", where="Mail")
    d = FakeDriver([s], lane=Lane.DESKTOP)
    host = RecHost()
    plan = ScriptedPlanner(['click @1\n', 'click @1\ndone "Deleted both."\n'])
    res = await Engine(goal="delete my two drafts", driver=d, planner=plan, host=host, actor=DirectActor(d),
                       mode=drive).run()
    assert res.outcome == "done" and len(host.cards) == 1


async def test_a_no_is_never_remembered_as_a_yes(drive):
    s = Screen("drafts", [FakeControl("button", "Delete draft")], data_text="Drafts", title="Drafts", where="Mail")
    d = FakeDriver([s], lane=Lane.DESKTOP)
    host = RecHost(confirm=False)
    plan = ScriptedPlanner(['click @1\n'])
    res = await Engine(goal="delete my draft", driver=d, planner=plan, host=host, actor=DirectActor(d),
                       mode=drive).run()
    assert res.outcome == "declined" and not any(c[0] == "act" for c in d.calls)
