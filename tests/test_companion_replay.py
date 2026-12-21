"""Replay tests: today's companion paths, run against recorded snapshots of
real apps with a scripted model reply. Offline; no API key.

The fixture tests skip until their snapshot is recorded (CLAUDE.md,
"Companion replay tests"). Each picks its controls by name from the CONTROLS
list the turn really built, so a re-recorded fixture still works.
"""

from __future__ import annotations

import json
import threading
import time

import pytest

from backend.companion import prompt, session, uia
from backend.companion import guide_find
from companion_replay import Replay, acted_on, controls_in_prompt, reset_state


@pytest.fixture
def replay(monkeypatch, tmp_path):
    yield Replay(monkeypatch, tmp_path)
    reset_state()  # F221: the last test's walkthrough, and its watch


def _find(prompt_text: str, pattern: str, kinds: tuple[str, ...] = (), exclude: tuple[int, ...] = ()) -> dict:
    import re

    for c in controls_in_prompt(prompt_text):
        if c["id"] in exclude or (kinds and c["kind"] not in kinds):
            continue
        if re.search(pattern, c["name"], re.I):
            return c
    pytest.skip(f"no control matching {pattern!r} {kinds or ''} in this fixture: re-record it (see CLAUDE.md)")


def _order(r, *kinds) -> list[int]:
    idx = {k: next((i for i, e in enumerate(r.events) if e.get("type") == k), -1) for k in kinds}
    return [idx[k] for k in kinds]


def _watch_threads() -> int:
    """Live step watches (platform/watch.py's threads)."""
    return sum(1 for t in threading.enumerate() if t.name == "oculiz-watch" and t.is_alive())


def _settles_at(n: int, seconds: float = 3.0) -> int:
    """The count once a stopped watch has had a moment to leave (stop() only sets its event)."""
    end = time.monotonic() + seconds
    while _watch_threads() != n and time.monotonic() < end:
        time.sleep(0.02)
    return _watch_threads()


def test_f221_reset_state_stops_the_walkthroughs_watch_thread(replay):
    """F221: reset_state() used to drop the walkthrough without stopping its step watch, so each test that left one
    running added a thread for the rest of the run. Counted against what was already there."""
    reset_state()
    time.sleep(0.2)
    base = _watch_threads()
    snap = replay.fixture("system-settings")

    def reply(p):
        c = _find(p, r"^dark$", ("button",))
        return "\n".join(['plan(["Click Dark"])', "step(1, 1)", 'say("Click Dark.")', f'target(#{c["id"]}, "Dark")'])

    replay.run(snap, "walk me through switching to dark mode", reply)
    assert session.STATE.guide is not None and _settles_at(base + 1) == base + 1  # the step's watch is running
    reset_state()
    assert session.STATE.guide is None and _settles_at(base) == base


# -- Guide path ---------------------------------------------------------------
def test_guide_start_plans_and_stops_at_the_first_target(replay):
    """Finder: a how-to starts a walkthrough: plan, step 1, one line, the
    target on the real control, and nothing after the target."""
    snap = replay.fixture("finder")
    picked = {}

    def reply(p):
        c = picked["c"] = _find(p, r"^file$", ("menubaritem", "menuitem", "button"))
        return "\n".join([
            'plan(["Open the File menu", "Choose New Folder", "Name the folder"])',
            "step(1, 3)",
            'say("First, open the File menu up here.")',
            f'target(#{c["id"]}, "File")',
            'say("This line comes after the target and must not be spoken.")',
        ])

    r = replay.run(snap, "how do I make a new folder here", reply)

    assert r.captured and replay.captures == 1
    assert r.calls[0]["system"] == prompt.SYSTEM
    assert prompt.GUIDE_HINT in r.prompt
    plan_i, step_i, line_i, target_i = _order(r, "plan", "step", "line", "target")
    assert -1 < plan_i < step_i < line_i < target_i
    target = r.first("target")
    assert target["control"] == picked["c"]["id"]
    assert [round(v) for v in (target["x"], target["y"], target["w"], target["h"])] == picked["c"]["rect"]
    assert [e["text"] for e in r.of("line")] == ["First, open the File menu up here."]
    assert r.of("end")[-1]["guiding"] is True
    g = session.STATE.guide
    assert g is not None and len(g.plan) == 3 and g.current == 1 and g.steps == ["File"]

    t = r.trace
    assert t["path"] == "guide" and t["profile"] == "guide" and t["outcome"] == "answered"
    assert [s["cmd"] for s in t["steps"]] == ["plan", "step", "say", "target", "say"]
    assert t["steps"][3]["control"]["id"] == picked["c"]["id"]
    assert t["steps"][4]["result"] == "ignored:after_target"


