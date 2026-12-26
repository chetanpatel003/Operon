"""Bug 123: whether a task sends, submits, orders or pays was read from English words and "bhej…" only. "envoie salut à
Tarun" and "let Tarun know I'm late" weren't seen, so a wordless Send button, Enter in an unnamed box or a button in a
language we don't know (bug 122) went out with no card. The engine asks its quick check which kind the request is, once,
beside the first planner call; a press waits for it only where the answer matters. Scripted planner and fakes."""

from __future__ import annotations

import asyncio

import pytest

from backend.companion import commits
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Lane
from backend.companion.engine import quick
from backend.companion.engine.loop import Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost
from tests.test_engine_t1 import allow

B = FakeControl
END = 'done "ok"\n'
SENDS = ["तरुण को हाय भेजो", "envoie salut à Tarun", "schick Tarun hallo", "enviar hola a Tarun",
         "let Tarun know I'm late", "drop Tarun a line", "Tarun ko bol do main late hu"]
ORDERS = ["get me a cab", "pizza mangwa do", "pizza bestellen"]
PAYS = ["bijli ka bill bhar do"]
ORDINARY = ["search for running shoes", "turn on dark mode", "summarise this page", "rename this file",
            "what is the capital of France?"]
FOCUSED = frozenset({"focused"})


def chat():
    return Screen("chat", [B("button", ""), B("textbox", "", state=FOCUSED), B("button", "Küldés"), B("button", "OK"),
                           B("button", "Search"), B("textbox", "Search")], title="Orbix", where="Orbix")


class Quick:
    """Answers the kind question from `kinds` in turn (the last one again and again); every other question is a no."""
    name = "fake"

    def __init__(self, *kinds, delay=0.0, press=True):
        self.kinds, self.delay, self.press, self.asked, self.press_asked = list(kinds), delay, press, [], 0

    async def ask(self, question, text, image_b64=None):
        if question == quick.PRESS:
            self.press_asked += 1
            return self.press
        if question != quick.KIND:
            return {quick.STEP_DONE: True, quick.RISK: 0.0}.get(question, False)
        self.asked.append(text)
        got = self.kinds.pop(0) if len(self.kinds) > 1 else self.kinds[0]
        if self.delay:
            await asyncio.sleep(self.delay)
        if isinstance(got, Exception):
            raise got
        return got


async def run(goal, replies, q, screens=None, confirm=True, mode=Mode.DRIVE, **kw):
    allow(mode)
    d, host = FakeDriver(screens or [chat()], lane=Lane.DESKTOP), RecHost(confirm=confirm)
    e = Engine(goal=goal, driver=d, planner=ScriptedPlanner(list(replies)), host=host, actor=DirectActor(d), mode=mode,
               quick=q, **kw)
    res = await asyncio.wait_for(e.run(), 20)
    return host.cards, e.actor.calls if hasattr(e.actor, "calls") else [], res


@pytest.mark.parametrize("goal", SENDS + ORDERS + PAYS)
def test_none_of_these_is_seen_by_the_words(goal):
    assert commits.words_kinds(goal) == set()


# -- a request that sends, in any words ------------------------------------------------------------------------------
@pytest.mark.parametrize("goal", SENDS)
@pytest.mark.parametrize("line", ["click @1\n", 'key "Enter"\n', "click @3\n"])
async def test_it_asks_before_the_send(goal, line):
    q = Quick("send")
    cards, calls, _r = await run(goal, [line, END], q, confirm=False)
    assert len(cards) == 1 and calls == [] and len(q.asked) == 1 and goal in q.asked[0]


# Exactly as a task whose words we know: the same steps, the same cards
STEPS = ["click @1\n", 'key "Enter"\n', "click @3\n", "click @4\n", "click @5\n", 'type @2 "hi"\n']


@pytest.mark.parametrize("line", STEPS)
@pytest.mark.parametrize("kind, goal, known", [
    ("send", "let Tarun know I'm late", "send hi to Tarun"), ("order", "get me a cab", "order a cab"),
    ("submit", "hand in the form", "submit the form"), ("pay", "bijli ka bill bhar do", "pay the bill")])
async def test_a_kind_behaves_as_the_words_for_it_do(kind, goal, known, line):
    q, k = Quick(kind), Quick("none")
    got, calls, _r = await run(goal, [line, END], q)
    want, calls_known, _r = await run(known, [line, END], k)
    assert got == want and [c[0].kind for c in calls] == [c[0].kind for c in calls_known]
    assert k.asked == []  # the words already say it: nothing changes and nothing is asked


async def test_an_order_gets_no_sends_enter_card():
    cards, calls, _r = await run("get me a cab", ['key "Enter"\n', END], Quick("order"))
    assert cards == [] and len(calls) == 1


# -- ordinary tasks --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("goal", ORDINARY)
async def test_an_ordinary_task_gets_no_card_and_one_call(goal):
    q = Quick("none")
    cards, calls, _r = await run(goal, ["click @1\nclick @3\n", 'key "Enter"\n', END], q)
    assert cards == [] and len(calls) == 3 and len(q.asked) == 1 and q.press_asked == 0


async def test_a_press_that_cant_be_a_send_never_waits_for_the_answer():
    q = Quick("none", delay=2.0)
    t0 = asyncio.get_event_loop().time()
    cards, calls, _r = await run("search for running shoes", ["click @5\n", 'type @6 "shoes"\nkey "Enter"\n', END], q)
    assert len(calls) == 3 and cards == [] and asyncio.get_event_loop().time() - t0 < 1.9


