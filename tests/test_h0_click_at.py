"""H0 (Chetan, 15 Dec 2026; contract change approved in the builder's session): an observation may carry the front
window's screenshot, and click_at x,y (logical points) clicks a point of it, only inside it, never on a secure field or
a sensitive region. On the FakeDriver (the contract's reference driver)."""

from __future__ import annotations

import pytest

from backend.companion.autopilot import errors, translator
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import (DRIVER_KINDS, REQUIRES, Command, CommandKind, Lane, Screenshot)

IMG = Screenshot(b64="iVBORw0KGgo=", px=(2000, 1600), origin=(100.0, 50.0), scale=2.0)  # 1000 x 800 points at 100,50


def _driver():
    a = Screen("a", [FakeControl("button", "Full screen", box=(900, 700, 40, 30)),
                     FakeControl("textbox", "Password", secure=True, box=(200, 200, 300, 30)),
                     FakeControl("button", "Pay", box=(600, 600, 80, 30))],
               image=IMG, sensitive=((580, 580, 140, 80),), on={"Full screen": "b"})
    b = Screen("b", [FakeControl("button", "Exit full screen", box=(900, 700, 40, 30))], image=IMG)
    return FakeDriver([a, b], lane=Lane.DESKTOP)


def test_the_contract_types():
    assert CommandKind.CLICK_AT in DRIVER_KINDS and REQUIRES[CommandKind.CLICK_AT] == ("x", "y")
    assert Command(CommandKind.CLICK_AT, x=1.5, y=2.5).x == 1.5
    assert IMG.to_logical(400, 200) == (300.0, 150.0) and IMG.contains(300, 150) and not IMG.contains(1200, 150)
    assert errors.OFF_WINDOW in errors.ALL and errors.SENSITIVE_REGION in errors.TO_USER


async def test_observe_carries_the_screenshot():
    obs = await _driver().observe()
    assert obs.image is IMG


async def test_a_point_on_a_control_clicks_it():
    d = _driver()
    r = await d.act(Command(CommandKind.CLICK_AT, x=920.0, y=715.0))
    assert r.ok and r.changed and (await d.observe()).controls[0].name == "Exit full screen"


@pytest.mark.parametrize("x,y,why", [(50.0, 40.0, errors.OFF_WINDOW), (1150.0, 500.0, errors.OFF_WINDOW),
                                     (350.0, 215.0, errors.SECURE_FIELD), (620.0, 610.0, errors.SENSITIVE_REGION)])
async def test_refused_points(x, y, why):
    r = await _driver().act(Command(CommandKind.CLICK_AT, x=x, y=y))
    assert not r.ok and r.reason == why


async def test_no_screenshot_no_click_at():
    d = FakeDriver([Screen("a", [FakeControl("button", "Go", box=(0, 0, 50, 50))])])
    r = await d.act(Command(CommandKind.CLICK_AT, x=10.0, y=10.0))
    assert not r.ok and r.reason == errors.OFF_WINDOW


@pytest.mark.parametrize("text,xy", [("click_at 920,715", (920.0, 715.0)), ("click_at 920 715", (920.0, 715.0)),
                                     ("click_at 12.5,7", (12.5, 7.0))])
def test_the_translator_reads_click_at(text, xy):
    got = translator.translate(text)
    assert got.ok and got.command.kind == CommandKind.CLICK_AT and (got.command.x, got.command.y) == xy


@pytest.mark.parametrize("text", ["click_at", "click_at 920", "click_at a,b", "click_at 1e9,5", "click_at 1,2,3"])
def test_the_translator_refuses_a_bad_point(text):
    assert not translator.translate(text).ok
