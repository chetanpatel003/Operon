"""F65: "click the field, then type" (target then wait_for_user in one
reply) keeps the target and its fingerprint, so "Do it for me" clicks the
field and the step check keeps watching it. A wait_for_user on its own
still clears a target left from an earlier turn. Offline, on the recorded
browser form with the bf-name reply saved from the live Flash-Lite run."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend.companion import session
from companion_replay import Replay, controls_in_prompt
from test_companion_act import Overlay

SAVED = Path(__file__).parent / "eval" / "replies" / "live-oculiz-flash-lite" / "bf-name.json"
WORDS = "walk me through putting my name, Sam Demo, in this form"


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def _bf_name(prompt: str) -> str:
    """The saved live reply, its #@0 pointed at Full name as numbered in this prompt."""
    text = json.loads(SAVED.read_text(encoding="utf-8"))["calls"][0]["text"]
    c = next(c for c in controls_in_prompt(prompt) if c["name"] == "Full name" and c["kind"] == "edit")
    return text.replace("#@0", f"#{c['id']}")


def test_the_bf_name_reply_keeps_its_target_through_wait_for_user(replay):
    snap = replay.fixture("browser-form")
    r = replay.run(snap, WORDS, _bf_name)
    assert [s["cmd"] for s in r.trace["steps"]][-2:] == ["target", "wait_for_user"]
    g = session.STATE.guide
    assert g is not None and g.target is not None
    assert g.target_fp and g.target_fp.get("name") == "Full name"
    assert g.step_check is not None  # the step check watches the field (F24)


def test_do_it_for_me_then_clicks_the_field(replay, monkeypatch):
    snap = replay.fixture("browser-form")
    replay.run(snap, WORDS, _bf_name)
    Overlay(monkeypatch, "ok")
    r = replay.run(snap, None, 'say("Now type your name.")\nwait_for_user("Type Sam Demo")',
                   continue_guide=True, do_it=True)
    find = next(s for s in r.trace["steps"] if s["cmd"] == "find")
    assert find["result"] == "found"
    click = next(s for s in r.trace["steps"] if s["cmd"] == "click")
    assert click["result"] == "ok"
    assert r.of("input")[0]["action"] == "click"
    assert find["args"]["score"] >= find["args"]["threshold"] and find["control"]["role"] == "edit"  # found again by the Full name field's fingerprint (C2)


def test_a_wait_for_user_alone_still_clears_an_earlier_target(replay, monkeypatch):
    from backend.companion import guide_find

    snap = replay.fixture("browser-form")
    replay.run(snap, WORDS, _bf_name)
    # The model answers this turn (not the local re-show of the same step).
    monkeypatch.setattr(guide_find, "same_step", lambda fp, controls: None)
    monkeypatch.setattr(guide_find, "local_step", lambda g, clicked, controls: None)
    replay.run(snap, None, 'step(2, 2)\nsay("Press Submit.")\nwait_for_user("Press Submit")', continue_guide=True,
               clicked={"on_target": True})
    g = session.STATE.guide
    assert g is not None and g.target is None and g.target_fp is None
