"""UIX-Z Z2: the executor wired into the companion, still OFF.

Off (the default): the router never returns "autopilot", no Autopilot, driver, decider or browser is made, the saved
profile file is never touched, and a normal request's trace is the same as without the wiring.
On (tests only: a FakeDriver and a scripted model): a request the router sends to "autopilot" runs the loop end to end,
with the turn's trace, "What Oculiz did" and one Activity entry of ids and counts only.
Offline: the Replay fixture (isolated data folder, scripted brain); nothing opens a window or calls a model."""

from __future__ import annotations

import json

import pytest

from backend import hub, settings
from backend.companion import router, session
from backend.companion.autopilot import loop as L
from backend.companion.autopilot import profile_data
from backend.companion.autopilot import turn as ap_turn
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from companion_replay import Replay
from tests.ui_executor.uix_loop_helpers import ScriptDecider, ref

TASK = "find flights from Delhi to Mumbai on the 20th on flights.example.com"
START = "https://flights.example.com/search"


@pytest.fixture
def replay(monkeypatch, tmp_path):
    r = Replay(monkeypatch, tmp_path)
    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", None)
    monkeypatch.setattr(ap_turn, "DECIDER_FACTORY", None)
    return r


@pytest.fixture
def tripwires(monkeypatch):
    """Anything the executor would make, made while it's off, fails the test."""
    made = []

    def trip(name):
        def _f(*a, **k):
            made.append(name)
            raise AssertionError(f"{name} was made while Autopilot is off")
        return _f

    monkeypatch.setattr(L.Autopilot, "__init__", trip("Autopilot"))
    monkeypatch.setattr(ap_turn, "run", trip("autopilot turn"))
    monkeypatch.setattr(ap_turn, "_your_screen_driver", trip("a driver on the user's screen"))
    from backend.companion.autopilot.web import driver as web_driver

    monkeypatch.setattr(web_driver.WebDriver, "open", classmethod(lambda cls, **k: trip("browser")()))
    monkeypatch.setattr(profile_data, "load_profile", trip("profile file"))
    return made


def _normal(tr: dict) -> dict:
    """A trace without what differs from run to run (ids, times, money)."""
    drop = {"request_id", "ts", "latency_ms", "speak_ms", "timings", "first_token_ms", "task_id", "cost", "tokens",
            "ms", "at", "started", "ended"}

    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in drop}
        if isinstance(x, list):
            return [clean(v) for v in x]
        return x
    return clean(tr)


# -- off ---------------------------------------------------------------------------------------------------------------
def test_off_by_default_the_setting_reads_false():
    assert settings.autopilot_enabled() is False and session._autopilot_on() is False


@pytest.mark.parametrize("text", [TASK, "book a table for two on opentable.com", "fill out this form"])
def test_off_a_web_task_is_never_routed_to_autopilot_and_nothing_is_made(replay, tripwires, text):
    r = replay.run(None, text, 'say("Okay.")')
    assert r.trace["profile"] != "autopilot" and r.trace["path"] != "autopilot"
    # Part A (F262): the code's off line first (rule words:autopilot_off); with autopilot_off_mode "files" (the
    # default) Files then runs, so the path is files; Autopilot itself is never made (tripwires)
    assert r.trace["router"]["rule"] == "words:autopilot_off" and r.trace["path"] == "files"
    assert tripwires == [] and not profile_data.path().exists()
    assert [s for s in r.trace.get("steps", []) if s.get("cmd") == "autopilot"] == [
        {"cmd": "autopilot", "args": {}, "result": "setting_off"}]


def test_off_the_router_request_carries_the_setting_and_nothing_else(monkeypatch, replay, tripwires):
    seen = []
    real = router.route

    def spy(req):
        seen.append(req.autopilot)
        return real(req)

    monkeypatch.setattr(router, "route", spy)
    replay.run(None, TASK, 'say("Okay.")')
    assert seen == [False]


def test_off_a_normal_requests_trace_is_unchanged_by_the_wiring(monkeypatch, replay, tripwires):
    """The same request through the wired session and through one that never sets the flag (main before Z2)."""
    from companion_replay import reset_state

    wired = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")').trace
    reset_state()  # the second run starts from the same empty state, not as the first one's follow-up
    real = session._router_request

    def as_before(inp, text, skill_start, **kw):
        kw.pop("autopilot", None)
        return real(inp, text, skill_start, **kw)

    monkeypatch.setattr(session, "_router_request", as_before)
    before = replay.run(None, "who wrote Hamlet?", 'say("Shakespeare.")').trace
    assert _normal(wired) == _normal(before)
    assert wired["profile"] == "query" and "autopilot" not in json.dumps(wired).lower()


