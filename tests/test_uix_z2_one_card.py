"""F236 (UIX-Z, Z2): a step the user approved on Check's card (autopilot/tiers.py) is in the task's scope for the gate in
act(), so it shows exactly one card in total. The approval goes into the task's scope as one narrow rule from the
user's yes (tasks.widen_scope with an Approval): this action, on this control or app, nothing wider. user_asked is never
set (F85's guard, tests/test_f85_traced.py).

Offline: the real loop, Check and gate. open_app runs the real desktop driver on a recording (no app starts: conftest
records os.startfile); the click runs a driver that sends its click through act() as the desktop lane does, with the
click itself stubbed."""

from __future__ import annotations

import time

import pytest

from backend.companion import act, tasks
from backend.companion.autopilot import loop as L
from backend.companion.autopilot.desktop.driver import DesktopDriver
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import CommandKind
from tests.test_desktop_driver import Turn, World, fake_notepad, fast, installed, load  # noqa: F401  (fixtures)
from tests.ui_executor.uix_loop_helpers import FakeHost, ScriptDecider, ref

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


def task_turn(goal: str) -> Turn:
    turn = Turn()
    rec = tasks.TaskRecord(goal, "autopilot")
    rec.set_scope(tasks.Scope((), set_at=time.time()))  # the user's words named nothing the gate's scope knows
    turn.task = rec
    return turn


def cards(turn: Turn, host: FakeHost) -> int:
    return len(host.cards) + len(turn.of("confirm"))


async def test_open_app_is_never_run_by_autopilot(installed, fake_notepad):
    """F268 (Chetan, 12 Dec 2026): opening an app is Files' job, never Autopilot's, in every lane. Before PR A an
    approved open_app showed one card and started Notepad; now it is refused before any card, and the model is told
    once (tests/test_fix_apps_to_files.py)."""
    w = installed(World(load("finder"), "win", 1.0))
    turn = task_turn("write a shopping list")
    d = DesktopDriver(turn, w.window, poll=False)
    host = FakeHost()
    decider = ScriptDecider(['open app "Notepad"', 'done "x"'])
    ap = L.Autopilot(goal="write a shopping list", driver=d, host=host, enabled=lambda: True, rec=turn.task,
                     decider=decider)
    try:
        await ap.run()
    finally:
        await d.close()
    assert not fake_notepad, "Notepad was started"
    assert len(host.cards) == 0 and cards(turn, host) == 0
    assert any("That command isn't available here: open_app" in h for h in decider.requests[1].history)


class GatedDriver(FakeDriver):
    """A FakeDriver whose click goes through act() and the gate first, as DesktopDriver's does (escalate.run_step)."""

    def __init__(self, turn, screens):
        super().__init__(screens)
        self.turn = turn

    async def act(self, command):
        if command.kind == CommandKind.CLICK:
            c = next((c for c in (await self.observe()).controls if c.ref == command.ref), None)
            res = await act.act(self.turn, None, act.Action("click", {"x": 1, "y": 1}, label=c.name if c else ""),
                                profile="autopilot")
            if res.status != "ok":
                from backend.companion.autopilot import errors
                from backend.companion.autopilot.types import ActResult

                self.calls.append(("act", command))
                return ActResult(False, reason=errors.DECLINED)
        return await super().act(command)


@pytest.fixture
def no_real_click(monkeypatch):
    ran = []

    async def fake_run(turn, host, action, tier):
        ran.append(action.kind)
        turn.tr.step(action.kind, {}, "ok", tier=tier)
        return act.Result("ok")

    monkeypatch.setattr(act, "run", fake_run)
    return ran


async def test_an_approved_click_shows_one_card(no_real_click):
    turn = task_turn("book the hotel on a.test")
    d = GatedDriver(turn, [Screen("a", [FakeControl("button", "Book now")], data_text="Hotel", where="https://a.test/",
                                  on={"Book now": "b"}),
                           Screen("b", [FakeControl("text", "Booked")], data_text="Booked", where="https://a.test/ok")])
    host = FakeHost()
    ap = L.Autopilot(goal="book the hotel on a.test", driver=d, host=host, enabled=lambda: True, rec=turn.task,
                     decider=ScriptDecider([lambda o: f'click @{ref(o, "Book now")}', 'done "x"']))
    res = await ap.run()
    assert no_real_click == ["click"] and res.state == L.DONE
    assert len(host.cards) == 1 and cards(turn, host) == 1, (host.cards, turn.of("confirm"))


async def test_the_approval_is_narrow_another_control_still_asks(no_real_click):
    """The yes covers "Book now" only: another click the gate finds out of scope still asks."""
    turn = task_turn("book the hotel on a.test")
    d = GatedDriver(turn, [Screen("a", [FakeControl("button", "Book now"), FakeControl("button", "Change dates")],
                                  data_text="Hotel", where="https://a.test/", on={"Book now": "b"}),
                           Screen("b", [FakeControl("button", "Change dates")], data_text="Held for you",
                                  where="https://a.test/held")])
    host = FakeHost()
    ap = L.Autopilot(goal="book the hotel on a.test", driver=d, host=host, enabled=lambda: True, rec=turn.task,
                     decider=ScriptDecider([lambda o: f'click @{ref(o, "Book now")}',
                                            lambda o: f'click @{ref(o, "Change dates")}', 'done "x"']))
    await ap.run()
    rules = [r for r in turn.task.scope.rules]
    assert [r.on for r in rules if r.action == "approved"] == ["click|book now"]  # the yes on Check's card, only
    assert all(r.source == "user" for r in rules)
    gate_cards = [e["summary"] for e in turn.of("confirm")]
    assert len(gate_cards) == 1 and "Change dates" in gate_cards[0]  # never approved: the gate asked about it


def test_user_asked_is_still_set_only_where_f85_allows():
    from tests.test_f85_traced import test_user_asked_is_set_only_from_a_card_a_guide_click_a_skill_step_or_a_shortcut

    test_user_asked_is_set_only_from_a_card_a_guide_click_a_skill_step_or_a_shortcut()
