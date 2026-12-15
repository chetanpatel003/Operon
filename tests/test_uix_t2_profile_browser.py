"""UIX-T T2: saved details behind their switch (F239) and an installed browser before any download (F240).

Offline: autopilot/turn.run with a FakeDriver and a scripted Decide; the overlay's cards are answered by their ids. No
browser starts and nothing downloads (WebDriver.open and install.ensure_browser are replaced). Every test has its own
data folder (tests/conftest.py), so the profile file is a temp one."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest

from backend import settings
from backend.companion import act, tasks, trace
from backend.companion.autopilot import errors, profile_data
from backend.companion.autopilot import turn as ap_turn
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from tests.ui_executor.uix_loop_helpers import ScriptDecider, ref

FORM = "https://shop.example.com/contact"
EMAIL = "asha@example.com"


class Turn:
    def __init__(self, goal: str, plan_answer: str = "confirm"):
        self.tr = trace.Trace("t2", "type", False)
        self.cancel, self.prep, self.controls, self.profile = threading.Event(), None, [], "autopilot"
        self.events, self.plan_answer = [], plan_answer
        self.user_text, self.voice, self.tinfo = goal, False, {"outcome": ""}
        self.task = tasks.TaskRecord(goal, "autopilot")
        self.task.set_scope(tasks.Scope((), set_at=time.time()))

    def emit(self, ev):
        self.events.append(ev)
        if ev.get("type") == "confirm":
            kind = ev.get("kind")
            answer = self.plan_answer if kind == "plan" else "stop" if kind == "stuck" else "cancel"
            asyncio.get_running_loop().call_soon(act.CONFIRMS.answer, ev["id"], answer)

    def plan_cards(self):
        return [e for e in self.events if e.get("type") == "confirm" and e.get("kind") == "plan"]


def form(*controls):
    return FakeDriver([Screen("f", list(controls) or [FakeControl("textbox", "Email", value=""),
                                                      FakeControl("button", "Send")],
                              data_text="Contact us.", where=FORM)])


@pytest.fixture
def wired(monkeypatch):
    def use(driver, *replies):
        async def make(turn):
            return driver
        monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", make)
        monkeypatch.setattr(ap_turn, "DECIDER_FACTORY", lambda: ScriptDecider([*replies, 'done "Filled in"']))
        settings.set_autopilot_enabled(True)
    return use


def typed(driver):
    return [c[1].text for c in driver.calls if c[0] == "act" and c[1].text]


# -- F239 --------------------------------------------------------------------------------------------------------------
async def test_with_the_switch_off_nothing_is_read_from_the_profile_file(wired, monkeypatch):
    profile_data.save_profile({"email": EMAIL})
    read = []
    real = profile_data.load_profile
    monkeypatch.setattr(profile_data, "load_profile", lambda: read.append(1) or real())
    d = form()
    wired(d, lambda o: f'type @{ref(o, "Email")} "{{profile:email}}"')
    turn = Turn("fill in the contact form on shop.example.com")
    await ap_turn.run(turn, None)
    assert read == [] and EMAIL not in typed(d) and not turn.plan_cards()
    assert EMAIL not in json.dumps(turn.events)


async def test_with_the_switch_on_a_saved_email_fills_only_after_the_plan_cards_yes(wired):
    profile_data.save_profile({"email": EMAIL})
    profile_data.set_enabled(True)
    d = form()
    wired(d, lambda o: f'type @{ref(o, "Email")} "{{profile:email}}"')
    turn = Turn("fill in the contact form on shop.example.com")
    res = await ap_turn.run(turn, None)
    card = turn.plan_cards()
    assert card and any(EMAIL in line for line in card[0]["lines"])  # the one place the value is shown
    assert typed(d) == [EMAIL] and d.screens["f"].controls[0].value == EMAIL  # the value, never the placeholder
    assert res.state == "done"  # F228's read-back compares the filled value
    assert EMAIL not in json.dumps(turn.tr.rec)  # the trace keeps no value


async def test_no_to_the_plan_card_types_nothing(wired):
    profile_data.save_profile({"email": EMAIL})
    profile_data.set_enabled(True)
    d = form()
    wired(d, lambda o: f'type @{ref(o, "Email")} "{{profile:email}}"')
    turn = Turn("fill in the contact form on shop.example.com", plan_answer="cancel")
    res = await ap_turn.run(turn, None)
    assert typed(d) == [] and res.reason == errors.DECLINED


async def test_a_saved_value_never_goes_into_a_password_field(wired):
    profile_data.save_profile({"email": EMAIL})
    profile_data.set_enabled(True)
    d = form(FakeControl("textbox", "Password", secure=True), FakeControl("textbox", "Email", value=""))
    wired(d, lambda o: f'type @{ref(o, "Password")} "{{profile:email}}"')
    turn = Turn("fill in the contact form on shop.example.com")
    await ap_turn.run(turn, None)
    assert typed(d) == []


async def test_a_field_the_card_didnt_approve_is_not_filled(wired):
    profile_data.save_profile({"email": EMAIL, "phone": "+91 90000 00000"})
    profile_data.set_enabled(True)
    d = form(FakeControl("textbox", "Email", value=""), FakeControl("textbox", "Phone", value=""))
    wired(d, lambda o: f'type @{ref(o, "Phone")} "{{profile:address}}"')  # address isn't saved: never offered
    turn = Turn("fill in the contact form on shop.example.com")
    await ap_turn.run(turn, None)
    assert typed(d) == []


# -- F240 --------------------------------------------------------------------------------------------------------------
@pytest.fixture
def no_launch(monkeypatch):
    from backend.companion.autopilot.web import driver as web_driver
    from backend.companion.autopilot.web import install

    opened, downloads = [], []

    async def fake_open(cls, **kw):
        opened.append(kw)
        return form()

    monkeypatch.setattr(web_driver.WebDriver, "open", classmethod(fake_open))
    monkeypatch.setattr(install, "ensure_browser", lambda *a, **k: downloads.append(1))
    monkeypatch.setattr(install, "_download", lambda *a, **k: downloads.append(1) or False)
    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", None)
    monkeypatch.setattr(ap_turn, "DECIDER_FACTORY", lambda: ScriptDecider(['done "x"']))
    settings.set_autopilot_enabled(True)
    return opened, downloads


async def test_the_turn_never_opens_oculiz_window_or_downloads_a_browser(no_launch, monkeypatch):
    """H1 (Chetan, 15 Dec 2026): F240's browser choice for Oculiz's own window is gone with the window: a web task
    runs in the user's own browser, or the turn says one line; nothing is opened or downloaded."""
    opened, downloads = no_launch

    async def no_browser(turn, host=None):
        return None
    monkeypatch.setattr(ap_turn, "OWN_BROWSER_FACTORY", no_browser)
    from backend.companion import platform as P
    from backend.companion.platform.base import NoPlatform

    prev = P.install(NoPlatform())  # nothing in front to drive either
    try:
        turn = Turn("search lamps on shop.example.com")
        res = await ap_turn.run(turn, None)
    finally:
        P.install(prev)
    assert opened == [] and downloads == [] and res.line == ap_turn.CANT_HERE_LINE


def test_the_turn_never_calls_ensure_browser():
    """Only install.ensure_browser (which asks first) gets Chromium; no call to it anywhere in the turn's code."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(ap_turn))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", ""))
             in ("ensure_browser", "_download")]
    assert calls == []
