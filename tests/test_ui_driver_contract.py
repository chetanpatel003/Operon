"""The Driver contract (tests/ui_driver_contract.py) run against FakeDriver, plus FakeDriver's own scripting."""

from __future__ import annotations

from backend.companion.autopilot import errors
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Command, CommandKind

from ui_driver_contract import DriverContract


def contract_screens() -> list[Screen]:
    return [
        Screen("start", [FakeControl("textbox", "Name"), FakeControl("textbox", "Password", secure=True, value="x"),
                         FakeControl("button", "Hidden", hidden=True), FakeControl("button", "Next"),
                         FakeControl("button", "Cancel")],
               data_text="Contract page", where="http://127.0.0.1/contract.html", on={"Next": "after"}),
        Screen("after", [FakeControl("textbox", "Name"), FakeControl("button", "Cancel")], data_text="Thanks"),
    ]


class TestFakeDriverContract(DriverContract):
    async def make_driver(self):
        return FakeDriver(contract_screens())

    def simulate_stop(self, driver):
        driver.stop()

    def simulate_pause(self, driver):
        driver.pause()


async def test_fake_driver_records_calls_and_plays_scripted_results():
    d = FakeDriver(contract_screens(), results=[ActResult(ok=False, changed=False, reason=errors.NOTHING_CHANGED)])
    obs = await d.observe()
    nxt = next(c for c in obs.controls if c.name == "Next")
    r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
    assert r.reason == errors.NOTHING_CHANGED and d.current == "start"  # the scripted result, nothing done
    r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
    assert r.ok and r.changed and d.current == "after"
    assert [c[0] for c in d.calls] == ["observe", "act", "act"]


async def test_fake_driver_types_selects_goes_back_and_waits():
    d = FakeDriver(contract_screens())
    obs = await d.observe()
    name = next(c for c in obs.controls if c.name == "Name")
    r = await d.act(Command(CommandKind.TYPE, ref=name.ref, text="Ada"))
    assert r.ok and r.changed
    assert next(c for c in (await d.observe()).controls if c.name == "Name").value == "Ada"
    await d.act(Command(CommandKind.CLICK, ref=next(c for c in obs.controls if c.name == "Next").ref))
    assert (await d.act(Command(CommandKind.WAIT_FOR, text="Thanks"))).ok
    assert (await d.act(Command(CommandKind.WAIT_FOR, text="Nope"))).reason == errors.STEP_TIMEOUT
    assert (await d.act(Command(CommandKind.BACK))).changed and d.current == "start"
    # say/ask/done are the loop's, never a driver's
    assert (await d.act(Command(CommandKind.DONE, text="ok"))).reason == errors.NOT_SUPPORTED


async def test_fake_driver_pause_resumes_and_refs_survive_screens():
    d = FakeDriver(contract_screens())
    d.pause()
    assert d.pause_requested()
    d.resume()
    assert not d.pause_requested()
    before = {c.name: c.ref for c in (await d.observe()).controls}
    d.current = "after"
    after = {c.name: c.ref for c in (await d.observe()).controls}
    assert after["Name"] == before["Name"]
