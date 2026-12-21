"""E4: the doctor and the first-run polish. What a dry run on the fake brain and the fake driver showed was rough:
the scripted model's reply wasn't an engine plan, Oculiz's own window in front gave a plan of refusals, a 429 (out of
credits, the engine's daily limit) said only "I couldn't reach the AI", and the doctor said "All set" under a FIX
line. Fakes only; no model, no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.companion import brain, loop as agent_loop
from backend.companion.autopilot.types import Lane, Observation
from backend.companion.engine import config as engine_config, doctor, entry
from backend.companion.engine.loop import FAILED, PLANNED, Engine
from backend.companion.engine.models import BrainPlanner, demo_reply
from backend.companion.engine.planner import PlannerError, PlanRequest, ScriptedPlanner
from tests.engine_fakes import RecHost, mail_driver
from tests.test_desktop_driver import Turn

ROOT = Path(__file__).resolve().parents[1]


# -- the scripted model gives a real engine plan --------------------------------------------------------------------

async def test_the_fake_brain_gives_a_demo_plan(monkeypatch):
    async def pick(skip=()):
        return "fake", "scripted-test-model"

    monkeypatch.setattr(brain, "pick", pick)
    host = RecHost()
    res = await Engine(goal="anything", driver=mail_driver(), planner=BrainPlanner(), host=host).run()
    assert res.outcome == PLANNED
    assert host.plans[0][:2] == ["Look at the screen", "Point at To"] and '  Click "To"' in host.plans[0]


def test_the_demo_never_points_at_a_secure_field():
    from backend.companion.autopilot.types import Control

    obs = Observation(lane=Lane.DESKTOP, controls=(Control(ref=1, role="textbox", name="Password", secure=True),))
    assert not any("click" in x for x in demo_reply(PlanRequest(goal="g", observation=obs)))


# -- the server's own words for a limit --------------------------------------------------------------------------------

async def test_a_429_says_the_servers_words_not_a_generic_line(monkeypatch):
    from backend.clients.base import ModelClientError

    async def pick(skip=()):
        return "oculiz_ai", ""

    class Client:
        kind = ""

        async def complete(self, **kw):
            raise ModelClientError("Oculiz AI", "You've used today's Oculiz actions. They're back at midnight UTC.",
                                   is_quota_error=True)
            yield ""  # pragma: no cover

    monkeypatch.setattr(brain, "pick", pick)
    monkeypatch.setattr(brain, "get_client", lambda tool: Client())
    res = await Engine(goal="x", driver=mail_driver(), planner=BrainPlanner(), host=RecHost()).run()
    assert res.outcome == FAILED and res.line.startswith("You've used today's Oculiz actions")


async def test_other_failures_keep_the_plain_line():
    res = await Engine(goal="x", driver=mail_driver(), planner=ScriptedPlanner([], fail=PlannerError("boom")),
                       host=RecHost()).run()
    assert res.line == "I couldn't reach the AI."


# -- Oculiz's own window in front ----------------------------------------------------------------------------------

@pytest.mark.parametrize("front,own", [({"pid": 5, "bundle_id": "com.oculiz.app"}, True),
                                       ({"pid": 5, "app": "Oculiz"}, True),
                                       ({"pid": 5, "process": "oculiz"}, True),
                                       ({"pid": 5, "app": "TextEdit", "bundle_id": "com.apple.TextEdit"}, False),
                                       ({"pid": 5, "app": "Oculiz Notes"}, False)])
def test_own_window(front, own):
    assert entry.own_window(front) is own


@pytest.mark.engine_routing
async def test_oculiz_in_front_still_plans_and_a_screen_command_gets_the_own_window_line(monkeypatch):
    """G1 (Chetan's first real run): Oculiz's own window in front never refuses the request up front. The planner
    runs (text only, told no window is in front); a screen command then gets the own-window line."""
    from backend.companion import platform

    engine_config.set_disclosure_seen()
    said = []

    async def say(turn, host, msg, wait_s=30):
        said.append(msg)

    class Wins:
        front = {"hwnd": 1, "pid": 9, "app": "Oculiz", "bundle_id": "com.oculiz.app"}

    class P:
        def windows(self):
            return Wins()

    monkeypatch.setattr(agent_loop, "_say", say)
    monkeypatch.setattr(platform, "get", lambda: P())
    planners = []

    def make():
        p = ScriptedPlanner(['type @1 "hello"\n'])
        planners.append(p)
        return p

    monkeypatch.setattr(entry, "PLANNER_FACTORY", make)
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    t = Turn()
    t.tinfo, t.turn_id, t.answer = {}, "t-e4", "dismiss"
    res = await entry.run(t, None, "write hello in it")
    assert res.outcome == "refused" and res.line == entry.OWN_WINDOW_LINE and said == [entry.OWN_WINDOW_LINE]
    assert planners and "NO WINDOW IS IN FRONT" in __import__("backend.companion.engine.planner", fromlist=["x"]
                                                             ).build_prompt(planners[0].requests[0])


# -- the doctor -------------------------------------------------------------------------------------------------------

def test_a_fresh_profile_doctor_never_says_all_set_under_a_fix(monkeypatch):
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    txt = doctor.text()
    assert "FIX Read" not in txt and "Next: read 'What leaves your computer'" in txt
    r = doctor.run()
    assert r["ok"] is (not any(c["ok"] is False for c in r["checks"]))


def test_the_doctor_shows_credits_left_without_calling_a_model(monkeypatch):
    from backend import oculiz_account

    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    monkeypatch.setattr(oculiz_account, "has_token", lambda: True)

    async def status(force=False):
        return {"ai_ready": True, "credits_left": 42.5}

    monkeypatch.setattr(oculiz_account, "status", status)
    rows = {c["check"]: c for c in doctor.route()}
    assert rows["oculiz_ai_status"]["ok"] is True and "42.5 credits left" in rows["oculiz_ai_status"]["line"]
    assert "free" in rows["oculiz_ai_status"]["line"]


@pytest.mark.parametrize("st,ok,words", [({"offline": True, "ai_ready": True}, False, "can't be reached"),
                                         ({"ai_ready": False}, False, "expired"),
                                         ({"ai_ready": True, "credits_left": 0}, False, "0 credits left")])
def test_the_doctor_says_what_is_wrong_with_oculiz_ai(monkeypatch, st, ok, words):
    from backend import oculiz_account

    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    monkeypatch.setattr(oculiz_account, "has_token", lambda: True)

    async def status(force=False):
        return st

    monkeypatch.setattr(oculiz_account, "status", status)
    row = [c for c in doctor.route() if c["check"] == "oculiz_ai_status"][0]
    assert row["ok"] is ok and words in row["line"]


def test_first_run_guide_matches_what_ships():
    g = (ROOT / "docs" / "engine-first-run.md").read_text(encoding="utf-8")
    for must in ("Haiku", "I've read this", "Check what the engine needs", "dashed ring", "Esc twice",
                 "save that as", "Use the old companion", "This was a dry run, so nothing was clicked"):
        assert must in g, must
    from backend.companion.engine.entry import plan_summary

    assert "This was a dry run, so nothing was clicked." in plan_summary(["a", "  b"])


@pytest.mark.parametrize("where, own", [
    ("Oculiz", True), ("oculiz.exe", True), ("com.oculiz.app", True), ("Oculiz.app", True),
    ("WindowsTerminal", False), ("explorer", False), ("WINWORD", False), ("https://oculiz.com/", False), ("", False),
])
def test_oculiz_own_window_is_known_by_its_app_never_by_a_title(where, own):
    """Live, 21 Dec: a terminal titled "Oculiz-Development-Session" was refused as Oculiz's own window."""
    from backend.companion.engine import safety

    assert safety.own_app(where) is own
