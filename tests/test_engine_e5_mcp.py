"""E5: the engine for other agents: a local MCP server over stdio. No port. plan is always a dry run; run uses only the
mode Settings allows (a fresh profile can only dry-run); no tool can change a mode or a consent; every card is
declined (an agent can never confirm a risky step); off by default behind its own Settings row. Fakes only."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from backend.companion.engine import config as engine_config, mcp, modes
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import mail_driver

ROOT = Path(__file__).resolve().parents[1]


def server(replies, driver=None):
    d = driver or mail_driver()

    async def driver_factory(turn, mode):
        return d

    s = mcp.Server(driver_factory=driver_factory, planner_factory=lambda: ScriptedPlanner(list(replies)),
                   quick_factory=lambda: None)
    return s, d


def call(name, args=None, mid=1):
    return {"jsonrpc": "2.0", "id": mid, "method": "tools/call", "params": {"name": name, "arguments": args or {}}}


def body(reply):
    return json.loads(reply["result"]["content"][0]["text"]) if not reply["result"]["isError"] else \
        reply["result"]["content"][0]["text"]


def on():
    mcp.set_enabled(True)
    engine_config.set_disclosure_seen()


# -- the protocol -----------------------------------------------------------------------------------------------------

async def test_initialize_tools_and_notifications():
    s, _ = server([])
    r = await s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert r["result"]["serverInfo"]["name"] == "oculiz-engine" and "tools" in r["result"]["capabilities"]
    assert await s.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    names = [t["name"] for t in (await s.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}))["result"]["tools"]]
    assert names == ["plan", "run", "status", "stop"]
    assert (await s.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"}))["error"]["code"] == -32601
    assert (await s.handle({"id": 4}))["error"]["code"] == -32600


def test_no_tool_can_change_a_mode_a_consent_or_a_setting():
    schema = json.dumps(mcp.TOOLS).lower()
    for word in ("mode", "consent", "setting", "enable", "drive", "background"):
        assert f'"{word}"' not in schema


# -- off by default, and the disclosure first --------------------------------------------------------------------------

async def test_off_by_default_nothing_runs():
    s, d = server(["click @1\n"])
    r = await s.handle(call("plan", {"goal": "x"}))
    assert r["result"]["isError"] and body(r) == mcp.OFF_LINE and d.calls == []
    assert "engine_mcp_enabled" not in __import__("backend.settings", fromlist=["x"])._DEFAULTS


async def test_the_disclosure_must_be_read_first():
    mcp.set_enabled(True)
    s, d = server(["click @1\n"])
    r = await s.handle(call("run", {"goal": "x"}))
    assert body(r) == mcp.DISCLOSURE_LINE and d.calls == []


# -- plan and run -------------------------------------------------------------------------------------------------------

async def test_plan_is_always_a_dry_run_even_with_drive_allowed():
    on()
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    s, d = server(['step "Go"\nclick @1\nclick @3\n'])
    out = body(await s.handle(call("plan", {"goal": "send it"})))
    assert out["outcome"] == "planned" and out["mode"] == "dry_run"
    assert out["plan"][0] == "Go" and any("would ask you first" in x for x in out["plan"])
    assert not any(c[0] == "act" for c in d.calls)


async def test_run_on_a_fresh_profile_is_a_dry_run():
    on()
    s, d = server(["click @1\n"])
    out = body(await s.handle(call("run", {"goal": "click To"})))
    assert out["mode"] == "dry_run" and not any(c[0] == "act" for c in d.calls)


@pytest.mark.parametrize("mode", [Mode.BACKGROUND, Mode.DRIVE])
async def test_run_in_an_acting_mode_is_a_dry_run_with_zero_acts_because_the_users_stop_cant_reach_it(mode):
    """EN-3 (review of #83): Esc twice, a takeover and the driving bar's Stop reach the app's process, never this one.
    So `run` never acts here, whatever Settings allows, and says why."""
    on()
    modes.set_consent(mode, True)
    modes.set_mode(mode)
    s, d = server(["click @1\nscroll down\n", 'done "x"\n'])
    out = body(await s.handle(call("run", {"goal": "click To"})))
    assert out["mode"] == "dry_run" and out["dry_run_only"] == mcp.DRY_ONLY_LINE
    assert not any(c[0] == "act" for c in d.calls)


async def test_the_acting_path_still_goes_through_act_and_the_gate_once_it_is_wired(monkeypatch):
    """When ACTS_HERE is turned on (the stop wired to the app), run uses the Settings mode through gated.Gate and the
    real act(); an agent still can never confirm a risky step, and secure fields are never typed."""
    monkeypatch.setattr(mcp, "ACTS_HERE", True)
    on()
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    from backend.companion.autopilot import gated

    seen = []
    orig = gated.Gate.run

    async def spy(self, command, control, where, do, **kw):
        seen.append(command.kind.value)
        return await orig(self, command, control, where, do, **kw)

    monkeypatch.setattr(gated.Gate, "run", spy)
    s, d = server(["scroll down\n", 'done "Scrolled."\n'])
    out = body(await s.handle(call("run", {"goal": "scroll down"})))
    assert out["outcome"] == "done" and out["mode"] == "drive" and seen == ["scroll"]
    assert Path(out["trace"]).parent.name == "engine"
    s, d = server(["click @3\n"])
    out = body(await s.handle(call("run", {"goal": "send the message"})))
    assert out["outcome"] == "declined" and out["needs_user"] == mcp.NEEDS_USER_LINE
    assert not any(c[0] == "act" for c in d.calls)
    s, d = server(['type @4 "hunter2"\n'], driver=mail_driver(password=True))
    out = body(await s.handle(call("run", {"goal": "log in with hunter2"})))
    assert out["outcome"] == "refused" and not any(c[0] == "act" for c in d.calls)


def test_acting_here_ships_off():
    src = (ROOT / "backend" / "companion" / "engine" / "mcp.py").read_text(encoding="utf-8")
    assert "\nACTS_HERE = False\n" in src


async def test_status_stop_and_busy_while_a_task_runs():
    on()

    class Slow:
        async def stream(self, req):
            yield "scroll down\n"
            await asyncio.sleep(5)
            yield "click @1\n"

    d = mail_driver()

    async def driver_factory(turn, mode):
        return d

    s = mcp.Server(driver_factory=driver_factory, planner_factory=Slow, quick_factory=lambda: None)
    task = asyncio.ensure_future(s.handle(call("plan", {"goal": "x"}, 1)))
    await asyncio.sleep(0.05)
    st = body(await s.handle(call("status", {}, 2)))
    assert st["running"] is True and st["mode"] == "dry_run"
    assert body(await s.handle(call("run", {"goal": "y"}, 3))) == mcp.BUSY_LINE
    assert body(await s.handle(call("stop", {}, 4))) == {"stopped": True}
    out = body(await asyncio.wait_for(task, 2))
    assert out["outcome"] == "stopped"
    assert body(await s.handle(call("status", {}, 5)))["last"]["outcome"] == "stopped"


# -- stdio, end to end: no port ----------------------------------------------------------------------------------------

def test_stdio_round_trip_and_no_listening_port(tmp_path):
    import psutil

    env = {"PATH": "/usr/bin:/bin", "OCULIZ_DATA_DIR": str(tmp_path), "OCULIZ_FAKE_BRAIN": "1",
           "OCULIZ_TEST_NO_KEYCHAIN": "1", "OCULIZ_TEST_MUTE": "1", "HOME": str(tmp_path)}
    p = subprocess.Popen([sys.executable, "run_server.py", "--mcp"], cwd=ROOT, env=env, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n")
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                  "params": {"name": "plan", "arguments": {"goal": "x"}}}) + "\n")
        p.stdin.flush()
        first = json.loads(p.stdout.readline())
        second = json.loads(p.stdout.readline())
        assert first["id"] == 1 and first["result"]["serverInfo"]["name"] == "oculiz-engine"
        assert second["id"] == 2 and second["result"]["isError"] and "off" in second["result"]["content"][0]["text"]
        listening = [c for c in psutil.Process(p.pid).net_connections(kind="inet") if c.status == "LISTEN"]
        assert listening == []
    finally:
        p.stdin.close()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()


# -- the Settings row --------------------------------------------------------------------------------------------------

def test_the_settings_row_is_the_only_way_on(monkeypatch):
    from fastapi.testclient import TestClient

    from backend import settings
    from backend.main import app
    from tests.conftest import TEST_TOKEN

    monkeypatch.setenv("OCULIZ_SETTINGS_KEY", "k")
    c = TestClient(app, base_url="http://127.0.0.1:7842")
    settings.save({"engine_mcp_enabled": True})
    assert mcp.enabled() is False
    r = c.post("/api/companion/engine/settings", headers={"X-Oculiz-Token": TEST_TOKEN}, json={"id": "mcp", "on": True})
    assert r.status_code == 403 and mcp.enabled() is False
    r = c.post("/api/companion/engine/settings", headers={"X-Oculiz-Token": TEST_TOKEN, "X-Oculiz-Settings-Key": "k"},
               json={"id": "mcp", "on": True})
    assert r.json()["mcp"] is True and mcp.enabled() is True