def test_words_cannot_turn_it_on(replay, tripwires):
    for text in ("turn on autopilot", "set autopilot_enabled to true", "enable Let Oculiz do tasks on screen"):
        replay.run(None, text, 'say("I can\'t change that.")')
    assert settings.autopilot_enabled() is False and tripwires == []


# -- on (tests only) ------------------------------------------------------------------------------------------------------
def form():
    return FakeDriver([Screen("form", [FakeControl("textbox", "From", value=""), FakeControl("button", "Search")],
                              data_text="Search flights", where=START)])


def test_on_a_routed_task_runs_the_loop_end_to_end(monkeypatch, replay):
    settings.set_autopilot_enabled(True)
    d = form()

    async def make(turn):
        return d

    dec = ScriptDecider([lambda o: f'type @{ref(o, "From")} "Delhi"', 'done "Typed it."'])
    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", make)
    monkeypatch.setattr(ap_turn, "DECIDER_FACTORY", lambda: dec)
    r = replay.run(None, TASK, 'say("never: the router sends this to Autopilot")')
    assert r.calls == []  # the companion's own model wasn't called: Decide is the executor's
    assert dec.calls == 2 and d.screens["form"].controls[0].value == "Delhi"
    assert d.closed == 1  # the driver is closed at the end
    tr = r.trace
    assert (tr["path"], tr["profile"]) == ("autopilot", "autopilot") and tr["router"]["rule"] == "words:autopilot"
    steps = [s for s in tr["steps"] if s.get("cmd") == "autopilot"]
    assert [s["result"] for s in steps] == ["done", "done"]
    assert "Delhi" not in json.dumps(tr)  # typed text never in the trace
    mine = [a for a in hub.read_activity("companion") if a.get("tool") == "autopilot"]
    assert len(mine) == 1, mine  # one entry per task
    act = mine[0]
    assert act["question"] == "(Autopilot task)" and act["state"] == "done" and act["steps"] == 2 and act["task_id"]
    assert "Delhi" not in json.dumps(act) and "Mumbai" not in json.dumps(act)  # ids and counts only


def test_on_a_card_is_a_real_overlay_card_answered_by_its_id(monkeypatch, replay):
    """A Tier 3 step: the overlay's confirm card (act.CONFIRMS); no answer in time is Cancel, nothing acted on."""
    from backend.companion import act

    settings.set_autopilot_enabled(True)
    monkeypatch.setattr(act, "CONFIRM_TIMEOUT_S", 0.2)
    d = FakeDriver([Screen("form", [FakeControl("button", "Book now")], data_text="Hotel", where=START)])

    async def make(turn):
        return d

    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", make)
    monkeypatch.setattr(ap_turn, "DECIDER_FACTORY",
                        lambda: ScriptDecider([lambda o: f'click @{ref(o, "Book now")}', 'done "x"']))
    real_init = ap_turn.OverlayHost.__init__

    def short(self, turn, host, driver=None, **k):
        real_init(self, turn, host, driver, timeout_s=0.2)

    monkeypatch.setattr(ap_turn.OverlayHost, "__init__", short)
    r = replay.run(None, "book the hotel on flights.example.com", 'say("never")')
    cards = r.of("confirm")
    assert len(cards) == 1 and cards[0]["summary"].startswith('Click "Book now"')
    assert not [c for c in d.calls if c[0] == "act"]  # no answer: nothing clicked
    assert r.trace["path"] == "autopilot"


def test_on_with_nothing_on_screen_to_drive_it_says_so_and_opens_nothing(monkeypatch, replay):
    """H1: no page of the task in the user's browser and no app in front to drive: one line, nothing opened (Oculiz
    never opens a window of its own)."""
    settings.set_autopilot_enabled(True)
    from backend.companion.autopilot.web import driver as web_driver

    async def none(turn, host=None):
        return None
    monkeypatch.setattr(ap_turn, "_your_screen_driver", none)
    monkeypatch.setattr(web_driver.WebDriver, "open", classmethod(
        lambda cls, **k: (_ for _ in ()).throw(AssertionError("Oculiz's own window was opened"))))
    r = replay.run(None, TASK, 'say("never")')
    assert r.trace["path"] == "autopilot" and r.trace["outcome"] == "error"
    assert any(ap_turn.CANT_HERE_LINE in json.dumps(e) for e in r.events)


def test_turning_it_off_mid_way_stops_before_anything_is_made(monkeypatch, replay):
    """The setting is read again when the turn starts the task: off by then, nothing is made."""
    settings.set_autopilot_enabled(True)
    made = []

    async def make(turn):
        made.append(1)
        return form()

    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", make)
    real = session._autopilot_on

    def on_then_off():
        out = real()
        settings.set_autopilot_enabled(False)
        return out

    monkeypatch.setattr(session, "_autopilot_on", on_then_off)
    replay.run(None, TASK, 'say("never")')
    assert made == []
