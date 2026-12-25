"""Bugs 11, 44 and 45: with a window in front, code opens nothing before the planner has looked at it. Live, 23 Dec:
"open the first one and send the link to <name> on whatsapp", a shop's results in the browser in front: code opened
WhatsApp before any look, and the planner had to find its way back for the link. A word rule then guessed which requests
take something from the screen, and guessed wrong both ways ("send it to ..." took nothing, 'send the message "hi" to
...' did). The planner decides; with no window in front the named app still opens first. Made-up names throughout."""

from __future__ import annotations

import pytest

from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Lane
from backend.companion.engine import loop, modes
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost


@pytest.fixture
def acting():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


class Opener:
    def __init__(self):
        self.did = []

    async def open_app(self, name, named=False):
        self.did.append(("app", name))
        return "ok"

    async def open_url(self, url, named=False):
        self.did.append(("url", url))
        return "ok"


def browser():
    return FakeDriver([Screen("results", [FakeControl("link", "Blue kettle 1.5 L"), FakeControl("link", "Steel kettle")],
                              where="Chrome", title="kettle - Shop results")], lane=Lane.DESKTOP)


async def run(words, driver, monkeypatch, replies=('done "ok"\n',)):
    monkeypatch.setattr(loop, "APP_HERE", lambda name: True)
    opener, plan = Opener(), ScriptedPlanner(list(replies))
    await Engine(goal=words, driver=driver, planner=plan, host=RecHost(), actor=DirectActor(driver),
                 mode=Mode.DRIVE, opener=opener).run()
    return opener.did, plan


TAKES = ["open the first one and send the link to tarun on whatsapp",
         "open the first one and send the link fot tarun on whatsapp",  # the live words, typo and all
         "send this page to tarun on whatsapp", "send the link to tarun on whatsapp",
         "share the second one with neha on telegram",
         # bug 44: "it" in the middle of the words is still the thing on the screen
         "send it to tarun on whatsapp", "share that with neha on telegram", "send them to tarun on whatsapp"]
CARRIES = ["send hi to tarun on whatsapp", "message neha on slack saying hello",
           # bug 45: words that carry their own message, though they say "the message" or "the name"
           'send the message "hi" to tarun on whatsapp', "send the name of the hotel, Seaview, to tarun on whatsapp"]


@pytest.mark.parametrize("words", TAKES + CARRIES)
async def test_with_a_window_in_front_the_planner_sees_it_before_anything_opens(acting, monkeypatch, words):
    did, plan = await run(words, browser(), monkeypatch)
    assert did == []  # nothing opened before the planner's first look
    assert plan.requests and plan.requests[0].observation.where == "Chrome"


@pytest.mark.parametrize("words", TAKES + CARRIES)
async def test_the_app_the_planner_opens_opens_once(acting, monkeypatch, words):
    did, _ = await run(words, browser(), monkeypatch, replies=['open app "WhatsApp"\n', 'done "ok"\n'])
    assert did == [("app", "WhatsApp")]


@pytest.mark.parametrize("words", ["send hi to tarun on whatsapp", "send this page to tarun on whatsapp"])
async def test_with_no_window_the_app_opens_first_as_before(acting, monkeypatch, words):
    did, _ = await run(words, NoWindow(), monkeypatch)
    assert did == [("app", "WhatsApp")]


async def test_a_plain_message_reaches_the_app_by_the_planners_own_line_and_asks_only_at_send(acting, monkeypatch):
    monkeypatch.setattr(loop, "APP_HERE", lambda name: True)
    chat = [FakeControl("textbox", "Type to Tarun Mehra"), FakeControl("button", "Send")]
    d = FakeDriver([
        browser().screens["results"],
        Screen("chats", [FakeControl("listitem", "Tarun Mehra")], where="WhatsApp", title="WhatsApp",
               on={"Tarun Mehra": "chat"}),
        Screen("chat", chat, where="WhatsApp", title="WhatsApp", on={"Send": "sent"}),
        Screen("sent", [FakeControl("textbox", "Type to Tarun Mehra")], data_text="hi", where="WhatsApp",
               title="WhatsApp")], lane=Lane.DESKTOP)
    seen = []  # (what happened, how many cards were shown by then)
    host = RecHost()

    class Chats(Opener):
        async def open_app(self, name, named=False):
            seen.append((f"open {name}", len(host.cards)))
            d.current = "chats"
            return "ok"

    class Actor(DirectActor):
        async def __call__(self, cmd, ctl, obs, confirmed):
            seen.append((f"{cmd.kind.value} {ctl.name if ctl else ''}".strip(), len(host.cards)))
            return await super().__call__(cmd, ctl, obs, confirmed)

    # the refs of each look, read off the driver as the planner would off its list
    def ref(screen, name):
        d.current, was = screen, d.current
        got = next(c.ref for c, _ in d._visible() if c.name == name)
        d.current = was
        return got

    row, box, send = ref("chats", "Tarun Mehra"), ref("chat", "Type to Tarun Mehra"), ref("chat", "Send")
    plan = ScriptedPlanner(['open app "WhatsApp"\n', f"click @{row}\n", f'type @{box} "hi"\n', f"click @{send}\n",
                            'done "Sent."\n'])
    res = await Engine(goal="send hi to tarun on whatsapp", driver=d, planner=plan, host=host, actor=Actor(d),
                       mode=Mode.DRIVE, opener=Chats()).run()
    assert plan.requests[0].observation.where == "Chrome"
    assert [w for w, _ in seen] == ["open WhatsApp", "click Tarun Mehra", "type Type to Tarun Mehra", "click Send"], \
        (seen, res)
    assert [n for _, n in seen] == [0, 0, 0, 1] and len(host.cards) == 1, (seen, host.cards)
    assert d.current == "sent"
