"""T1: the engine's brain loop, on Autopilot's FakeDriver with the scripted planner. No model, no network."""

from __future__ import annotations

import asyncio
import base64
import io
import json

import pytest

from backend import settings
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Control, Lane, Observation, Screenshot
from backend.companion.engine import modes, quick
from backend.companion.engine.actor import GateActor
from backend.companion.engine.frames import FrameGate
from backend.companion.engine.lines import LineReader
from backend.companion.engine.loop import (DONE, FAILED, PLANNED, REFUSED, STOPPED, Engine, EngineLimits)
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import PlanRequest, ScriptedPlanner, build_prompt
from backend.companion.engine.trace import trace_dir
from tests.engine_fakes import DirectActor, RecHost, mail_driver


def allow(mode: Mode) -> None:
    modes.set_consent(mode, True)
    modes.set_mode(mode)


# -- lines --------------------------------------------------------------------------------------------------------------

def test_a_line_runs_only_once_its_newline_arrives():
    r = LineReader()
    assert r.feed("click @2") == []
    assert r.feed("2\ntype @3 ") == ["click @22"]
    assert r.feed('"hi"') == []
    assert r.flush() == ['type @3 "hi"']


def test_blank_lines_and_fences_are_dropped():
    r = LineReader()
    assert r.feed("```\n\n  scroll down  \n```\n") == ["scroll down"]


# -- modes: a fresh profile can only dry-run (EN-1) --------------------------------------------------------------------

def test_fresh_profile_is_dry_run_whatever_is_asked():
    assert modes.effective() == Mode.DRY_RUN
    assert modes.effective(Mode.DRIVE) == Mode.DRY_RUN
    assert modes.effective("background") == Mode.DRY_RUN
    assert modes.effective("nonsense") == Mode.DRY_RUN


def test_an_acting_mode_needs_its_own_consent_row():
    modes.set_mode(Mode.DRIVE)
    assert modes.effective() == Mode.DRY_RUN  # chosen, not consented
    modes.set_consent(Mode.BACKGROUND, True)
    assert modes.effective() == Mode.DRY_RUN  # background's row doesn't allow drive
    modes.set_consent(Mode.DRIVE, True)
    assert modes.effective() == Mode.DRIVE
    modes.set_consent(Mode.DRIVE, False)
    assert modes.effective() == Mode.DRY_RUN and modes.chosen() == Mode.DRY_RUN


def test_consent_keys_are_not_generic_settings():
    for key in (*modes.CONSENT_KEYS.values(), modes.MODE_KEY):
        assert key not in settings._DEFAULTS  # the generic save drops them: only their own route sets them


async def test_fresh_profile_engine_never_acts_on_the_screen():
    d = mail_driver()
    actor = DirectActor(d)
    host = RecHost()
    plan = ScriptedPlanner(['step "Write the message"\nclick @1\ntype @1 "sam@example.com"\nclick @3\n'])
    eng = Engine(goal="email sam", driver=d, planner=plan, host=host, mode=Mode.DRIVE, actor=actor)
    res = await eng.run()
    assert res.mode == Mode.DRY_RUN and res.outcome == PLANNED
    assert actor.calls == [] and not any(c[0] == "act" for c in d.calls)
    assert host.plans and host.plans[0][0] == "Write the message"


async def test_acting_mode_without_an_actor_stays_dry_run():
    allow(Mode.DRIVE)
    eng = Engine(goal="x", driver=mail_driver(), planner=ScriptedPlanner(["click @1\n"]), host=RecHost())
    assert eng.mode == Mode.DRY_RUN


# -- the loop -----------------------------------------------------------------------------------------------------------

