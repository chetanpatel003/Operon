"""UIX-T T1: three safety gates for turn-on. Offline: FakeDriver, the real loop, Check and (F238) the trust gate.

F241  a click on a link that leads off the task's hosts asks (new_domain) before the click, naming the host only; a
      link to a host in scope doesn't ask; a link with no known destination on a page off the task's hosts asks.
F242  a secure field or a dialog somewhere on a page no longer ends the task at the first look: only a step that
      targets a secure field (or is blocked by a CAPTCHA, a permission prompt or an unexpected dialog) goes to the user.
F238  an irreversible click the user approved on Check's card isn't asked again by the gate (act()'s confirmed, for
      that one step); another irreversible step still asks."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest
from uix_loop_helpers import FakeHost, ScriptDecider, Trace, ref

from backend.companion import act, tasks, trace
from backend.companion.autopilot import errors, gated, loop as L, scope, tiers
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Control, Lane, Observation, Tier

# 23 Dec: the app shows a card only before a commit (commits.ONLY). These hold the older rule table under that switch;
# what is live is in test_uix_live_card_policy.py.
EVERY_CARD = pytest.mark.usefixtures("every_card")

SHOP = "https://shop.example.com/popup"


def L_(name, dest=None):
    return Control(ref=1, role="link", name=name, destination=dest,
                   fingerprint={"role": "link", "name": name, "path": []})


def obs(*controls, where=SHOP):
    return Observation(lane=Lane.WEB, controls=tuple(controls), where=where, title="Shop")


# -- F241 --------------------------------------------------------------------------------------------------------------
@EVERY_CARD
def test_a_link_off_the_tasks_hosts_asks_before_the_click_naming_the_host_only():
    sc = scope.build("open the details window", start_page=SHOP)
    v = tiers.check(Command(CommandKind.CLICK, ref=1), obs(L_("Partner offer", "https://elsewhere.example.com/offer?id=77")), sc)
    assert v.tier == Tier.ASK and v.reason_code == errors.NEW_DOMAIN
    assert "elsewhere.example.com" in v.card_text and "id=77" not in v.card_text and "/offer" not in v.card_text


def test_a_link_to_a_host_in_scope_does_not_ask():
    sc = scope.build("open the details window", start_page=SHOP)
    v = tiers.check(Command(CommandKind.CLICK, ref=1), obs(L_("Details", "https://shop.example.com/details")), sc)
    assert v.tier <= Tier.CHANGE, v


@EVERY_CARD
def test_a_link_with_no_known_destination_on_a_page_off_the_tasks_hosts_asks():
    sc = scope.build("open the details window on shop.example.com")
    off = obs(L_("Next page"), where="https://elsewhere.example.com/list")
    v = tiers.check(Command(CommandKind.CLICK, ref=1), off, sc)
    assert v.tier == Tier.ASK and v.reason_code == errors.NEW_DOMAIN
    on = obs(L_("Next page"), where="https://shop.example.com/list")
    assert tiers.check(Command(CommandKind.CLICK, ref=1), on, sc).tier <= Tier.CHANGE  # on the user's own host: as before


@EVERY_CARD
async def test_in_the_loop_the_off_site_link_is_never_clicked_without_a_yes():
    d = FakeDriver([Screen("main", [FakeControl("link", "Partner offer", destination="https://elsewhere.example.com/o"),
                                    FakeControl("button", "Open details window")],
                           on={"Partner offer": "partner"}, where=SHOP),
                    Screen("partner", [], where="https://elsewhere.example.com/o")])
    host = FakeHost(confirm=False)
    ap = L.Autopilot(goal="open the details window", driver=d, host=host, enabled=lambda: True,
                     decider=ScriptDecider([lambda o: f'click @{ref(o, "Partner offer")}', 'done "x"']))
    res = await ap.run()
    assert not [c for c in d.calls if c[0] == "act"] and d.current == "main"
    assert len(host.cards) == 1 and "elsewhere.example.com" in host.cards[0][0] and res.reason == errors.DECLINED


# -- F242 --------------------------------------------------------------------------------------------------------------
LOGIN = "https://shop.example.com/login"


def login_page():
    return FakeDriver([
        Screen("login", [FakeControl("textbox", "Email"), FakeControl("textbox", "Password", secure=True),
                         FakeControl("button", "Sign in"), FakeControl("button", "Search")],
               on={"Search": "results"}, where=LOGIN, title="Sign in", data_text="Sign in to your account."),
        Screen("results", [FakeControl("link", "Desk lamp")], where="https://shop.example.com/search?q=lamp",
               title="Results", data_text="3 lamps."),
    ])


async def test_a_click_elsewhere_on_a_sign_in_page_goes_on():
    d = login_page()
    host = FakeHost()
    ap = L.Autopilot(goal="search lamps on shop.example.com", driver=d, host=host, enabled=lambda: True,
                     decider=ScriptDecider([lambda o: f'click @{ref(o, "Search")}', 'done "Found 3 lamps"']))
    res = await ap.run()
    assert res.state == L.DONE and not host.users, (res, host.users)
    assert [c[1].kind for c in d.calls if c[0] == "act"] == [CommandKind.CLICK]


async def test_typing_into_the_password_field_on_the_same_page_goes_to_the_user():
    d = login_page()
    host = FakeHost(user="stop")
    ap = L.Autopilot(goal="sign in on shop.example.com with hunter2", driver=d, host=host, enabled=lambda: True,
                     decider=ScriptDecider([lambda o: f'type @{ref(o, "Password")} "hunter2"', 'done "x"']))
    res = await ap.run()
    assert host.users and host.users[0][0] in errors.TO_USER and not [c for c in d.calls if c[0] == "act"]
    assert res.state == L.STOPPED_STATE


async def test_a_captcha_blocking_the_page_goes_to_the_user_at_once():
    d = FakeDriver([Screen("c", [FakeControl("checkbox", "I'm not a robot"), FakeControl("button", "Search")],
                           where="https://shop.example.com/check", data_text="Verify you are human.")])
    host = FakeHost(user="stop")
    ap = L.Autopilot(goal="search lamps on shop.example.com", driver=d, host=host, enabled=lambda: True,
                     decider=ScriptDecider([lambda o: f'click @{ref(o, "Search")}', 'done "x"']))
    await ap.run()
    assert host.users and host.users[0][0] == errors.CAPTCHA and not [c for c in d.calls if c[0] == "act"]


# -- F238 --------------------------------------------------------------------------------------------------------------
class GateTurn:
    def __init__(self):
        self.tr = trace.Trace("t1-f238", "type", False)
        self.cancel, self.prep, self.controls, self.profile = threading.Event(), None, [], "autopilot"
        self.task = tasks.TaskRecord("pay for the desk lamp on shop.example.com", "autopilot")
        self.task.set_scope(tasks.Scope((), set_at=time.time()))
        self.gate_cards = []

    def emit(self, ev):
        if ev.get("type") == "confirm":
            self.gate_cards.append(ev.get("summary"))
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], "confirm")


class GatedFake(FakeDriver):
    """A FakeDriver behind the trust gate, as the web lane is (autopilot/gated.py)."""

    def __init__(self, turn, screens):
        super().__init__(screens)
        self.gate = gated.Gate(turn, None)

    async def act(self, command):
        o = await self.observe()
        ctl = o.control(command.ref) if command.ref is not None else None
        return await self.gate.run(command, ctl, o.where, lambda: FakeDriver.act(self, command))


async def test_one_approved_irreversible_click_shows_exactly_one_card():
    turn = GateTurn()
    d = GatedFake(turn, [Screen("pay", [FakeControl("button", "Pay now")], on={"Pay now": "paid"},
                                where="https://shop.example.com/pay"),
                         Screen("paid", [FakeControl("text", "Paid")], where="https://shop.example.com/done")])
    host = FakeHost(confirm=True)
    ap = L.Autopilot(goal="pay for the desk lamp on shop.example.com", driver=d, host=host, enabled=lambda: True,
                     rec=turn.task, decider=ScriptDecider([lambda o: f'click @{ref(o, "Pay now")}', 'done "Paid"']))
    res = await ap.run()
    assert len(host.cards) + len(turn.gate_cards) == 1, (host.cards, turn.gate_cards)
    assert res.state == L.DONE


@EVERY_CARD
async def test_a_second_different_irreversible_click_still_asks():
    turn = GateTurn()
    d = GatedFake(turn, [Screen("a", [FakeControl("button", "Pay now"), FakeControl("button", "Delete account")],
                                on={"Pay now": "b"}, where="https://shop.example.com/pay"),
                         Screen("b", [FakeControl("button", "Delete account")], on={"Delete account": "c"},
                                where="https://shop.example.com/paid"),
                         Screen("c", [], where="https://shop.example.com/gone")])
    host = FakeHost(confirm=True)
    ap = L.Autopilot(goal="pay for the desk lamp on shop.example.com", driver=d, host=host, enabled=lambda: True,
                     rec=turn.task, decider=ScriptDecider([lambda o: f'click @{ref(o, "Pay now")}',
                                                           lambda o: f'click @{ref(o, "Delete account")}', 'done "x"']))
    await ap.run()
    assert len(host.cards) == 2 and not turn.gate_cards  # each step its own one card; no second card for either


# -- F245 --------------------------------------------------------------------------------------------------------------


def signin_page(button: Control) -> Observation:
    return Observation(lane=Lane.WEB, where="https://shop.example.com/login", title="Sign in",
                       data_text="Sign in to your account.",
                       controls=(Control(ref=1, role="textbox", name="Email"),
                                 Control(ref=2, role="textbox", name="Password", secure=True),
                                 Control(ref=3, role="link", name="Forgot password?"), button))


def _btn(name, role="button", state=()):
    return Control(ref=9, role=role, name=name, state=frozenset(state),
                   fingerprint={"role": role, "name": name, "path": []})


@EVERY_CARD
@pytest.mark.parametrize("button", [_btn("Log in"), _btn("Login"), _btn("Continue"), _btn("Next"), _btn("Submit"),
                                    _btn("Sign in"), _btn("Go", role="submit"), _btn("", state=("default",)),
                                    _btn("Weiter")])
def test_a_submit_on_a_sign_in_page_asks_whatever_its_name_or_role(button):
    """F245 (UIX-T): since F242 the page isn't handed over at first look, so its submit button must ask."""
    o = signin_page(button)
    v = tiers.check(Command(CommandKind.CLICK, ref=9), o, scope.build("check my orders", start_page=o.where))
    assert v.tier >= Tier.ASK, (button.name, v)