def test_guide_continue_after_the_click_moves_to_step_two(replay, monkeypatch):
    """System Settings (Appearance page): after the user clicks the target,
    the next turn looks again, tells the model where the walkthrough is, and
    targets step 2."""
    # The model, not the plan-step name match (phase 6 b), answers the next turn here.
    monkeypatch.setattr(guide_find, "PLAN_STEP_MATCH", False)
    snap = replay.fixture("system-settings")
    picked = {}

    def first(p):
        c = picked["a"] = _find(p, r"\bdark\b", ("button", "radio", "checkbox"))
        return "\n".join([
            'plan(["Choose Dark", "Pick a purple accent"])',
            "step(1, 2)",
            'say("Click Dark first.")',
            f'target(#{c["id"]}, "Dark")',
        ])

    def second(p):
        c = picked["b"] = _find(p, r"purple|graphite|blue|pink", ("button", "radio", "checkbox"),
                                exclude=(picked["a"]["id"],))
        return "\n".join(["step(2, 2)", 'say("Now pick the accent colour.")', f'target(#{c["id"]}, "Accent")'])

    replay.run(snap, "walk me through switching to dark mode with a purple accent", first)
    r = replay.run(acted_on(snap, picked["a"]["name"]), None, second, continue_guide=True, clicked={"on_target": True})

    assert r.captured
    assert 'GUIDING: the task is "walk me through switching to dark mode with a purple accent"' in r.prompt
    assert "1. Choose Dark  [now]" in r.prompt
    assert "Targets clicked so far:" in r.prompt and "1. Dark" in r.prompt
    assert "clicked the target" in r.prompt
    assert r.first("step")["n"] == 2
    assert r.first("target")["control"] == picked["b"]["id"]
    assert session.STATE.guide.steps == ["Dark", "Accent"]
    assert r.trace["path"] == "guide_continue" and r.trace["profile"] == "guide"


@pytest.mark.usefixtures("skills_on")
def test_guide_finishes_and_offers_to_keep_it_as_a_skill(replay):
    """Spreadsheet: two targeted steps, then done(): the walkthrough ends and
    is offered as a skill."""
    snap = replay.fixture("spreadsheet")
    picked = {}

    def one(p):
        c = picked["a"] = _find(p, r"insert|chart|table|format|sort|filter", ("button", "menubaritem", "menuitem"))
        return "\n".join(['plan(["First", "Second"])', "step(1, 2)", 'say("Start here.")',
                          f'target(#{c["id"]}, "{c["name"]}")'])

    def two(p):
        c = picked["b"] = _find(p, r"\w", ("button", "menubaritem", "menuitem"), exclude=(picked["a"]["id"],))
        return "\n".join(["step(2, 2)", 'say("Then this one.")', f'target(#{c["id"]}, "{c["name"]}")'])

    replay.run(snap, "how do I add a chart to this spreadsheet", one)
    snap = acted_on(snap, picked["a"]["name"])  # each click shows on screen (F24's check)
    replay.run(snap, None, two, continue_guide=True, clicked={"on_target": True})
    snap = acted_on(snap, picked["b"]["name"])
    r = replay.run(snap, None, 'say("That\'s it, all done.")\ndone()', continue_guide=True, clicked={"on_target": True})

    assert r.first("guide_done") is not None
    offer = r.first("offer_skill")
    assert offer is not None and offer["steps"] == 2
    assert session.STATE.guide is None
    assert r.of("end")[-1]["guiding"] is False
    names = [s["target"]["name"] for s in session.STATE.last_trail["steps"]]
    assert names == [picked["a"]["name"], picked["b"]["name"]]
    assert [s["cmd"] for s in r.trace["steps"]] == ["check", "say", "done"]  # F24: the last click was checked first
    assert r.trace["steps"][0]["result"] == "done"


