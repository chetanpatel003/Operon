"""E2: show before doing. The dry-run plan card rings each planned target in turn; an acting mode rings the target for a
moment before each click or type. Targets come from this look's control (found by @ref), never a saved position;
click_at by its own point. The ring is the driving overlay's (driving-bar.js, state "show"). Fakes only."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.companion import loop as agent_loop
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import Command, CommandKind, Control, Lane
from backend.companion.engine import config as engine_config, entry, modes
from backend.companion.engine.loop import Engine, target_of
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost
from tests.test_desktop_driver import Turn

ROOT = Path(__file__).resolve().parents[1]


def boxed_driver() -> FakeDriver:
    s = Screen("s", [FakeControl("textbox", "To", box=(10, 10, 200, 24)),
                     FakeControl("button", "Send", box=(10, 50, 60, 24)),
                     FakeControl("textbox", "Password", secure=True, box=(10, 90, 200, 24))],
               where="Mail", title="New message")
    return FakeDriver([s], lane=Lane.DESKTOP)


class ShowHost(RecHost):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.shown: list = []
        self.previews: list = []
        self.order: list = []

    async def show(self, target):
        self.shown.append(target)
        self.order.append(("show", target["label"]))

    def preview(self, targets):
        self.previews.append(list(targets))


def test_targets_come_from_the_look_or_the_click_at_point_never_a_secure_field():
    c = Control(ref=1, role="button", name="Send", box=(10, 50, 60, 24))
    assert target_of(Command(CommandKind.CLICK, ref=1), c, "Click \"Send\"")["screen"] == [10, 50, 60, 24]
    assert target_of(Command(CommandKind.CLICK_AT, x=100, y=100, text="Go"), None, "x")["screen"] == [88, 88, 24, 24]
    sec = Control(ref=2, role="textbox", name="Password", box=(1, 1, 9, 9), secure=True)
    assert target_of(Command(CommandKind.TYPE, ref=2, text="x"), sec, "t") is None
    assert target_of(Command(CommandKind.KEY, key="Enter"), None, "k") is None
    assert target_of(Command(CommandKind.CLICK, ref=3), Control(ref=3, role="button", name="X"), "c") is None


async def test_dry_run_hands_the_plan_its_targets_in_order():
    host = ShowHost()
    await Engine(goal="email sam@example.com", driver=boxed_driver(),
                 planner=ScriptedPlanner(['click @1\ntype @1 "sam@example.com"\nclick @2\nscroll down\n']),
                 host=host).run()
    labels = [t["label"] for t in host.previews[0]]
    assert labels == ['Click "To"', 'Type into "To" (15 characters)', 'Click "Send"'] and host.shown == []


async def test_acting_rings_the_target_before_each_action():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    d = boxed_driver()
    host = ShowHost()

    class Actor(DirectActor):
        async def __call__(self, cmd, ctl, obs, confirmed):
            host.order.append(("act", cmd.ref))
            return await super().__call__(cmd, ctl, obs, confirmed)

    await Engine(goal="write sam@example.com", driver=d, planner=ScriptedPlanner(['type @1 "sam@example.com"\n']),
                 host=host, actor=Actor(d)).run()
    assert host.order[:2] == [("show", 'Type into "To" (15 characters)'), ("act", 1)]
    assert host.shown[0]["screen"] == [10, 10, 200, 24]


async def test_a_stop_while_the_ring_is_up_means_no_action():
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)
    d = boxed_driver()
    actor = DirectActor(d)
    host = ShowHost()
    eng = Engine(goal="write sam@example.com", driver=d, planner=ScriptedPlanner(['type @1 "sam@example.com"\n']),
                 host=host, actor=actor)

    async def show_then_esc(target):
        eng.escape(at=1.0)
        eng.escape(at=1.3)

    host.show = show_then_esc
    res = await eng.run()
    assert res.outcome == "stopped" and actor.calls == []


@pytest.fixture
def quiet(monkeypatch):
    async def fake_say(turn, host, msg, wait_s=30):
        pass

    monkeypatch.setattr(agent_loop, "_say", fake_say)
    monkeypatch.setattr(entry, "SHOW_S", 0)
    monkeypatch.setattr(entry, "PREVIEW_EACH_S", 0.01)


@pytest.mark.engine_routing
async def test_the_overlay_gets_show_rings_while_the_dry_run_plan_card_is_up(monkeypatch, quiet):
    engine_config.set_disclosure_seen()
    d = boxed_driver()

    async def driver_factory(turn, mode):
        return d

    monkeypatch.setattr(entry, "DRIVER_FACTORY", driver_factory)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: ScriptedPlanner(["click @1\nclick @2\n"]))
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    t = Turn()
    t.tinfo, t.turn_id = {}, "t-e2"
    t.answer = None  # the card stays up until we answer it

    async def answer_later():
        from backend.companion import act

        def up():
            return next((e for e in t.events if e.get("kind") == "engine_plan"), None)

        # bug 100: when the card and both its rings are there, however slow this computer is; after 20 s as it is, so a
        # card with no rings fails below
        for _ in range(2000):
            if up() and len({e["text"] for e in t.events if e.get("state") == "show"}) == 2:
                break
            await asyncio.sleep(0.01)
        act.CONFIRMS.answer(up()["id"], "dismiss")

    answer = asyncio.ensure_future(answer_later())
    await asyncio.wait_for(entry.run(t, None, "send it"), 40)
    await answer
    shows = [e for e in t.events if e.get("type") == "driving" and e.get("state") == "show"]
    assert {e["text"] for e in shows} == {'Click "To"', 'Click "Send"'} and len(shows) >= 2
    assert t.events[-1] == {"type": "driving", "state": "show_off", "id": ""} or any(
        e.get("state") == "show_off" for e in t.events)
    card_i = next(i for i, e in enumerate(t.events) if e.get("kind") == "engine_plan")
    first_show = next(i for i, e in enumerate(t.events) if e.get("state") == "show")
    assert first_show > card_i - 1  # the rings go with the card


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_driving_overlay_draws_a_show_ring_and_clears_it(tmp_path):
    js = r"""
require(process.argv[2]); const D = globalThis.OculizDriving;
const els = [];
const mk = (tag) => { const n = { tag, children: [], className: "", style: {}, textContent: "", parentNode: null,
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
  removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null; },
  setAttribute() {}, addEventListener() {}, dataset: {},
  classList: { contains(k) { return n.className.split(" ").includes(k); } } }; return n; };
const body = mk("body");
const doc = { createElement: mk, body };
const h = { doc, toLocal: (x, y) => [x, y], postJSON() {}, updateRegions() {} };
D.handle({ type: "driving", state: "show", screen: [10, 20, 30, 40], text: "Click \"Send\"", ms: 50000 }, h);
const ring = body.children[0];
const out = { cls: ring.className, left: ring.style.left, tip: ring.children[0].textContent };
D.handle({ type: "driving", state: "show_off" }, h);
out.after = body.children.length;
D.handle({ type: "driving", state: "handoff", screen: [1, 1, 5, 5], text: "x" }, h);
D.handle({ type: "driving", state: "show_off" }, h);
out.handoffKept = body.children.length;
console.log(JSON.stringify(out));
process.exit(0);
"""
    f = tmp_path / "d.js"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run(["node", str(f), str(ROOT / "frontend" / "driving-bar.js")], capture_output=True, text=True,
                       timeout=30)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["cls"] == "driving-ring driving-show" and o["left"] == "4px" and o["tip"] == 'Click "Send"'
    assert o["after"] == 0 and o["handoffKept"] == 1  # show_off never clears a hand-off's ring
