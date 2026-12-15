"""The Driver contract suite: every Driver (FakeDriver, the web lane, the desktop lane) passes it.

Not collected on its own (no test_ prefix). Use it by subclassing DriverContract in a test file and filling in
the three hooks; the subclass's name must start with Test:

    class TestWebDriverContract(DriverContract):
        async def make_driver(self): ...      # a driver showing the contract screen, below
        def simulate_stop(self, driver): ...  # what Esc / Stop / "stop" does in that lane
        def simulate_pause(self, driver): ... # the user moving the mouse or typing in the window

The contract screen (tests/ui_pages/contract.html for the web lane, docs/ui-executor-test-pages.md):

    textbox  "Name"
    textbox  "Password"   a password field: secure
    button   "Hidden"     not visible (display: none)
    button   "Next"       clicking it shows the after screen
    button   "Cancel"
  after Next:
    textbox  "Name"       still there
    button   "Cancel"     still there
    "Thanks"              text; "Next" is gone

Roles are the executor's own names (textbox, button); each lane maps its roles to them.
"""

from __future__ import annotations

from backend.companion.autopilot import errors
from backend.companion.autopilot.driver import Driver
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Lane, Observation


def named(obs: Observation, name: str):
    hits = [c for c in obs.controls if c.name == name]
    assert len(hits) <= 1, f"two controls named {name!r} on the contract screen"
    return hits[0] if hits else None