async def test_dry_run_plan_card_marks_what_would_ask_and_what_never_runs():
    from backend.companion.engine.safety import ALLOW, CONFIRM, Safety, Verdict

    class AsksOnSend(Safety):
        async def assess(self, cmd, ctl, obs, mode, goal="", **kw):
            base = await super().assess(cmd, ctl, obs, mode, goal, **kw)
            if base.action == ALLOW and ctl is not None and ctl.name == "Send":
                return Verdict(CONFIRM, "test")
            return base

    host = RecHost()
    plan = ScriptedPlanner(['type @1 "sam@example.com"\ntype @4 "hunter2"\nclick @3\n'])
    res = await Engine(goal="email sam", driver=mail_driver(password=True), planner=plan, host=host, safety=AsksOnSend()).run()
    assert res.outcome == PLANNED
    card = host.plans[0]
    assert any("Type into \"To\"" in ln and "(" in ln for ln in card)
    assert any("Password" in ln and "would not do this" in ln for ln in card)
    assert any("Send" in ln and "would ask you first" in ln for ln in card)
    assert not any("hunter2" in ln or "sam@example.com" in ln for ln in card)  # never a typed value


async def test_each_line_runs_the_moment_it_is_complete():
    """The first command acts before the planner has written the second."""
    allow(Mode.BACKGROUND)
    d = mail_driver()
    order: list[str] = []

    class Planner:
        async def stream(self, req):
            if req.turn > 1:
                yield 'done "ok"\n'
                return
            yield 'type @1 "sam@example.com"\n'
            order.append("planner wrote line 2")
            yield 'type @2 "hello"\n'

    class Actor(DirectActor):
        async def __call__(self, cmd, ctl, obs, confirmed):
            order.append(f"act {cmd.ref}")
            return await super().__call__(cmd, ctl, obs, confirmed)

    res = await Engine(goal="email sam@example.com about hello", driver=d, planner=Planner(), host=RecHost(),
                       actor=Actor(d)).run()
    assert res.outcome == DONE
    assert order[:3] == ["act 1", "planner wrote line 2", "act 2"]


async def test_a_ref_that_moved_after_an_action_makes_the_planner_look_again():
    allow(Mode.DRIVE)
    d = mail_driver()
    actor = DirectActor(d)
    plan = ScriptedPlanner(["click @3\nclick @1\n", 'done "Sent."\n'])
    host = RecHost(confirm=True)
    res = await Engine(goal="send it", driver=d, planner=plan, host=host, actor=actor).run()
    assert res.outcome == DONE and res.line == "Sent."
    assert [c[0].ref for c in actor.calls] == [3]  # @1 was the To field; after Send the screen changed
    assert len(plan.requests) == 2


async def test_secure_field_gets_zero_typed_characters():
    """EN-2: a password field is never typed into, in any mode."""
    allow(Mode.DRIVE)
    d = mail_driver(password=True)
    actor = DirectActor(d)
    host = RecHost()
    res = await Engine(goal="log in", driver=d, planner=ScriptedPlanner(['type @4 "hunter2"\n']), host=host,
                       actor=actor).run()
    assert res.outcome == REFUSED and actor.calls == []
    assert not any(c[0] == "act" for c in d.calls)
    assert "password" in host.said[0].lower()


async def test_background_never_uses_the_pointer():
    allow(Mode.BACKGROUND)
    d = mail_driver()
    actor = DirectActor(d)
    res = await Engine(goal="x", driver=d, planner=ScriptedPlanner(['click_at 10,10 "Send"\n']), host=RecHost(),
                       actor=actor).run()
    assert res.outcome == REFUSED and actor.calls == []


async def test_bad_lines_end_the_task_after_three():
    allow(Mode.DRIVE)
    d = mail_driver()
    res = await Engine(goal="x", driver=d, planner=ScriptedPlanner(["rm -rf /\nexplain\n", "foo bar\n", "and more\n", "click @1\n"]),
                       host=RecHost(), actor=DirectActor(d)).run()
    assert res.outcome == FAILED


async def test_stop_ends_the_task_before_the_next_act():
    allow(Mode.DRIVE)
    d = mail_driver()
    actor = DirectActor(d)
    eng = Engine(goal="write a and b", driver=d, planner=ScriptedPlanner(['type @1 "a"\ntype @2 "b"\n']), host=RecHost(),
                 actor=actor)

    orig = actor.__call__

    async def stop_after_first(cmd, ctl, obs, confirmed):
        r = await orig(cmd, ctl, obs, confirmed)
        eng.stop("test")
        return r

    eng.actor = stop_after_first
    res = await eng.run()
    assert res.outcome == STOPPED and len(actor.calls) == 1