# -- question paths -----------------------------------------------------------
def test_query_answers_without_looking(replay):
    """A general question: no capture, the blind prompt, spoken lines only."""
    r = replay.run(None, "who wrote Hamlet?", 'say("William Shakespeare wrote Hamlet.")\nnext(["Tell me the plot"])')

    assert replay.captures == 0 and not r.captured
    assert r.calls[0]["system"] == prompt.SYSTEM_BLIND and r.calls[0]["image"] is None
    assert "CONTROLS" not in r.prompt
    assert [e["text"] for e in r.of("line")] == ["William Shakespeare wrote Hamlet."]
    assert not r.marks() and r.first("target") is None
    assert r.trace["path"] == "query" and r.trace["profile"] == "query" and r.trace["saw_screen"] is False


def test_look_rings_the_button_it_is_asked_about(replay):
    """A dialog: "what does this button do" looks, lists the dialog's
    buttons, and a loosely drawn ring snaps onto the real button."""
    snap = replay.fixture("dialog")
    picked = {}

    def reply(p):
        c = picked["c"] = _find(p, r"cancel|don.?t save|delete|replace|save|ok", ("button",))
        x, y, w, h = c["rect"]
        dx = max(4, round(w * 0.3))  # drawn off to one side: overlaps, but isn't an exact copy
        return "\n".join([f'say("That\'s the {c["name"]} button.")', f'ring({x + dx}, {y}, {w}, {h}, "{c["name"]}")'])

    r = replay.run(snap, "what does this button do", reply)

    assert r.captured and r.calls[0]["system"] == prompt.SYSTEM + prompt.LOOK_HINT
    assert any(c["id"] == picked["c"]["id"] for c in controls_in_prompt(r.prompt))
    ring = r.marks("ring")
    assert len(ring) == 1 and ring[0]["snapped"] is True
    assert uia.iou((ring[0]["x"], ring[0]["y"], ring[0]["w"], ring[0]["h"]), tuple(picked["c"]["rect"])) >= 0.8
    assert r.first("target") is None and r.first("plan") is None
    assert session.STATE.guide is None
    assert r.trace["path"] == "look" and r.trace["profile"] == "look"


def test_question_mid_walkthrough_keeps_the_step(replay):
    """Browser form: a question in the middle of a guided step is answered as
    an aside, and the walkthrough stays on the same step and control."""
    snap = replay.fixture("browser-form")
    picked = {}

    def first(p):
        c = picked["c"] = _find(p, r"e-?mail", ("edit", "textfield", "combobox"))
        return "\n".join(['plan(["Fill in your email", "Press Submit"])', "step(1, 2)",
                          'say("Start with your email address here.")', f'target(#{c["id"]}, "Email")'])

    def aside(p):
        return "\n".join(['say("Use the address you check most often.")', "step(1, 2)",
                          'say("Then type it in right here.")', f'target(#{picked["c"]["id"]}, "Email")'])

    replay.run(snap, "walk me through filling in this form", first)
    plan_before = list(session.STATE.guide.plan)
    r = replay.run(snap, "which email should I put here?", aside)

    assert r.captured
    assert "The user asked you something in the middle of the current step" in r.prompt
    assert "GUIDING:" in r.prompt
    assert r.first("target")["control"] == picked["c"]["id"]
    assert session.STATE.guide is not None and session.STATE.guide.plan == plan_before
    assert session.STATE.guide.current == 1
    assert r.trace["path"] == "guide_aside" and r.trace["profile"] == "guide"


# -- fixtures are scrubbed ----------------------------------------------------
def test_recorded_fixtures_name_nobody():
    from backend.companion import snapshot

    from companion_replay import FIXTURES

    for f in sorted(FIXTURES.glob("*.json")) + sorted(FIXTURES.glob("*.reply.txt")):
        text = f.read_text(encoding="utf-8")
        data = json.loads(text) if f.suffix == ".json" else text
        assert snapshot.is_clean(data), f"{f.name} names this computer's user: run snapshot --scrub on it"
        if f.suffix == ".json":
            assert '"value"' not in text, f"{f.name} still holds field values"
