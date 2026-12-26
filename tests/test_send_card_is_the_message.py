"""Bug 180 (live, 27 Dec): the send card read 'Send "<what was searched> hi"' and named nobody. It shows what stands in
the message box and who gets it; what can't be read, it says. Made-up names, fakes only."""
import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, CommandKind, Lane
from backend.companion.engine import asked_send, clip, modes
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost

F = frozenset({"focused"})


@pytest.fixture(autouse=True)
def drive(monkeypatch):
    async def box():
        return "ready"
    monkeypatch.setattr(clip, "wait_for_box", box)
    modes.set_consent(Mode.DRIVE, True)
    yield
    modes.set_consent(Mode.DRIVE, False)


class Typing(FakeDriver):
    """Words typed at the cursor go in, and the app doesn't let them be read back."""

    async def act(self, command):
        if command.kind == CommandKind.TYPE and command.ref is None:
            self.calls.append(("act", command))
            return ActResult(True, changed=True)
        return await super().act(command)


async def cards(*script, box="", value=None, header=(), goal="send hi to 5550100"):
    """A chat app whose search is a label, not a box (as live), and whose message box is `box` holding `value`."""
    page = Screen("a", [FakeControl("statictext", "Search or start a new chat", box=(20, 20, 200, 20)),
                        FakeControl("listitem", "Marisa Kohn 10:02 ok", box=(20, 80, 200, 40)),
                        FakeControl("textbox", box, state=F, value=value, box=(300, 700, 400, 30)), *header],
                  where="WhatsApp", title="WhatsApp")
    d, host = Typing([page], lane=Lane.DESKTOP), RecHost(confirm=False)
    await Engine(goal=goal, driver=d, planner=ScriptedPlanner([*script, 'done "x"\n']), host=host, actor=DirectActor(d),
                 mode=Mode.DRIVE).run()
    return host.cards


SEARCH = 'click @1\ntype "5550100"\n'


async def test_what_was_searched_is_not_in_the_message():
    got = await cards(SEARCH, 'click @2\n', 'click @3\ntype "hi"\nkey "Enter"\n')
    assert len(got) == 1 and '"hi"' in got[0] and "5550100" not in got[0]


async def test_a_box_and_a_person_that_cant_be_read_are_said():
    got = await cards(SEARCH, 'click @2\n', 'click @3\ntype "hi"\nkey "Enter"\n')
    assert "can't read the message box" in got[0] and "can't see who it goes to" in got[0]


async def test_what_stands_in_the_box_is_what_the_card_shows():
    """Words were there before: they go too."""
    got = await cards('click @2\n', 'click @3\ntype "hi"\nkey "Enter"\n', value="old words hi",
                      box="Type a message to Marisa Kohn")
    assert got == ['Send "old words hi" to Marisa Kohn?']


async def test_a_message_typed_in_parts_is_whole():
    got = await cards('type "hi"\ntype " there"\nkey "Enter"\n')
    assert "there" in got[0] and "hi" in got[0]


async def test_the_card_shows_the_box_as_it_is_now():
    """The last words went in after the look the reply was planned on."""
    got = await cards('click @3\ntype @3 "hi"\nkey "Enter"\n', value="an old draft")
    assert '"hi"' in got[0] and "an old draft" not in got[0]


async def test_the_same_box_clicked_again_keeps_its_words():
    got = await cards('type "hi"\nclick @3\ntype "there"\nkey "Enter"\n')
    assert "there" in got[0]  # which box "hi" went into isn't known: left out rather than guessed


@pytest.mark.parametrize("msg, says", [
    (asked_send.Message("hi", "Marisa"), 'Send "hi" to Marisa?'),
    (asked_send.Message("hi", ""), 'Send "hi"? I can\'t see who it goes to.'),
    (asked_send.Message("hi", "Marisa", read=False), 'Send "hi" to Marisa? I can\'t read the message box: this is what I typed.'),
    (asked_send.Message("", "Marisa", read=False), "Send what's in the message box to Marisa? I can't read the message box.")])
def test_the_cards_words(msg, says):
    assert asked_send.card(msg) == says
