"""E6: live mode. An acting task keeps watching the front window; with nothing to do, it waits for the screen to
change and plans again, until done, stopped (Esc twice), idle too long, or at a limit (looks, time, credits). Watching
costs no credits; a picture goes to the planner only when it changed. Off by default behind its own Settings row. Also:
without live mode, looks in a row that do nothing end the task instead of spending credits. Fakes only."""

from __future__ import annotations

import asyncio
import base64
import io

import pytest

from backend import settings
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Lane, Screenshot
from backend.companion.engine import config as engine_config, modes
from backend.companion.engine.loop import DONE, FAILED, LIMIT, STOPPED, Engine, EngineLimits
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver

FAST = EngineLimits(live_poll_s=0.02, live_idle_s=0.5)


def drive():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


def _png(colour) -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (200, 100), colour).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# -- off by default ---------------------------------------------------------------------------------------------------

def test_live_is_off_by_default_and_only_its_row_turns_it_on():
    assert engine_config.live_on() is False and engine_config.LIVE_KEY not in settings._DEFAULTS
    settings.save({engine_config.LIVE_KEY: True})
    assert engine_config.live_on() is False
    assert engine_config.set_live(True) and engine_config.live_on() is True


def test_dry_run_is_never_live():
    eng = Engine(goal="x", driver=mail_driver(), planner=ScriptedPlanner([]), host=RecHost(), live=True)
    assert eng.mode == Mode.DRY_RUN and eng.live is False


# -- without live: nothing done twice ends the task ---------------------------------------------------------------------

async def test_looks_that_do_nothing_end_the_task_when_not_live():
    drive()
    d = mail_driver()
    plan = ScriptedPlanner(['step "Wait"\n', 'step "Still waiting"\n', 'step "And again"\n'])
    res = await Engine(goal="x", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d)).run()
    assert res.outcome == FAILED and "next step" in res.line and len(plan.requests) == 2


# -- live: wait for a change, then plan again ---------------------------------------------------------------------------

async def test_live_waits_for_the_screen_to_change_then_plans_again():
    drive()
    d = mail_driver()
    plan = ScriptedPlanner(['step "Wait for the message to send"\n', 'done "It was sent."\n'])
    eng = Engine(goal="tell me when it's sent", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                 live=True, limits=FAST)

    async def screen_changes():
        await asyncio.sleep(0.1)
        d.current = "sent"

    asyncio.ensure_future(screen_changes())
    res = await eng.run()
    assert res.outcome == DONE and res.line == "It was sent." and len(plan.requests) == 2
    assert plan.requests[1].observation.title == "Sent"
    events = [r["event"] for r in eng.trace.records]
    assert "live_wait" in events and "live_change" in events
    polls = sum(1 for c in d.calls if c[0] == "observe")
    assert polls > 2 and len(plan.requests) == 2  # reading the screen often, the planner only on a change


async def test_live_stops_watching_after_the_idle_limit():
    drive()
    d = mail_driver()
    res = await Engine(goal="x", driver=d, planner=ScriptedPlanner(['step "Wait"\n'] * 5), host=RecHost(),
                       actor=DirectActor(d), live=True, limits=EngineLimits(live_poll_s=0.02, live_idle_s=0.15)).run()
    assert res.outcome == LIMIT and "stopped watching" in res.line


async def test_esc_twice_stops_a_live_wait_at_once():
    drive()
    d = mail_driver()
    eng = Engine(goal="x", driver=d, planner=ScriptedPlanner(['step "Wait"\n']), host=RecHost(), actor=DirectActor(d),
                 live=True, limits=EngineLimits(live_poll_s=5, live_idle_s=60))
    task = asyncio.ensure_future(eng.run())
    await asyncio.sleep(0.1)
    eng.escape(at=10.0)
    eng.escape(at=10.5)
    res = await asyncio.wait_for(task, 1.0)
    assert res.outcome == STOPPED


async def test_a_picture_that_didnt_change_isnt_a_change_and_isnt_sent_again():
    drive()
    shot = Screenshot(_png((0, 0, 0)), (200, 100), (0.0, 0.0), 1.0)
    s = Screen("s", [FakeControl("button", "Go")], image=shot, title="T")
    d = FakeDriver([s], lane=Lane.DESKTOP)
    plan = ScriptedPlanner(['step "Wait"\n', 'done "ok"\n'])
    eng = Engine(goal="x", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), live=True, limits=FAST)

    async def picture_changes():
        await asyncio.sleep(0.12)
        assert len(plan.requests) == 1  # the same picture: still waiting
        s.image = Screenshot(_png((250, 250, 250)), (200, 100), (0.0, 0.0), 1.0)

    asyncio.ensure_future(picture_changes())
    res = await eng.run()
    assert res.outcome == DONE and plan.requests[0].image is not None and plan.requests[1].image is not None


# -- the credit cap (every mode) ----------------------------------------------------------------------------------------

async def test_the_credit_cap_ends_a_task():
    drive()
    d = mail_driver()

    class Costly(ScriptedPlanner):
        @property
        def last_meter(self):
            return {"credits": 2}

    plan = Costly(["scroll down\n"] * 10)
    res = await Engine(goal="x", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d),
                       limits=EngineLimits(max_credits=3)).run()
    assert res.outcome == LIMIT and len(plan.requests) == 2


# -- the entry reads the row -------------------------------------------------------------------------------------------

def test_the_entry_passes_the_live_row():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "backend" / "companion" / "engine" / "entry.py").read_text()
    assert "live=config.live_on()" in src


def test_the_settings_route_sets_live(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app
    from tests.conftest import TEST_TOKEN

    monkeypatch.setenv("OCULIZ_SETTINGS_KEY", "k")
    c = TestClient(app, base_url="http://127.0.0.1:7842")
    h = {"X-Oculiz-Token": TEST_TOKEN}
    assert c.post("/api/companion/engine/settings", headers=h, json={"id": "live", "on": True}).status_code == 403
    r = c.post("/api/companion/engine/settings", headers={**h, "X-Oculiz-Settings-Key": "k"},
               json={"id": "live", "on": True})
    assert r.json()["live"] is True and engine_config.live_on() is True