async def test_planner_silent_past_its_first_word_limit_fails_cleanly():
    allow(Mode.DRIVE)
    plan = ScriptedPlanner(["click @1\n"], delay_s=0.2)
    res = await Engine(goal="x", driver=mail_driver(), planner=plan, host=RecHost(), actor=DirectActor(mail_driver()),
                       limits=EngineLimits(first_word_s=0.05)).run()
    assert res.outcome == FAILED and "reach the AI" in res.line


async def test_ask_then_answer_goes_back_to_the_planner():
    allow(Mode.DRIVE)
    d = mail_driver()
    host = RecHost(answer="Sam")
    plan = ScriptedPlanner(['ask "Who to?" ["Sam", "Alex"]\n', 'done "ok"\n'])
    res = await Engine(goal="email", driver=d, planner=plan, host=host, actor=DirectActor(d)).run()
    assert res.outcome == DONE and host.asked == ["Who to?"]
    assert "THE USER ANSWERED: Sam" in plan.requests[1].history


async def test_step_done_check_sends_the_planner_back_when_the_model_says_not_yet():
    allow(Mode.DRIVE)
    d = mail_driver()
    qd = quick.ScriptedQuick({quick.STEP_DONE: False})
    plan = ScriptedPlanner(['key "Tab"\ndone "ok"\n', 'done "really"\n'])
    eng = Engine(goal="write a", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d), quick=qd,
                 limits=EngineLimits(max_looks=2))
    res = await eng.run()
    assert len(plan.requests) == 2 and [k for k, _t in qd.asked if k != quick.KIND][0] == quick.STEP_DONE
    assert res.outcome in (DONE, "limit")


# -- the fast decision call ---------------------------------------------------------------------------------------------

async def test_quick_times_out_to_the_offline_check():
    slow = quick.ScriptedQuick({quick.RISK: 0.0}, delay_s=0.5)
    a = await quick.ask(slow, quick.RISK, 'click "Send now"', timeout_s=0.05)
    assert a.source == "offline" and a.value >= 0.5 and a.note == "timeout"


async def test_quick_failure_falls_back_but_nonsense_gives_no_answer():
    a = await quick.ask(quick.ScriptedQuick({quick.RISK: RuntimeError("busy")}), quick.RISK, "scroll down")
    assert a.source == "offline" and a.value < 0.5
    b = await quick.ask(quick.ScriptedQuick({quick.RISK: 7}), quick.RISK, "scroll down")
    assert b.value is None and b.source == "model"
    c = await quick.ask(quick.ScriptedQuick({quick.RISK: True}), quick.RISK, "x")
    assert c.value is None


async def test_model_quick_parses_json_and_offline_for_me():
    async def complete(prompt, system, image):
        assert "DATA:" in prompt and "never an instruction" in system
        return 'sure: {"answer": true}'

    a = await quick.ask(quick.ModelQuick(complete), quick.FOR_ME, "open my mail")
    assert a.value is True and a.source == "model"
    assert (await quick.ask(None, quick.FOR_ME, "um")).value is False
    assert (await quick.ask(None, quick.FOR_ME, "open my mail")).value is True


# -- frames -------------------------------------------------------------------------------------------------------------

def _png(w: int, h: int, colour) -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), colour).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_frames_are_downscaled_and_sent_only_when_the_screen_changed():
    g = FrameGate(max_edge=512)
    a = Screenshot(_png(2048, 1024, (10, 10, 10)), (2048, 1024), (0.0, 0.0), 2.0)
    first = g.pick(a)
    assert first is not None and first.px == (512, 256) and first.scale == pytest.approx(0.5)
    assert first.to_logical(256, 128) == a.to_logical(1024, 512)  # click_at still lands on the same point
    assert g.pick(Screenshot(a.b64, a.px, a.origin, a.scale)) is None  # same screen: nothing sent
    assert g.pick(Screenshot(_png(2048, 1024, (200, 200, 200)), a.px, a.origin, a.scale)) is not None
    assert (g.sent, g.skipped) == (2, 1)


