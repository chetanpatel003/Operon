"""F107: after Guide shows a plan, "guide me through it" (or "walk me through it", "start") starts that plan's
walkthrough at step 1 of the same task, by rule, never through the fallback label; every failure has its own line
written by code (busy, timeout, unreadable reply, no plan to start from), never "lost my train of thought"; and
after a failed start the panel and the reply agree."""

from __future__ import annotations

import pytest

from backend.companion import brain, router_fallback, session
from companion_replay import Replay

PLAN = ('title("Copy an app from your phone")\n'
        'plan(["Install an APK extractor on the phone", "Extract the app to phone storage", '
        '"Open Android File Transfer", "Drag the APK to the Mac desktop"])\n'
        'say("Here are the four steps.")')
STEP1 = 'step(1, 4)\nsay("First, install an APK extractor on your phone.")\nwait_for_user("Install it")'
STOCK = "lost my train of thought"


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


@pytest.fixture
def no_fallback(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("the fallback label was asked")
    monkeypatch.setattr(router_fallback, "_light_model", boom)


def _said(r) -> str:
    return " ".join(str(e.get("text") or e.get("message") or "") for e in r.events
                    if e.get("type") in ("line", "notice", "error"))


def _show_plan(replay):
    snap = replay.fixture("finder")
    first = replay.run(snap, "how do I copy an app from my android phone to my mac", PLAN)
    assert first.trace["profile"] == "guide" and session.STATE.guide is not None
    assert session.STATE.guide.current == 0 and len(session.STATE.guide.plan) == 4
    return snap, first


@pytest.mark.parametrize("words", ["Guide me through it", "walk me through it", "start"])
def test_a_shown_plan_starts_at_step_1_by_rule(replay, no_fallback, words):
    snap, first = _show_plan(replay)
    r = replay.run(snap, words, STEP1)
    assert r.trace["router"]["rule"] == "words:start_plan", r.trace["router"]
    assert r.trace["path"] == "guide" and r.trace["task_id"] == first.trace["task_id"]
    assert [e["n"] for e in r.of("step")] == [1] and session.STATE.guide.current == 1
    assert "step 1" in r.prompt.lower() and "Install an APK extractor" in r.prompt


def test_a_plan_with_its_line_dropped_says_the_plan_not_the_stock_line(replay):
    snap = replay.fixture("finder")
    r = replay.run(snap, "how do I copy an app from my android phone to my mac",
                   PLAN.replace('say("Here are the four steps.")', 'say("Here are the four steps.'))  # unparsable
    assert r.trace["dropped_lines"] == 1
    said = _said(r)
    assert STOCK not in said and "4 steps" in said, said
    plan = r.first("plan")
    assert plan is not None and plan.get("current") == 0  # the panel shows the plan, not "1 of 4"


def _boom(exc):
    def reply(_prompt):
        raise exc
    return reply


def test_each_failure_cause_has_its_own_line_and_none_is_the_stock_line(replay, no_fallback):
    lines = {}
    snap = replay.fixture("finder")
    r = replay.run(snap, "how do I copy an app from my android phone to my mac",
                   _boom(RuntimeError("oculiz_ai error: 503 Oculiz AI is at capacity, busy")))
    lines["busy"] = _said(r)
    r = replay.run(snap, "how do I copy an app from my android phone to my mac",
                   _boom(brain.ModelTimeout("oculiz_ai took too long to answer.", first_token=True)))
    lines["timeout"] = _said(r)
    r = replay.run(snap, "how do I copy an app from my android phone to my mac", 'say("Open the Finder and th')
    lines["unreadable"] = _said(r)
    session.STATE.guide = None
    r = replay.run(snap, "guide me through it", 'say("never asked")')
    lines["no_plan"] = _said(r)
    assert not r.calls  # no model call for a plan that isn't there
    assert all(lines.values()) and len(set(lines.values())) == 4, lines
    assert not any(STOCK in v for v in lines.values()), lines
    assert session.FAIL_LINES["timeout"] in lines["timeout"] and session.FAIL_LINES["no_plan"] in lines["no_plan"]
    assert session.FAIL_LINES["unreadable"] in lines["unreadable"]


@pytest.mark.parametrize("cause", ["timeout", "unreadable"])
def test_after_a_failed_start_the_panel_and_the_reply_agree(replay, no_fallback, cause):
    snap, first = _show_plan(replay)
    reply = (_boom(brain.ModelTimeout("oculiz_ai took too long to answer.", first_token=True))
             if cause == "timeout" else 'step(1, 4\nsay("First, install an APK extr')
    r = replay.run(snap, "guide me through it", reply)
    said = _said(r)
    assert STOCK not in said and "plan" in said.lower() and "start" in said.lower(), said
    assert not r.of("step") and session.STATE.guide is not None and session.STATE.guide.current == 0
    plans = r.of("plan")
    assert plans and plans[-1].get("current") == 0 and len(plans[-1]["steps"]) == 4  # the panel: the plan, not started
