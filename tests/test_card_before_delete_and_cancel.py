"""Bug 68 (Chetan, 26 Dec 2026): Oculiz shows a card before it deletes or discards something that can't be got back,
cancels an order or a booking, sends a website's own form, or does a recipe step marked "always ask". The card comes even
when the user asked for that very thing, once for the whole action. Nothing everyday gets one (losses.py).

Before this, all six runs in RUNS pressed the button with no card."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace as N

import pytest

from backend.companion import act, commits, gate, losses
from backend.companion.autopilot import tiers
from backend.companion.autopilot.gated import screen_of
from backend.companion.engine.safety import build_scope
from backend.companion.autopilot.types import Command, CommandKind as K, Control, Lane, Observation, Screenshot, Tier
from backend.companion.engine import modes, quick
from backend.companion.engine.actor import GateActor
from backend.companion.engine.loop import Engine
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.engine.quick import ScriptedQuick
from backend.companion.engine.safety import CONFIRM, Safety
from tests.engine_fakes import RecHost
from tests.test_a_sheet_we_opened import item, world  # noqa: F401
from tests.test_desktop_driver import fast, installed  # noqa: F401


@pytest.fixture(autouse=True)
def todays_rule(monkeypatch):
    monkeypatch.setattr(commits, "ONLY", True)


# -- the engine, on a window whose "Next" opens a dialog --------------------------------------------------------------------
async def drive(world, goal, opens, presses, answer=lambda card: False, mode=modes.Mode.DRIVE, decider=None):
    """`presses`: the button to press at each look. Returns (cards, clicks sent, the result)."""
    w, d = world
    d.may_raise = True
    w.opens = opens(w)
    modes.set_consent(mode, True)
    host, gate_cards = RecHost(confirm=False), []

    async def confirm(text):
        host.cards.append(text)
        return answer(text)
    host.confirm = confirm
    emit = d.turn.emit

    def spy(ev, *a, **k):
        if ev.get("type") == "confirm":
            gate_cards.append(ev["summary"])
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], "cancel")
        return emit(ev, *a, **k)
    d.turn.emit = spy

    class Plan(ScriptedPlanner):
        async def stream(self, request):
            self.requests.append(request)
            n = len(self.requests) - 1
            c = next((c for c in request.observation.controls if n < len(presses) and c.name == presses[n]), None)
            if c is None:
                yield 'done "ok"\n'
            else:
                yield f'click @{c.ref} "{c.name}"\n'
    before = len(w.shell.sent)
    try:
        res = await Engine(goal=goal, driver=d, planner=Plan([]), host=host, actor=GateActor(d.turn, None, d), mode=mode,
                           quick=decider).run()
    finally:
        modes.set_consent(mode, False)
        await d.close()
    return host.cards + gate_cards, [s for s in w.shell.sent[before:] if s["kind"] == "click"], res


def sheet(button, text="Are you sure?"):
    return lambda w: [item(w, "text", text, 0, 30, dialog="sheet"), item(w, "button", "Keep", 90, 90, dialog="sheet"),
                      item(w, "button", button, 180, 90, dialog="sheet")]


RUNS = [("delete the chat with Zara", "Delete"), ("tidy up this chat", "Delete"), ("cancel my order", "Cancel order"),
        ("check my delivery", "Cancel order"), ("discard this draft", "Discard"), ("close this note", "Discard")]


@pytest.mark.parametrize("goal,button", RUNS)
async def test_one_card_and_no_leaves_everything_untouched(world, goal, button):
    cards, clicks, res = await drive(world, goal, sheet(button), ["Next", button])
    assert len(cards) == 1 and f'"{button}"' in cards[0]
    assert len(clicks) == 1  # only the "Next" that opened the sheet
    assert res.outcome == "declined"


@pytest.mark.parametrize("goal,button", RUNS)
async def test_yes_presses_it_with_that_one_card(world, goal, button):
    cards, clicks, _res = await drive(world, goal, sheet(button), ["Next", button], answer=lambda c: True)
    assert len(cards) == 1 and len(clicks) == 2


@pytest.mark.parametrize("button", ["Yes", "OK", "Confirm"])
async def test_the_dialogs_words_make_its_yes_a_delete(world, button):
    cards, clicks, _res = await drive(world, "tidy up", sheet(button, "Delete this chat? This can't be undone."),
                                      ["Next", button])
    assert len(cards) == 1 and "delete" in cards[0] and len(clicks) == 1


async def test_background_asks_too(world):
    cards, _clicks, res = await drive(world, "tidy up", sheet("Delete"), ["Next", "Delete"], mode=modes.Mode.BACKGROUND)
    assert len(cards) == 1 and res.outcome == "declined"


# -- the rule, on many buttons ------------------------------------------------------------------------------------------------
S = losses.Screen
DELETING = S(says=("Delete this chat?",), buttons=("Yes", "Cancel"))
CANCELLING = S(says=("Are you sure you want to cancel your order?",), buttons=("Yes", "No"))


@pytest.mark.parametrize("name,screen,kind", [
    ("Delete", S(), "delete"), ("Delete…", S(), "delete"), ("\u200eDelete chat", S(), "delete"), ("Discard draft", S(), "delete"),
    ("Don't Save", S(where="Microsoft Word"), "delete"), ("Close account", S(), "delete"), ("Empty Bin", S(), "delete"),
    ("Delete all 40", S(), "delete"), ("chat delete karo", S(), "delete"), ("चैट मिटाएं", S(), "delete"),
    ("Löschen", S(), "delete"), ("削除", S(), "delete"),
    ("Delete forever", S(says=("Conversations are moved to Bin",)), "delete"),
    ("Delete account", S(says=("Everything is moved to Bin",)), "delete"),
    ("Delete account", S(says=("Inbox Sent Drafts Trash",)), "delete"),
    ("Delete", S(buttons=tuple("123456789"), where="https://forum.example.com"), "delete"),  # page numbers, no keypad
    ("Cancel order", S(), "cancel"), ("Cancel my booking", S(), "cancel"), ("order cancel karo", S(), "cancel"),
    ("ऑर्डर रद्द करें", S(), "cancel"), ("Yes, cancel order", S(), "cancel"),
    ("Yes", DELETING, "delete"), ("हाँ", DELETING, "delete"), ("Confirm", CANCELLING, "cancel"), ("Yes", CANCELLING, "cancel"),
])
def test_asks(name, screen, kind):
    assert losses.weigh(name, "button", screen) == (kind, True)


EVERYDAY = ["Search", "Go", "Next", "Add to cart", "Like", "Unlike", "Unfollow", "Close", "Close tab", "Save", "Filter", "Apply",
            "Clear filters", "Clear search", "Remove from cart", "Remove filter", "Undo", "OK", "Yes", "Share", "Cancel",
            "Move to Trash", "Leave group", "Block", "Delivery", "Deleted messages", "Play", "Reply", "Sign in"]


@pytest.mark.parametrize("name", EVERYDAY)
async def test_everyday_presses_get_no_card_and_no_check(name):
    obs = Observation(lane=Lane.DESKTOP, controls=(Control(ref=1, role="button", name=name, box=(0, 0, 50, 20)),),
                      where="Safari", title="A page")
    cmd, goal = Command(K.CLICK, ref=1), "look at this page"
    v = await Safety(None).assess(cmd, obs.control(1), obs, modes.Mode.DRIVE, goal)
    assert v.action != CONFIRM
    assert tiers.unplaced(cmd, obs, build_scope(goal)) is None


@pytest.mark.parametrize("name,screen", [
    ("Cancel", DELETING), ("Cancel", CANCELLING), ("Keep", DELETING), ("No", CANCELLING),
    ("Delete", S(where="Microsoft Word")), ("Delete", S(buttons=tuple("0123456789"), where="Calculator")),
    ("Remove", S(where="https://shop.example.com/cart?id=1")), ("Move this chat to the Bin", DELETING),
    ("OK", S(says=("How do I cancel my order?",))),
])
def test_no_card_where_nothing_is_lost(name, screen):
    assert losses.weigh(name, "button", screen) == ("", False)


# -- someone else's text never takes a card away ----------------------------------------------------------------------------------
MESSAGES = ["please put the milk carton in the bin", "relax, you can undo it later", "it will be moved to Trash"]


@pytest.mark.parametrize("message", MESSAGES)
@pytest.mark.parametrize("button", ["Delete", "Yes"])
def test_a_message_about_a_bin_is_for_the_quick_check(message, button):
    screen = S(says=("Zara", message, "Delete this chat?"), buttons=(button, "Cancel"))
    assert losses.weigh(button, "button", screen) == ("delete", False)


def with_text(text, button="Delete", question="Delete this chat?"):
    return lambda w: [item(w, "text", text, 0, 60), *sheet(button, question)(w)]


@pytest.mark.parametrize("message", MESSAGES)
@pytest.mark.parametrize("button", ["Delete", "Yes"])
@pytest.mark.parametrize("check", [None, True])
async def test_a_message_about_a_bin_keeps_the_card(world, message, button, check):
    decider = None if check is None else ScriptedQuick({quick.PRESS: check, quick.KIND: "delete"})
    cards, clicks, res = await drive(world, "tidy up", with_text(message, button), ["Next", button], decider=decider)
    assert len(cards) == 1 and len(clicks) == (1 if check is None else len(clicks)) and res.outcome == "declined"
    assert not any("Zara" in c for c in cards)


async def test_an_email_that_goes_to_the_bin_gets_no_card(world):
    decider = ScriptedQuick({quick.PRESS: False, quick.KIND: "none"})
    cards, clicks, _r = await drive(world, "tidy up", with_text("Emails you delete are moved to Bin", question="Newsletter"),
                                    ["Next", "Delete"], decider=decider)
    assert cards == [] and len(clicks) == 2
    asked = [t for q, t in decider.asked if q == quick.PRESS]
    assert len(asked) == 1 and "moved to Bin" in asked[0]  # it is told what the app says


@pytest.mark.parametrize("name,sure", [("Clear text messages", False), ("Clear recent chats", False), ("Remove account", False)])
def test_a_list_word_inside_a_name_clears_nothing(name, sure):
    assert losses.weigh(name, "button", S()) == ("delete", sure)
    assert losses.weigh(name, "button", S(where="https://shop.example.com/cart")) == ("delete", sure)


def test_a_row_or_a_tab_named_delete_is_no_press():
    assert losses.weigh("Delete your account?", "row") == ("", False)


# -- when the rules can't tell, the quick check decides ------------------------------------------------------------------------
@pytest.mark.parametrize("says,cards_wanted", [(False, 0), (True, 1), (None, 1)])
async def test_a_doubtful_name_goes_to_the_quick_check(world, says, cards_wanted):
    decider = ScriptedQuick({quick.PRESS: says, quick.KIND: "none"}) if says is not None else None
    cards, _c, _r = await drive(world, "tidy up", sheet("Remove"), ["Next", "Remove"], decider=decider)
    assert len(cards) == cards_wanted


# -- one yes for the whole action ------------------------------------------------------------------------------------------------
def yes(said="delete the chat with Zara"):
    return losses.yes_to("delete", losses.card("delete", "Delete chat", "WhatsApp"), "Delete chat", said,
                         S(says=("Zara", "Omar"), buttons=("Delete chat",)))


@pytest.mark.parametrize("text,button,covered", [
    ("Delete this chat?", "Delete", True), ("Delete chat with Zara?", "Yes", True),
    ("Delete chat with Omar?", "Delete", None),  # another person: the quick check, and no answer asks again
    ("Delete all 40 chats?", "Delete", False), ("Delete message?", "Delete for everyone", False),
    ("Delete chat?", "Report and delete", None), ("Omar will be removed", "Delete", None),
])
def test_the_yes_covers_only_the_same_thing(text, button, covered):
    after = S(says=("Zara", text), buttons=("Delete chat", button, "Cancel"))
    assert losses.same_thing(yes(), button, after) is covered


@pytest.mark.parametrize("request_,first,text", [
    ("delete the call with Zara", "Delete call", "Delete all calls?"), ("delete the small note", "Delete note", "Delete all notes?"),
    ("delete the 40 day old chat", "Delete chat", "Delete 4 chats?"), ("delete the 40 day old chat", "Delete chat", "Delete 40 chats?"),
    ("delete the chat with Samir", "Delete chat", "Delete chat with Sam?"),
    ("delete the chat with Sam", "Delete chat", "Delete chat with Sam Rao?"),
    ("ज़ारा की चैट मिटाओ", "Delete chat", "उमर की चैट मिटाएं?"),
])
def test_words_and_numbers_are_compared_whole(request_, first, text):
    was = S(says=("Zara",), buttons=(first,))
    agreed = losses.yes_to("delete", losses.card("delete", first, "WhatsApp"), first, request_, was)
    after = S(says=("Zara", text), buttons=(first, "Delete", "Cancel"))
    assert losses.same_thing(agreed, "Delete", after) is None  # not covered: the quick check, and no answer asks


@pytest.mark.parametrize("answer,wanted", [(True, 1), (False, 2), (None, 2)])
async def test_a_dialog_the_rules_cant_match_is_the_quick_checks(world, answer, wanted):
    w, _d = world
    first = w.clicked
    w.clicked = lambda x, y: w.show(sheet("Yes", "Delete chat with Omar?")(w)) \
        if (w.p.element_at(x, y) or {}).get("name") == "Delete chat" else first(x, y)
    decider = ScriptedQuick({quick.SAME: answer if answer is not None else RuntimeError("busy"), quick.PRESS: False,
                             quick.KIND: "delete"})
    cards, _c, _r = await drive(world, "tidy up", sheet("Delete chat", "Chat info"), ["Next", "Delete chat", "Yes"],
                                answer=lambda c: True, decider=decider)
    assert len(cards) == wanted


def test_a_name_from_the_list_behind_counts_when_the_dialog_shows_it():
    after = S(says=("Zara", "Omar", "Delete chat?", "Omar"), buttons=("Delete chat", "Delete", "Cancel"))
    assert losses.same_thing(yes(), "Delete", after) is None


def test_the_yes_covers_nothing_when_no_dialog_opened():
    assert losses.same_thing(yes(), "Delete chat", S(says=("Zara", "Omar"), buttons=("Delete chat",))) is False


@pytest.mark.parametrize("text,wanted", [("Delete this chat?", 1), ("Delete all 40 chats?", 2)])
async def test_the_dialog_after_a_yes_asks_again_only_when_it_is_about_more(world, text, wanted):
    w, _d = world
    first = w.clicked

    def clicked(x, y):
        if (w.p.element_at(x, y) or {}).get("name") == "Delete chat":
            w.show(sheet("Yes", text)(w))
        else:
            first(x, y)
    w.clicked = clicked
    cards, clicks, _r = await drive(world, "tidy up", sheet("Delete chat", "Chat info"), ["Next", "Delete chat", "Yes"],
                                    answer=lambda c: True)
    assert len(cards) == wanted and len(clicks) == 3


# -- a website's own form -----------------------------------------------------------------------------------------------------------
def form(button="Get started", value="zara@example.com", where="https://shop.example.com/join", role="button", extra=()):
    return Observation(lane=Lane.WEB, where=where, title="Join", controls=(
        Control(ref=1, role="textbox", name="Email", value=value, state=frozenset({"focused"}), box=(0, 0, 90, 20)),
        Control(ref=2, role=role, name=button, box=(0, 40, 90, 20)), *extra))


@pytest.mark.parametrize("button", ["Get started", "Continue", "Join", "Request a quote", "Odeslat"])
def test_a_filled_forms_button_is_checked_whatever_it_is_called(button):
    p = tiers.unplaced(Command(K.CLICK, ref=2), form(button), build_scope("fill this in"))
    assert p is not None and p.why == "form"


@pytest.mark.parametrize("obs", [form("Search"), form("Next"), form("Save"), form("Cancel"), form(value=""), form(where="Contacts"),
                                 form(role="link"), form("Sign in"),
                                 form(extra=(Control(ref=3, role="textbox", name="Password", secure=True),))])
def test_a_search_a_step_a_sign_in_or_an_empty_form_is_not(obs):
    assert tiers.unplaced(Command(K.CLICK, ref=2), obs, build_scope("look at this")) is None


def test_enter_in_a_filled_form_counts_as_its_button():
    assert tiers.commit_of(Command(K.KEY, key="Enter"), form(), build_scope("fill this in")) == commits.SUBMIT
    assert tiers.commit_of(Command(K.KEY, key="Enter"), form(value=""), build_scope("fill this in")) == ""


# -- the Delete keys -----------------------------------------------------------------------------------------------------------------
def keyboard(where, role="listitem", state="selected"):
    return Observation(lane=Lane.DESKTOP, where=where, title="", controls=(
        Control(ref=1, role=role, name="Zara", state=frozenset({state})),))


@pytest.mark.parametrize("key,obs,want", [
    ("Delete", keyboard("WhatsApp"), ("delete", False)), ("Backspace", keyboard("Mail"), ("delete", False)),
    ("Delete", keyboard("WhatsApp", "textbox", "focused"), ("", False)), ("Delete", keyboard("Microsoft Excel"), ("", False)),
    ("cmd+delete", keyboard("Finder"), ("", False)), ("cmd+shift+delete", keyboard("Finder"), ("delete", True)),
    ("a", keyboard("WhatsApp"), ("", False)),
])
def test_delete_keys(key, obs, want):
    assert losses.key_deletes(key, obs) == want


# -- the gate: Do it for me, and what the engine's look says ---------------------------------------------------------------------------
def turn(names, task=None):
    return N(controls=[{"name": n, "kind": k, "rect": [0, 0, 40, 20]} for k, n in names], task=task or N(entries=()), heard="")


def test_do_it_for_me_asks_and_its_yes_covers_the_dialog():
    a = act.Action("click", label="Delete chat", control={"kind": "button", "app": "WhatsApp"}, user_asked=True)
    t = turn([("button", "Delete chat"), ("text", "Zara")])
    got = act._loss_on(t, t.task, a, "WhatsApp")
    assert got == {"loss": "delete", "unsure": False}
    d = gate.only_commits(gate.Decision(gate.PASS, "in_scope"), "click", {}, label="Delete chat", app="WhatsApp", user_asked=True,
                          screen=got)
    assert d.verdict == gate.ASK and '"Delete chat"' in d.summary
    t.task.loss_yes = losses.yes_to("delete", d.summary, "Delete chat", "", a.loss[1])
    b = act.Action("click", label="Yes", control={"kind": "button"})
    t.controls += [{"name": "Delete this chat?", "kind": "text", "rect": [0, 0, 40, 20]}, {"name": "Yes", "kind": "button", "rect": [0, 0, 9, 9]}]
    assert act._loss_on(t, t.task, b, "WhatsApp") is None
    t.controls[-2]["name"] = "Delete all 40 chats?"
    assert act._loss_on(t, t.task, b, "WhatsApp") is not None


def test_a_point_is_judged_by_what_is_there():
    obs = Observation(lane=Lane.DESKTOP, where="WhatsApp", controls=(Control(ref=1, role="button", name="Delete", box=(0, 0, 40, 20)),))
    assert screen_of(Command(K.CLICK_AT, x=5, y=5, text="bin icon"), obs)["loss"] == "delete"
    assert screen_of(Command(K.CLICK_AT, x=5, y=5, text="Delete chat"), Observation(lane=Lane.DESKTOP, controls=()))["loss"] == "delete"


# -- a recipe's step marked "always ask" -------------------------------------------------------------------------------------------------
def test_a_recipe_step_marked_always_ask_asks():
    obs = Observation(lane=Lane.WEB, where="https://fly.example.com", controls=(Control(ref=1, role="button", name="Select"),))
    sc = build_scope("find flights on fly.example.com")
    assert tiers.check(Command(K.CLICK, ref=1), obs, sc, min_tier=Tier.ASK).tier == Tier.ASK
    assert tiers.check(Command(K.CLICK, ref=1), obs, sc).tier != Tier.ASK


# -- what a request asks for -------------------------------------------------------------------------------------------------------------
def test_cancelling_an_order_orders_nothing():
    assert commits.words_kinds("cancel my order") == {"cancel"}
    assert commits.words_kinds("cancel my order and book a table") == {"cancel", "pay"}
    assert commits.words_kinds("delete the chat with Zara") == {"delete"}


@pytest.mark.parametrize("listed", [True, False])
async def test_a_click_at_a_point_asks_too(listed):
    """By the button the look lists there, or, on a window that gives none, by the AI's label."""
    obs = Observation(lane=Lane.DESKTOP, where="WhatsApp", title="WhatsApp", image=Screenshot("", (400, 300), (0.0, 0.0), 1.0),
                      controls=(Control(ref=1, role="button", name="Delete", box=(0, 0, 40, 20)),) if listed else ())
    cmd = Command(K.CLICK_AT, x=5, y=5, text="bin icon" if listed else "Delete chat")
    v = await Safety(None).assess(cmd, None, obs, modes.Mode.DRIVE, "tidy up")
    assert (v.action, v.rule) == (CONFIRM, "commit:delete")


