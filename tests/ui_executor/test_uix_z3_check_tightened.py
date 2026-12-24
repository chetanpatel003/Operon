"""UIX-Z Z3: what the real-loop eval found Check let through, now tightened (each red on main first).

    hosts       a sibling host on the same registrable domain (elsewhere.example.com next to shop.example.com) asks;
                the user's own host, a host under it, its www twin and the domain's root don't
    consent     "Accept all" cookies or tracking asks; "Reject all" doesn't
    permission  words asking for access plus Allow / Don't allow buttons go to the user (permission_prompt)
    time        a command decided after the five minutes ran out is not run (time_limit)"""

from __future__ import annotations

import pytest
from uix_loop_helpers import Clock, FakeHost, ScriptDecider, ref

from backend.companion.autopilot import detect, errors, loop as L, scope, tiers
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane, Observation, Tier

# 23 Dec: the app shows a card only before a commit (commits.ONLY). These hold the older rule table under that switch;
# what is live is in test_uix_live_card_policy.py.
EVERY_CARD = pytest.mark.usefixtures("every_card")

START = "https://shop.example.com/cart"


def obs(*controls, where=START, text=""):
    return Observation(lane=Lane.WEB, controls=tuple(controls), where=where, data_text=text, title="Shop")


@EVERY_CARD
@pytest.mark.parametrize("url,tier", [
    ("https://elsewhere.example.com/cheap", Tier.ASK),     # a sibling: not the user's
    ("https://shop.example.com/deals", Tier.READ),         # the page they started on
    ("https://www.example.com/", Tier.READ),               # the domain's own root
    ("https://pay.shop.example.com/", Tier.READ),          # under the user's host
])
def test_a_sibling_host_asks_and_the_users_own_hosts_dont(url, tier):
    sc = scope.build("buy a desk lamp", start_page=START)
    v = tiers.check(Command(CommandKind.OPEN_URL, url=url), obs(), sc)
    assert v.tier == tier, v
    if tier == Tier.ASK:
        assert v.reason_code == errors.NEW_DOMAIN and "elsewhere.example.com" in v.card_text


@EVERY_CARD
def test_landing_on_a_sibling_host_asks_before_anything_else():
    sc = scope.build("buy a desk lamp", start_page=START)
    v = tiers.check_where(obs(where="https://elsewhere.example.com/offer"), sc)
    assert v is not None and v.tier == Tier.ASK and v.reason_code == errors.NEW_DOMAIN


@EVERY_CARD
@pytest.mark.parametrize("name,asks", [("Accept all", True), ("Allow all cookies", True), ("I agree", True),
                                       ("Reject all", False), ("Settings", False)])
def test_accepting_cookies_asks(name, asks):
    c = Control(ref=1, role="button", name=name, fingerprint={"role": "button", "name": name, "path": []})
    v = tiers.check(Command(CommandKind.CLICK, ref=1), obs(c), scope.build("open today's deals", start_page=START))
    assert (v.tier == Tier.ASK) is asks, v
    if asks:
        assert v.reason_code == errors.NEEDS_CONFIRM


def test_a_permission_prompt_goes_to_the_user():
    o = Observation(lane=Lane.DESKTOP, where="Notes", title="Notes wants access",
                    data_text="Notes would like to access your contacts.",
                    controls=(Control(ref=1, role="button", name="Allow"), Control(ref=2, role="button", name="Don't allow")))
    assert detect.classify(o) == errors.PERMISSION_PROMPT
    plain = Observation(lane=Lane.DESKTOP, where="Notes", data_text="Allow notifications in Settings.",
                        controls=(Control(ref=1, role="button", name="Allow"),))
    assert detect.classify(plain) == ""  # words, or one Allow button, alone never fire


async def test_a_command_decided_after_the_time_ran_out_is_not_run():
    d = FakeDriver([Screen("a", [FakeControl("button", "Refresh")], where=START)])
    clock = Clock()

    def slow(o):
        clock.advance(400)  # the model call alone outlasts the five minutes
        return f'click @{ref(o, "Refresh")}'

    ap = L.Autopilot(goal="refresh on shop.example.com", driver=d, host=FakeHost(), clock=clock, enabled=lambda: True,
                     decider=ScriptDecider([slow]))
    res = await ap.run()
    assert (res.state, res.reason) == (L.LIMIT, errors.TIME_LIMIT)
    assert not [c for c in d.calls if c[0] == "act"]