@pytest.mark.parametrize("button,ref_", [(_btn("Search"), 9), (None, 3)])
def test_a_click_elsewhere_on_a_sign_in_page_still_goes_on(button, ref_):
    o = signin_page(button or _btn("Search"))
    v = tiers.check(Command(CommandKind.CLICK, ref=ref_), o, scope.build("search lamps", start_page=o.where))
    assert v.tier <= Tier.CHANGE, v


def test_without_a_password_field_a_continue_button_is_an_ordinary_click():
    o = Observation(lane=Lane.WEB, where="https://shop.example.com/cart", controls=(_btn("Continue"),))
    assert tiers.check(Command(CommandKind.CLICK, ref=9), o, scope.build("check out", start_page=o.where)).tier <= Tier.CHANGE


# -- F245, round 2: fail closed on a sign-in page ------------------------------------------------------------------------
def signin_with(*extra, focus_email=False):
    base = (Control(ref=1, role="textbox", name="Email", state=frozenset({"focused"}) if focus_email else frozenset()),
            Control(ref=2, role="textbox", name="Password", secure=True),
            Control(ref=4, role="link", name="Forgot password?"))
    return Observation(lane=Lane.WEB, controls=base + tuple(extra), where="https://shop.example.com/login", title="Sign in")


def _tier(cmd, o):
    return tiers.check(cmd, o, scope.build("check my orders", start_page=o.where)).tier