class DriverContract:
    async def make_driver(self) -> Driver:
        raise NotImplementedError

    def simulate_stop(self, driver) -> None:
        raise NotImplementedError

    def simulate_pause(self, driver) -> None:
        raise NotImplementedError

    async def _driver(self):
        d = await self.make_driver()
        assert isinstance(d, Driver), "the driver doesn't have every method of the Driver protocol"
        assert isinstance(d.lane, Lane)
        return d

    async def test_refs_unique_and_stable_within_a_screen(self):
        d = await self._driver()
        try:
            a, b = await d.observe(), await d.observe()
            refs = [c.ref for c in a.controls]
            assert refs and len(refs) == len(set(refs)), "refs repeat within one screen"
            assert all(isinstance(r, int) and r > 0 for r in refs)
            assert {c.name: c.ref for c in a.controls} == {c.name: c.ref for c in b.controls}, \
                "the same screen looked at twice numbered its controls differently"
            assert isinstance(a, Observation) and a.lane == d.lane
        finally:
            await d.close()

    async def test_every_reason_is_a_contract_code_and_never_decides(self):
        """A driver's ActResult.reason is "" or an errors code (errors.ALL), and never decide_failed: that is the
        loop's, when the model can't be reached (UIX-Z Z2)."""
        d = await self._driver()
        try:
            obs = await d.observe()
            name, missing = named(obs, "Name"), max(c.ref for c in obs.controls) + 1000
            for cmd in (Command(CommandKind.TYPE, ref=name.ref, text="Asha"), Command(CommandKind.CLICK, ref=missing),
                        Command(CommandKind.WAIT_FOR, text="Name"), Command(CommandKind.SCROLL, direction="down")):
                r = await d.act(cmd)
                assert isinstance(r, ActResult) and (r.reason == "" or r.reason in errors.ALL), (cmd, r)
                assert r.reason != errors.DECIDE_FAILED, (cmd, r)
        finally:
            await d.close()

    async def test_a_destination_is_a_url_or_unknown(self):
        """F241 (UIX-T): Control.destination is a link's http(s) URL or None (unknown). A lane that doesn't know
        leaves it None; nothing else is allowed in it."""
        d = await self._driver()
        try:
            for c in (await d.observe()).controls:
                assert c.destination is None or (isinstance(c.destination, str)
                                                 and c.destination.lower().startswith(("http://", "https://"))), c
        finally:
            await d.close()

    async def test_act_on_unknown_ref_is_refused(self):
        d = await self._driver()
        try:
            obs = await d.observe()
            missing = max(c.ref for c in obs.controls) + 1000
            for cmd in (Command(CommandKind.CLICK, ref=missing), Command(CommandKind.TYPE, ref=missing, text="x"),
                        Command(CommandKind.CLICK, ref=None)):
                r = await d.act(cmd)
                assert isinstance(r, ActResult)
                assert r.ok is False and r.reason == errors.NO_SUCH_CONTROL, (cmd, r)
        finally:
            await d.close()

    async def test_find_after_a_change(self):
        d = await self._driver()
        try:
            before = await d.observe()
            name, nxt = named(before, "Name"), named(before, "Next")
            assert name and nxt
            r = await d.act(Command(CommandKind.CLICK, ref=nxt.ref))
            assert r.ok, r
            after = await d.observe()
            found = await d.find(name.fingerprint)
            assert found is not None and found.name == "Name"
            assert found.ref == named(after, "Name").ref, "find() gave a ref that isn't the one on the screen now"
            assert named(after, "Next") is None
            assert await d.find(nxt.fingerprint) is None, "find() found a control that is gone"
        finally:
            await d.close()

    async def test_secure_fields_are_flagged_and_never_typed_into(self):
        d = await self._driver()
        try:
            obs = await d.observe()
            pw = named(obs, "Password")
            assert pw is not None and pw.secure is True
            assert pw.value is None, "a secure field's value was read"
            assert named(obs, "Name").secure is False
            r = await d.act(Command(CommandKind.TYPE, ref=pw.ref, text="hunter2"))
            assert r.ok is False and r.reason == errors.SECURE_FIELD
        finally:
            await d.close()

    async def test_hidden_controls_are_excluded(self):
        d = await self._driver()
        try:
            obs = await d.observe()
            assert named(obs, "Hidden") is None
            assert not any(c.hidden for c in obs.controls)
        finally:
            await d.close()

    async def test_pause_requested(self):
        d = await self._driver()
        try:
            assert d.pause_requested() is False
            self.simulate_pause(d)
            assert d.pause_requested() is True
        finally:
            await d.close()

    async def test_stop_requested(self):
        d = await self._driver()
        try:
            assert d.stop_requested() is False
            self.simulate_stop(d)
            assert d.stop_requested() is True
            obs = await d.observe()
            r = await d.act(Command(CommandKind.CLICK, ref=named(obs, "Cancel").ref))
            assert r.ok is False and r.reason == errors.STOPPED, "a driver acted after Stop"
        finally:
            await d.close()

    async def test_close_is_idempotent(self):
        d = await self._driver()
        obs = await d.observe()
        await d.close()
        await d.close()
        r = await d.act(Command(CommandKind.CLICK, ref=named(obs, "Cancel").ref))
        assert r.ok is False and r.reason == errors.DRIVER_CLOSED

    async def test_a_letter_key_never_lands_in_a_focused_text_field(self):
        """Fix 5 (Chetan, 15 Dec 2026): single letters, digits and Space are keys too (a site's own shortcuts), but one
        never types into the field that has focus: after typing "Asha" into Name, the key "a" is refused or goes
        elsewhere, and Name still reads "Asha". A driver that can't press it says so with a contract code."""
        d = await self._driver()
        try:
            obs = await d.observe()
            r = await d.act(Command(CommandKind.TYPE, ref=named(obs, "Name").ref, text="Asha"))
            if not r.ok:
                return  # a lane that can't type here (its own case says why); nothing to press a key into
            r = await d.act(Command(CommandKind.KEY, key="a"))
            assert r.reason in errors.ALL or r.ok, r.reason
            after = named(await d.observe(), "Name")
            assert after is not None and after.value in (None, "Asha"), "a letter key typed into the focused field"
        finally:
            await d.close()

    async def test_click_at_refuses_a_point_outside_the_window(self):
        """H0 (Chetan, 15 Dec 2026): click_at x,y only inside the app in front (this turn's screenshot). A point far
        outside it is refused with a contract code, never clicked; a lane with no click_at says not_supported."""
        d = await self._driver()
        try:
            await d.observe()
            r = await d.act(Command(CommandKind.CLICK_AT, x=-5000.0, y=-5000.0, text="Next"))
            assert r.ok is False and r.reason in (errors.OFF_WINDOW, errors.NOT_SUPPORTED), r
        finally:
            await d.close()

    async def test_click_at_never_lands_on_a_secure_field(self):
        """H0: a click_at on the Password field's own box is refused (secure_field), or the lane can't click_at."""
        d = await self._driver()
        try:
            obs = await d.observe()
            pw = named(obs, "Password")
            if pw is None or pw.box is None:
                return  # this lane lists no box: its own click_at tests cover it
            x, y = pw.box[0] + pw.box[2] / 2, pw.box[1] + pw.box[3] / 2
            r = await d.act(Command(CommandKind.CLICK_AT, x=x, y=y, text="Password"))
            assert r.ok is False and r.reason in (errors.SECURE_FIELD, errors.OFF_WINDOW, errors.NOT_SUPPORTED), r
        finally:
            await d.close()

    async def test_click_at_refuses_a_label_that_isnt_what_is_there(self):
        """H0 (driver review): the Driver checks the name of what is really at the point; a label that disagrees with
        it (neither contains the other, ignoring case) is refused, so a point can't pass for a different control."""
        d = await self._driver()
        try:
            obs = await d.observe()
            nxt = named(obs, "Next")
            if nxt is None or nxt.box is None:
                return
            x, y = nxt.box[0] + nxt.box[2] / 2, nxt.box[1] + nxt.box[3] / 2
            r = await d.act(Command(CommandKind.CLICK_AT, x=x, y=y, text="Cancel"))
            assert r.ok is False and r.reason in (errors.NO_SUCH_CONTROL, errors.OFF_WINDOW, errors.NOT_SUPPORTED), r
        finally:
            await d.close()