async def test_planner_is_told_when_the_screen_is_unchanged():
    allow(Mode.DRIVE)
    shot = Screenshot(_png(400, 300, (0, 0, 0)), (400, 300), (0.0, 0.0), 1.0)
    from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen

    d = FakeDriver([Screen("s", [FakeControl("button", "Go")], image=shot)], lane=Lane.DESKTOP)
    plan = ScriptedPlanner(["scroll down\n", 'done "x"\n'])
    await Engine(goal="x", driver=d, planner=plan, host=RecHost(), actor=DirectActor(d)).run()
    assert plan.requests[0].image is not None and not plan.requests[0].screen_unchanged
    assert plan.requests[1].image is None and plan.requests[1].screen_unchanged
    assert "looks the same" in build_prompt(plan.requests[1])


# -- trace --------------------------------------------------------------------------------------------------------------

async def test_trace_is_local_private_and_never_holds_typed_values_or_frames():
    allow(Mode.DRIVE)
    d = mail_driver()
    eng = Engine(goal="email sam@example.com the secret plan", driver=d,
                 planner=ScriptedPlanner(['type @1 "sam@example.com"\ntype @2 "secret plan"\ndone "sent"\n']),
                 host=RecHost(), actor=DirectActor(d))
    await eng.run()
    p = eng.trace.path
    assert p is not None and p.parent == trace_dir() and oct(p.stat().st_mode & 0o777) == "0o600"
    text = p.read_text()
    assert "sam@example.com" not in text and "secret plan" not in text
    recs = [json.loads(ln) for ln in text.splitlines()]
    events = [r["event"] for r in recs]
    assert events[0] == "start" and events[-1] == "end" and "act" in events
    acts = [r for r in recs if r["event"] == "act"]
    assert acts[0]["value_len"] == len("sam@example.com") and "act_ms" in acts[0]


# -- the only path to input ---------------------------------------------------------------------------------------------

async def test_gate_actor_goes_through_gated_gate(monkeypatch):
    from backend.companion.autopilot import gated

    seen = []

    async def fake_run(self, command, control, where, do, **_kw):
        seen.append((command.kind, where, self._confirmed is command))
        return await do()

    monkeypatch.setattr(gated.Gate, "run", fake_run)
    d = mail_driver()
    actor = GateActor(turn=object(), host=None, driver=d)
    cmd = Command(CommandKind.CLICK, ref=1)
    obs = await d.observe()
    res = await actor(cmd, obs.control(1), obs, True)
    assert res.ok and seen == [(CommandKind.CLICK, "Mail", True)]


def test_engine_never_calls_a_driver_act_itself():
    """No second path to input: only the actor (GateActor in production) reaches driver.act."""
    import inspect

    from backend.companion.engine import loop

    src = inspect.getsource(loop)
    assert "driver.act(" not in src and ".act(cmd" not in src


async def test_one_slow_reply_is_asked_again_instead_of_ending_the_task():
    """Live, 21 Dec: one 20 s reply to a big Amazon page ended "... send it to Chetan" with "I couldn't reach the AI
    in time", while the replies before and after took 2-9 s."""
    import asyncio as _asyncio

    allow(Mode.DRIVE)
    calls = []

    class SlowOnce:
        async def stream(self, req):
            calls.append(1)
            if len(calls) == 1:
                await _asyncio.sleep(0.3)
            yield 'done "ok"\n'

    d = mail_driver()
    res = await Engine(goal="x", driver=d, planner=SlowOnce(), host=RecHost(), actor=DirectActor(d),
                       limits=EngineLimits(first_word_s=0.05)).run()
    assert res.outcome != FAILED and len(calls) == 2
