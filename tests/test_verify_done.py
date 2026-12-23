"""Done means done (architecture item 2, 18 Dec): what Oculiz typed, chose or opened is read back from the real screen,
in code, and a done is refused while the screen shows otherwise."""

from __future__ import annotations

from types import SimpleNamespace as NS

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Command, CommandKind, Lane
from backend.companion.engine import modes, verify
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.modes import Mode
from tests.engine_fakes import DirectActor, RecHost
import pytest

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture
def drive():
    modes.set_consent(Mode.DRIVE, True)
    yield Mode.DRIVE
    modes.set_consent(Mode.DRIVE, False)


def _ctl(role, name, value=None, secure=False):
    return NS(role=role, name=name, value=value, secure=secure)


def test_a_typed_field_is_read_back_loosely_and_a_mismatch_is_evidence():
    led = verify.Ledger()
    led.note(Command(kind=CommandKind.TYPE, ref=1, text="+91 98765 43210"), _ctl("textbox", "Phone"))
    assert led.review(NS(controls=[_ctl("textbox", "Phone", "+91-9876543210")])) == []  # punctuation aside, it holds
    led.note(Command(kind=CommandKind.TYPE, ref=2, text="Shahbaz"), _ctl("textbox", "Name"))
    [line] = led.review(NS(controls=[_ctl("textbox", "Name", "Shahbad Ahmed")]))
    assert line.startswith('CHECK FAILED: you typed "Shahbaz" in "Name", but it shows "Shahbad Ahmed"')
    assert [e.name for e in led.failed()] == ["Name"]


def test_what_cant_be_read_is_unknown_never_a_failure():
    led = verify.Ledger()
    led.note(Command(kind=CommandKind.TYPE, ref=1, text="hello"), _ctl("textbox", "Message"))
    assert led.review(NS(controls=[])) == []                                   # the field is gone (sent, next page)
    led.note(Command(kind=CommandKind.TYPE, ref=1, text="hello"), _ctl("textbox", "Body"))
    assert led.review(NS(controls=[_ctl("textbox", "Body", None)])) == []      # a rich editor with no value
    led.note(Command(kind=CommandKind.TYPE, ref=1, text="pw"), _ctl("textbox", "Password", secure=True))
    assert not led.pending()                                                    # a secure field is never read back
    assert led.failed() == [] and led.counts()["unknown"] == 2


def test_a_later_action_on_the_same_field_replaces_the_failed_one():
    led = verify.Ledger()
    led.note(Command(kind=CommandKind.TYPE, ref=1, text="Pune"), _ctl("combobox", "City"))
    led.review(NS(controls=[_ctl("combobox", "City", "Puri")]))
    led.note(Command(kind=CommandKind.TYPE, ref=1, text="Pune"), _ctl("combobox", "City"))
    assert led.review(NS(controls=[_ctl("combobox", "City", "Pune")])) == [] and led.failed() == []


def test_an_opened_site_is_checked_by_its_name_through_redirects():
    led = verify.Ledger()
    led.note(Command(kind=CommandKind.OPEN_URL, url="https://www.google.com/search?q=x"), None)
    assert led.review(NS(controls=[], where="https://www.google.co.in/search?q=x")) == []
    led.note(Command(kind=CommandKind.OPEN_URL, url="irctc.co.in"), None)
    [line] = led.review(NS(controls=[], where="https://www.makemytrip.com/"))
    assert "the page is https://www.makemytrip.com/" in line
    led.note(Command(kind=CommandKind.OPEN_URL, url="https://example.com"), None)
    assert led.review(NS(controls=[], where="Microsoft Edge")) == []  # the desktop lane names the app: unknown


class Autocomplete(FakeDriver):
    """A field that changes what was typed the first time (a site's autocomplete), as live forms do."""

    def __init__(self, screens, **kw):
        super().__init__(screens, **kw)
        self.typed = 0

    async def act(self, command):
        res = await super().act(command)
        if command.kind == CommandKind.TYPE:
            self.typed += 1
            if self.typed == 1:
                for c, fc in self._visible():
                    if c.ref == command.ref:
                        fc.value = "Puri, Odisha"
        return res


def _form():
    s = Screen("form", [FakeControl("combobox", "From"), FakeControl("button", "Search")], data_text="Book a train",
               title="Book", where="https://www.irctc.co.in/")
    return Autocomplete([s], lane=Lane.WEB)


async def test_the_engine_refuses_done_until_the_field_really_holds_the_text(drive):
    d = _form()
    plan = ScriptedPlanner(['type @1 "Pune"\ndone "Filled in Pune."\n',
                            'type @1 "Pune"\ndone "Filled in Pune."\n'])
    res = await Engine(goal="put Pune in From", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), mode=drive).run()
    assert res.outcome == DONE and res.line == "Filled in Pune."
    assert len(plan.requests) == 2 and "CHECK FAILED" in plan.requests[1].history  # told, and it fixed it
    assert d.typed == 2


async def test_a_check_that_never_passes_ends_honestly_not_with_done(drive):
    class Stubborn(Autocomplete):
        async def act(self, command):
            self.typed = 0  # every attempt is changed
            return await super().act(command)

    s = Screen("form", [FakeControl("combobox", "From")], data_text="Book", title="Book", where="https://irctc.co.in/")
    d = Stubborn([s], lane=Lane.WEB)
    plan = ScriptedPlanner(['type @1 "Pune"\ndone "Filled in."\n'] * 30)
    res = await Engine(goal="put Pune in From", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), mode=drive).run()
    assert res.outcome != DONE
    assert res.outcome != FAILED or "couldn't get it right" in res.line


async def test_typing_then_enter_is_checked_before_enter_and_a_cleared_box_is_not_a_failure(drive):
    """Live risk: a chat box empties when Enter sends it. The typed text is read back before Enter runs, so the
    empty box afterwards is never taken as a failed type (which could make the planner send it twice)."""
    class Chat(FakeDriver):
        async def act(self, command):
            res = await super().act(command)
            if command.kind == CommandKind.KEY:
                for c, fc in self._visible():
                    if c.role == "textbox":
                        fc.value = ""  # sent: the box is empty again
            return res

    s = Screen("chat", [FakeControl("textbox", "Message")], data_text="Chat", title="Chat", where="WhatsApp")
    d = Chat([s], lane=Lane.DESKTOP)
    plan = ScriptedPlanner(['type @1 "on my way"\nkey "Enter"\ndone "Sent."\n'] * 3)
    res = await Engine(goal='send "on my way"', driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                       mode=drive).run()
    typed = [c for c in d.calls if c[0] == "act" and c[1].kind == CommandKind.TYPE]
    assert len(typed) == 1 and len(plan.requests) == 1  # typed once, sent once, no "CHECK FAILED" replan
    assert res.outcome in (DONE, "declined")


async def test_a_wrong_value_is_caught_before_send_is_clicked(drive):
    s = Screen("form", [FakeControl("combobox", "From"), FakeControl("button", "Search")], data_text="Book",
               title="Book", where="https://www.irctc.co.in/")
    d = Autocomplete([s], lane=Lane.WEB)
    plan = ScriptedPlanner(['type @1 "Pune"\nclick @2\n', 'type @1 "Pune"\nclick @2\ndone "Searched."\n'])
    await Engine(goal="trains from Pune", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                 mode=drive).run()
    clicks = [c for c in d.calls if c[0] == "act" and c[1].kind == CommandKind.CLICK]
    assert len(clicks) == 1  # the first Search never ran with "Puri, Odisha" in the box
