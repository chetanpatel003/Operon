"""F230: a click that changes nothing on a checkbox, radio button or switch is never retried with Enter (it is the
wrong key, can submit a web form, and can undo a click that only landed late). The step goes to Guide.
Offline: FakeDriver, the real loop and the real default verify."""

from __future__ import annotations

import pytest
from uix_loop_helpers import FakeHost, ScriptDecider, Trace, ref

from backend.companion.autopilot import errors, loop as L
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, CommandKind

NAME = "Dark mode"
# role, state before the click, state once the click took. The web lane sends a switch as a checkbox; the desktop lane
# keeps Windows' "radiobutton", and a Windows switch that is on can arrive as a button with state "on".
TOGGLES = [("checkbox", (), ("checked",)), ("radio", (), ("selected",)), ("radiobutton", (), ("selected",)),
           ("switch", (), ("on",)), ("toggle", (), ("on",)), ("togglebutton", (), ("on",)), ("button", ("on",), ())]


class Page(FakeDriver):
    """One control. A click gives it `after` (None: nothing happens); `late`: only by the time it is found again."""

    def __init__(self, role, before=(), after=None, late=False, focused=False, **kw):
        super().__init__([Screen("a", [FakeControl(role, NAME, state=frozenset(before))], data_text="Settings",
                                 where="https://a.test/")], **kw)
        self.after, self.late = after, late
        if focused:
            c = self.screens["a"].controls[0]
            c.state = frozenset(c.state) | {"focused"}

    def _take(self):
        self.screens["a"].controls[0].state = frozenset(self.after)

    async def act(self, command):
        res = await super().act(command)
        if res.ok and command.kind == CommandKind.CLICK and self.after is not None and not self.late:
            self._take()
        return res

    async def find(self, fingerprint):
        if self.late:
            self._take()
        return await super().find(fingerprint)

    def sent(self):
        return [c[1].key or c[1].kind.value for c in self.calls if c[0] == "act"]


async def run(driver):
    host, trace = FakeHost(), Trace()
    ap = L.Autopilot(goal=f"click {NAME} on a.test", driver=driver, host=host, trace=trace, enabled=lambda: True,
                     decider=ScriptDecider([lambda o: f"click @{ref(o, NAME)}", 'done "Finished"']))
    return await ap.run(), host, trace


def handed_to_guide(res, host, trace):
    assert (res.state, res.reason) == (L.TO_GUIDE, errors.HANDED_TO_GUIDE)
    assert len(host.guides) == 1 and host.guides[0][0].name == NAME
    assert trace.rows[-1]["reason"] == errors.HANDED_TO_GUIDE
    line = host.guides[0][1]
    assert res.line == line and NAME in line
    return line


# a. nothing changes: no key is sent
@pytest.mark.parametrize("role,before,after", TOGGLES)
async def test_a_dead_toggle_gets_no_key_and_goes_to_guide(role, before, after):
    d = Page(role, before)
    res, host, trace = await run(d)
    assert d.sent() == ["click"]  # no Enter, no second click
    line = handed_to_guide(res, host, trace)
    assert line.startswith(f'I clicked "{NAME}"') and "didn't change" in line and "haven't tried again" in line


async def test_a_switch_that_turns_on_late_is_not_toggled_back():
    d = Page("button", (), ("on",), late=True)  # a Windows switch that is off looks like any button until it is on
    res, host, trace = await run(d)
    assert d.sent() == ["click"]
    handed_to_guide(res, host, trace)


async def test_a_toggle_the_driver_could_not_click_gets_no_key_and_is_not_called_clicked():
    d = Page("checkbox", results=[ActResult(False, reason=errors.NOT_SUPPORTED)])
    res, host, trace = await run(d)
    assert d.sent() == ["click"]
    line = handed_to_guide(res, host, trace)
    assert line.startswith(f'I couldn\'t click "{NAME}"') and "I clicked" not in line


# b. already checked or selected: can't tell, as before
@pytest.mark.parametrize("role,state", [("checkbox", "checked"), ("radio", "selected"), ("radiobutton", "selected")])
async def test_an_already_set_toggle_stops_with_verify_unknown(role, state):
    d = Page(role, (state,))
    res, host, trace = await run(d)
    assert (res.state, res.reason) == (L.FAILED, L.VERIFY_UNKNOWN)
    assert d.sent() == ["click"] and not host.guides


# c. plain buttons and links: a click that went through is never made again either, focused or not (bug 87)
@pytest.mark.parametrize("role", ["button", "link"])
async def test_a_dead_button_or_link_gets_no_second_press(role):
    d = Page(role, focused=True)
    res, host, trace = await run(d)
    assert d.sent() == ["click"]
    assert (res.state, res.reason) == (L.TO_GUIDE, errors.HANDED_TO_GUIDE)
    assert host.guides[0][1].startswith("I clicked") and "check the screen" in host.guides[0][1]


@pytest.mark.parametrize("role", ["button", "link"])
async def test_a_dead_button_or_link_without_focus_gets_no_enter(role):
    d = Page(role)
    res, host, trace = await run(d)
    assert d.sent() == ["click"] and (res.state, res.reason) == (L.TO_GUIDE, errors.HANDED_TO_GUIDE)


# d. the state changes: done
@pytest.mark.parametrize("role,before,after", TOGGLES)
async def test_a_toggle_that_changes_is_done(role, before, after):
    d = Page(role, before, after)
    res, host, trace = await run(d)
    assert res.state == L.DONE and d.sent() == ["click"] and not host.guides