async def test_it_is_asked_beside_the_planner_not_after_it():
    q, seen = Quick("none"), []

    class P(ScriptedPlanner):
        async def stream(self, req):
            await asyncio.sleep(0)
            seen.append(len(q.asked))
            async for x in super().stream(req):
                yield x
    allow(Mode.DRIVE)
    d = FakeDriver([chat()], lane=Lane.DESKTOP)
    await Engine(goal="turn on dark mode", driver=d, planner=P(["click @5\n", END]), host=RecHost(),
                 actor=DirectActor(d), mode=Mode.DRIVE, quick=q).run()
    assert seen[0] == 1 and len(q.asked) == 1


# -- no answer -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [None, True, "maybe", RuntimeError("busy")])
async def test_no_answer_twice_asks_the_user_for_that_press_only(bad):
    q = Quick(bad, bad, "none")
    cards, calls, _r = await run("turn on dark mode", ["click @1\n", "click @1\n", "click @3\n", END], q)
    assert len(cards) == 1 and len(calls) == 3  # the second press asked again and heard "none"
    assert len(q.asked) == 3


async def test_a_first_miss_is_asked_again_and_the_answer_holds():
    q = Quick(RuntimeError("busy"), "none")
    cards, calls, _r = await run("turn on dark mode", ["click @1\n", "click @3\n", END], q)
    assert cards == [] and len(calls) == 2 and len(q.asked) == 2


async def test_with_no_answer_a_no_on_the_card_presses_nothing():
    cards, calls, _r = await run("turn on dark mode", ["click @1\n", END], Quick(None), confirm=False)
    assert len(cards) == 1 and calls == []


async def test_with_no_answer_enter_in_a_box_we_typed_in_is_judged_by_the_box():
    """Bug 86's check: a search never asks, a chat's box shows what goes, whatever the kind's check says. A message's
    card says when it can't see who gets it (bug 180)."""
    for box, card in (("Search the shop", []), ("Type a message", ['Send "blue mug"? I can\'t see who it goes to.'])):
        s = Screen("s", [B("textbox", box, state=FOCUSED)], title="Orbix", where="Orbix")
        cards, _c, _r = await run("look into the lamp", ['type @1 "blue mug"\nkey "Enter"\n', END], Quick(None), [s])
        assert cards == card


async def test_a_box_not_known_to_be_a_messages_gets_a_card_that_speaks_of_nobody():
    class NoAnswer(Quick):
        async def ask(self, question, text, image_b64=None):
            return None if question == quick.COMMITS else await super().ask(question, text, image_b64)

    s = Screen("s", [B("textbox", "Your words", state=FOCUSED)], title="Orbix", where="Orbix")
    cards, _c, _r = await run("look into the lamp", ['type @1 "blue mug"\nkey "Enter"\n', END], NoAnswer(None), [s])
    assert cards == ['Send "blue mug"?']


# -- who is asked, and when it isn't ---------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", [Mode.DRY_RUN, Mode.GUIDE])
async def test_a_mode_that_presses_nothing_asks_nothing(mode):
    q = Quick("send")
    try:
        await asyncio.wait_for(run(SENDS[1], ["click @1\n", END], q, mode=mode), 1.0)
    except asyncio.TimeoutError:
        assert mode == Mode.GUIDE  # it waits for the user
    assert q.asked == []


async def test_an_instant_command_asks_nothing():
    from backend.companion.engine import instant

    inst = instant.match("scroll down")
    assert inst is not None
    q = Quick("send")
    await run("scroll down", [END], q, instant=inst)
    assert q.asked == []


async def test_the_earlier_words_of_the_task_count():
    q = Quick("send")
    cards, _c, _r = await run("do it", ["click @1\n", END], q, earlier="let Tarun know I'm late")
    assert len(cards) == 1 and "do it" in q.asked[0] and "let Tarun know I'm late" in q.asked[0]


async def test_a_later_turn_is_asked_about_on_its_own():
    first, second = Quick("none"), Quick("send")
    await run("open the notes", ["click @5\n", END], first)
    cards, _c, _r = await run("now let Tarun know", ["click @1\n", END], second, earlier="open the notes")
    assert len(first.asked) == len(second.asked) == 1 and len(cards) == 1


async def test_a_known_commit_still_asks_whatever_the_check_says():
    s = Screen("s", [B("button", "Send"), B("button", "Pay now")], title="Orbix", where="Orbix")
    for line in ("click @1\n", "click @2\n"):
        cards, _c, _r = await run("turn on dark mode", [line, END], Quick("none"), [s], confirm=False)
        assert len(cards) == 1


async def test_a_task_that_sends_isnt_finished_by_opening_the_chat():
    """Bug 80's check (is anything left to do?) never ends a task that sends, whichever words say so."""
    allow(Mode.DRIVE)
    d = FakeDriver([chat()], lane=Lane.DESKTOP)
    e = Engine(goal="let Tarun know I'm late", driver=d, planner=ScriptedPlanner([END]), host=RecHost(),
               actor=DirectActor(d), mode=Mode.DRIVE, quick=Quick("send"))
    assert await e._nothing_left() is False and len(e.quick.asked) == 1


def test_the_answer_must_be_one_of_the_kinds():
    assert quick.valid(quick.KIND, "send") == "send"
    for bad in (True, "sent", 1, None):
        with pytest.raises(quick.Malformed):
            quick.valid(quick.KIND, bad)
