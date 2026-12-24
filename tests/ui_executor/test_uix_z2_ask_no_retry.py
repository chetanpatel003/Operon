"""F235 (UIX-Z, Z2): a click the user approved on a card (Tier ASK) that ran and showed no change is never tried again:
no second click, no Enter, no new card. The step goes to the user with a line written by code.
Offline: FakeDriver, the real loop and the real default verify."""

from __future__ import annotations

from uix_loop_helpers import FakeHost, ScriptDecider, Trace, ref

from backend.companion.autopilot import errors, loop as L
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen


def page(*, focused=True, moved=False):
    """"Book now" holds focus after a click that changed nothing (so a retry by Enter would land on it)."""
    state = frozenset({"focused"}) if focused else frozenset()
    d = FakeDriver([Screen("a", [FakeControl("button", "Book now", state=state)], data_text="Hotel Sea View",
                           where="https://a.test/")])
    return d


async def run(d):
    host, trace = FakeHost(), Trace()
    ap = L.Autopilot(goal="book the hotel on a.test", driver=d, host=host, trace=trace, enabled=lambda: True,
                     decider=ScriptDecider([lambda o: f'click @{ref(o, "Book now")}', 'done "x"']))
    return await ap.run(), host, trace


def sent(d):
    return [c[1].key or c[1].kind.value for c in d.calls if c[0] == "act"]


async def test_an_approved_ask_click_that_changes_nothing_is_clicked_once_and_handed_over():
    d = page()
    res, host, trace = await run(d)
    assert len(host.cards) == 1, host.cards  # the one card the user answered
    assert sent(d) == ["click"]  # no second click, no Enter
    assert (res.state, res.reason) == (L.TO_GUIDE, errors.HANDED_TO_GUIDE)
    line = host.guides[0][1]
    assert line.startswith('I clicked "Book now", but nothing has changed yet, and I haven\'t tried again'), line


async def test_nor_when_the_driver_could_not_click_it():
    from backend.companion.autopilot.types import ActResult

    d = page()
    d.results = [ActResult(False, reason=errors.NO_SUCH_CONTROL)]
    res, host, _ = await run(d)
    assert sent(d) == ["click"] and len(host.cards) == 1 and res.state == L.TO_GUIDE
    assert host.guides[0][1].startswith('I couldn\'t click "Book now"')