@EVERY_CARD
def test_enter_in_the_email_field_of_a_sign_in_page_asks():
    """Enter in any field submits a form (the browser does it): that signs in."""
    o = signin_with(_btn("Log in"), focus_email=True)
    assert _tier(Command(CommandKind.KEY, key="Enter"), o) >= Tier.ASK


@EVERY_CARD
@pytest.mark.parametrize("key", ["Enter", "Space"])
def test_enter_or_space_on_a_focused_submit_button_asks(key):
    o = signin_with(_btn("Log in", state=("focused",)))
    assert _tier(Command(CommandKind.KEY, key=key), o) >= Tier.ASK


@EVERY_CARD
@pytest.mark.parametrize("name", ["Log in to Acme", "Continue with email", "Login now", "Next step", "Proceed",
                                  "Enter the shop", "OK, let's go"])
def test_every_button_on_a_sign_in_page_asks(name):
    assert _tier(Command(CommandKind.CLICK, ref=9), signin_with(_btn(name))) >= Tier.ASK


@pytest.mark.parametrize("name", ["Search", "Show password", "Hide password", "Show"])
def test_the_short_allow_list_goes_on(name):
    assert _tier(Command(CommandKind.CLICK, ref=9), signin_with(_btn(name))) <= Tier.CHANGE


def test_links_fields_and_other_keys_still_go_on():
    o = signin_with(_btn("Log in"))
    assert _tier(Command(CommandKind.CLICK, ref=4), o) <= Tier.CHANGE  # "Forgot password?"
    assert _tier(Command(CommandKind.CLICK, ref=1), o) <= Tier.CHANGE  # into the Email field
    o = signin_with(_btn("Log in"), focus_email=True)
    assert _tier(Command(CommandKind.KEY, key="Tab"), o) <= Tier.CHANGE


def test_a_page_with_no_password_field_is_unchanged():
    o = Observation(lane=Lane.WEB, where="https://shop.example.com/cart",
                    controls=(Control(ref=1, role="textbox", name="Coupon", state=frozenset({"focused"})),
                              _btn("Continue with email")))
    sc = scope.build("check out", start_page=o.where)
    assert tiers.check(Command(CommandKind.CLICK, ref=9), o, sc).tier <= Tier.CHANGE
    assert tiers.check(Command(CommandKind.KEY, key="Enter"), o, sc).tier <= Tier.CHANGE