# -- Cancel, said with a verb of its own ------------------------------------------------------------------------------------------
JUST_CANCEL = ["Cancel", "Cancel karo", "Cancel kar do", "Cancel karein", "Cancel kijiye", "Cancel kar dijiye", "cancel करें",
               "Cancel कर दें", "कैंसल करें", "रद्द करें", "रद्द करो"]


@pytest.mark.parametrize("name", JUST_CANCEL)
def test_a_cancel_that_names_nothing_only_closes(name):
    assert losses.weigh(name, "button", S()) == ("", False)
    assert losses.weigh(name, "button", S(says=("Delete this chat?",), buttons=("Delete", name))) == ("", False)
    # beside a "Keep it", Cancel is what cancels
    assert losses.weigh(name, "button", S(says=("Cancel your booking?",), buttons=("Keep it", name))) == ("cancel", False)


@pytest.mark.parametrize("name", ["Cancel changes", "Cancel edit", "Cancel editing", "Cancel reply", "Cancel upload", "Cancel this download"])
def test_cancelling_what_is_under_way_is_a_plain_cancel(name):
    assert losses.weigh(name, "button", S()) == ("", False)


@pytest.mark.parametrize("name,sure", [
    ("Cancel subscription", False), ("Cancel my booking", True), ("Cancel order", True), ("Order cancel karo", True),
    ("Cancel booking changes", True), ("Cancel Karachi trip", None), ("Cancel request", False), ("Cancel plan karo", None),
    ("Cancel changes to my plan", None), ("Cancel upload and delete the file", False), ("Cancel Karan", False),
])
def test_a_cancel_that_names_something_still_counts(name, sure):
    got = losses.weigh(name, "button", S())
    assert got[0] == "cancel" and (sure is None or got[1] is sure)
