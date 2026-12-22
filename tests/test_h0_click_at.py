"""H0 (Chetan, 15 Dec 2026; contract change approved in the builder's session): an observation may carry the front
window's screenshot, and click_at x,y (logical points) clicks a point of it, only inside it, never on a secure field or
a sensitive region. On the FakeDriver (the contract's reference driver)."""

from __future__ import annotations

import pytest

from backend.companion.autopilot import errors, translator
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import (DRIVER_KINDS, REQUIRES, Command, CommandKind, Lane, Screenshot)

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

IMG = Screenshot(b64="iVBORw0KGgo=", px=(2000, 1600), origin=(100.0, 50.0), scale=2.0)  # 1000 x 800 points at 100,50


def _driver():
    a = Screen("a", [FakeControl("button", "Full screen", box=(900, 700, 40, 30)),
                     FakeControl("textbox", "Password", secure=True, box=(200, 200, 300, 30)),
                     FakeControl("button", "Pay", box=(600, 600, 80, 30))],
               image=IMG, sensitive=((580, 580, 140, 80),), on={"Full screen": "b"})
    b = Screen("b", [FakeControl("button", "Exit full screen", box=(900, 700, 40, 30))], image=IMG)
    return FakeDriver([a, b], lane=Lane.DESKTOP)


def test_the_contract_types():
    assert CommandKind.CLICK_AT in DRIVER_KINDS and REQUIRES[CommandKind.CLICK_AT] == ("x", "y", "text")
    assert Command(CommandKind.CLICK_AT, x=1.5, y=2.5, text="Go").x == 1.5
    assert IMG.to_logical(400, 200) == (300.0, 150.0) and IMG.contains(300, 150) and not IMG.contains(1200, 150)
    assert errors.OFF_WINDOW in errors.ALL and errors.SENSITIVE_REGION in errors.TO_USER


async def test_observe_carries_the_screenshot():
    obs = await _driver().observe()
    assert obs.image is IMG


async def test_a_point_on_a_control_clicks_it():
    d = _driver()
    r = await d.act(Command(CommandKind.CLICK_AT, x=920.0, y=715.0, text="Full screen"))
    assert r.ok and r.changed and (await d.observe()).controls[0].name == "Exit full screen"


@pytest.mark.parametrize("x,y,label,why", [(50.0, 40.0, "Go", errors.OFF_WINDOW),
                                           (1150.0, 500.0, "Go", errors.OFF_WINDOW),
                                           (350.0, 215.0, "Password", errors.SECURE_FIELD),
                                           (620.0, 610.0, "Pay", errors.SENSITIVE_REGION),
                                           (920.0, 715.0, "Delete account", errors.NO_SUCH_CONTROL)])  # not what's there
async def test_refused_points(x, y, label, why):
    r = await _driver().act(Command(CommandKind.CLICK_AT, x=x, y=y, text=label))
    assert not r.ok and r.reason == why


async def test_no_screenshot_no_click_at():
    d = FakeDriver([Screen("a", [FakeControl("button", "Go", box=(0, 0, 50, 50))])])
    r = await d.act(Command(CommandKind.CLICK_AT, x=10.0, y=10.0, text="Go"))
    assert not r.ok and r.reason == errors.OFF_WINDOW


@pytest.mark.parametrize("text,xy", [('click_at 920,715 "Full screen"', (920.0, 715.0)),
                                     ('click_at 920 715 "Full screen"', (920.0, 715.0)),
                                     ('click_at 12.5,7 "Full screen"', (12.5, 7.0))])
def test_the_translator_reads_click_at(text, xy):
    got = translator.translate(text)
    assert got.ok and got.command.kind == CommandKind.CLICK_AT and (got.command.x, got.command.y) == xy
    assert got.command.text == "Full screen"


@pytest.mark.parametrize("text", ["click_at", 'click_at 920 "Go"', 'click_at a,b "Go"', 'click_at 1e9,5 "Go"',
                                  'click_at 1,2,3 "Go"', "click_at 920,715", 'click_at 920,715 ""'])
def test_the_translator_refuses_a_bad_point(text):
    assert not translator.translate(text).ok



# -- Check (tiers.check): the label is judged like any click; no screenshot, no click_at --------------------------------
def _obs(*controls, image=IMG, data=""):
    from backend.companion.autopilot.types import Observation

    return Observation(Lane.DESKTOP, tuple(controls), data_text=data, title="Shop", where="Shop", image=image)


def _scope():
    from backend.companion.autopilot import scope as scope_mod

    return scope_mod.build("buy a phone case on Shop")


def test_check_asks_for_a_click_at_on_a_commit_label():
    from backend.companion.autopilot import tiers
    from backend.companion.autopilot.types import Tier

    v = tiers.check(Command(CommandKind.CLICK_AT, x=640.0, y=620.0, text="Place order"), _obs(), _scope())
    assert v.tier >= Tier.ASK and not v.allowed


def test_check_judges_what_is_really_at_the_point_too():
    """The label says "Continue", but the observation lists "Delete account" there: the stricter tier."""
    from backend.companion.autopilot import tiers
    from backend.companion.autopilot.types import Control, Tier

    under = Control(ref=4, role="button", name="Delete account", box=(600.0, 600.0, 100.0, 40.0))
    v = tiers.check(Command(CommandKind.CLICK_AT, x=640.0, y=620.0, text="Continue"), _obs(under), _scope())
    assert v.tier >= Tier.ASK and not v.allowed


def test_check_never_clicks_a_secure_field_at_the_point():
    from backend.companion.autopilot import tiers
    from backend.companion.autopilot.types import Control, Tier

    pw = Control(ref=5, role="textbox", name="Password", secure=True, box=(600.0, 600.0, 200.0, 30.0))
    v = tiers.check(Command(CommandKind.CLICK_AT, x=640.0, y=610.0, text="field"), _obs(pw), _scope())
    assert v.tier == Tier.NEVER and v.reason_code == errors.SECURE_FIELD


def test_check_refuses_click_at_with_no_screenshot():
    from backend.companion.autopilot import tiers
    from backend.companion.autopilot.types import Tier

    v = tiers.check(Command(CommandKind.CLICK_AT, x=640.0, y=620.0, text="Full screen"), _obs(image=None), _scope())
    assert v.tier == Tier.NEVER and v.reason_code == errors.OFF_WINDOW


def test_check_lets_a_plain_label_through_as_a_change():
    from backend.companion.autopilot import tiers
    from backend.companion.autopilot.types import Tier

    v = tiers.check(Command(CommandKind.CLICK_AT, x=640.0, y=620.0, text="Full screen"), _obs(), _scope())
    assert v.allowed and v.tier == Tier.CHANGE


def test_a_long_label_is_cut_to_40_characters():
    """Live, 18 Dec (Gmail): a long label is a description, cut, not a reason to refuse the click."""
    got = translator.translate('click_at 920,715 "' + "x" * 41 + '"')
    assert got.ok and len(got.command.text) == 40
