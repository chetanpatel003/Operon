"""The shared loop (loop.py): which turns run through run_loop, and what it
records. Offline; the Replay fixture isolates the data dir first."""

from __future__ import annotations

import pytest

from backend.companion import loop, profiles, prompt
from companion_replay import Replay


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


@pytest.fixture
def loops(monkeypatch):
    """Every run_loop call: the profile it ran."""
    ran: list[str] = []
    real = loop.run_loop

    async def spy(profile, turn, host):
        ran.append(profile.name)
        return await real(profile, turn, host)

    monkeypatch.setattr(loop, "run_loop", spy)
    return ran


def test_a_query_turn_runs_through_the_loop_as_query(replay, loops):
    r = replay.run(None, "who wrote Hamlet?", 'say("William Shakespeare.")')
    assert loops == ["query"]
    assert replay.captures == 0 and r.calls[0]["system"] == prompt.SYSTEM_BLIND == profiles.QUERY.instructions
    ctx = r.trace["context"]
    assert ctx["ceiling"] == 4096 and ctx["total"] <= 4096 and ctx["screen"] == 0 and ctx["image"] == 0


def test_need_screen_is_logged_as_router_stage_two(replay, loops):
    """The Query model says it needs the screen: no capture in this turn,
    the overlay is told to look and ask again, and the trace records the
    router's second stage."""
    r = replay.run(None, "can you sort these for me", 'need_screen("your spreadsheet")\nsay("never said")')
    assert loops == ["query"] and replay.captures == 0
    assert r.first("look_now") == {"type": "look_now", "question": "can you sort these for me"}
    assert not r.of("line")
    t = r.trace
    assert t["path"] == "look_now" and t["outcome"] == "look_now"
    assert t["router"]["stage2"] == {"profile": "look", "capture": True, "rule": "model:need_screen"}


def test_query_history_is_trimmed_to_its_cap(replay):
    """Long earlier answers don't push a Query over its 4,096 ceiling."""
    from backend.companion import session

    # F105: the turns are the task's own; long ones are cut, older ones summarised by code.
    rec = session.STATE.tasks.start("question 0", "query")
    for i in range(12):
        rec.add_turn(f"question {i} " * 60, f"a long answer {i} " * 120, "query")
    session.STATE.last_turn_at = __import__("time").time()
    r = replay.run(None, "and one more thing?", 'say("Sure.")')
    ctx = r.trace["context"]
    assert r.trace["task_id"] == rec.id
    assert ctx["turns"] <= profiles.QUERY.caps.turns and ctx["total"] <= 4096
    # follow-ups PR 1: turns by token budget, newest first (each one's words cut to 300 characters, what was said to
    # 200), not a count of 6; the latest earlier turn is always there
    msgs = r.calls[0]["messages"]
    assert len(msgs) >= 3 and len(msgs) % 2 == 1 and "question 11" in msgs[-3]["content"]
    assert r.calls[0]["messages"][-1]["content"].endswith("User: and one more thing?")


# -- step (c): Look ------------------------------------------------------------------
def test_a_screen_question_runs_through_the_loop_as_look(replay, loops):
    snap = replay.fixture("dialog")
    r = replay.run(snap, "what does this button do", 'say("It closes without saving.")')
    assert loops == ["look"] and replay.captures == 1
    assert r.calls[0]["system"] == profiles.LOOK.instructions and r.calls[0]["image"] is not None
    assert r.trace["profile"] == "look" and r.trace["context"]["image"] > 0


def test_present_mode_runs_as_look_with_its_own_prompt_and_never_draws(replay, loops, monkeypatch):
    from backend.companion import session

    monkeypatch.setattr(session, "_keep_present_shot", lambda shot, q: "")
    snap = replay.fixture("dialog")
    r = replay.run(snap, "what is this dialog asking", 'say("It asks whether to keep your changes.")\nring(10, 10, 20, 20)',
                   mode="present")
    assert loops == ["look"] and r.calls[0]["system"] == prompt.SYSTEM_PRESENT
    assert not r.marks() and r.trace["path"] == "present"


def test_a_failed_capture_ends_the_look_with_a_plain_error(replay, loops, monkeypatch):
    snap = replay.fixture("dialog")
    install = replay._install

    def install_then_fail_capture(snap_):
        install(snap_)
        monkeypatch.setattr(replay.platform, "capture", lambda mon: None)  # the screen can't be read

    monkeypatch.setattr(replay, "_install", install_then_fail_capture)
    r = replay.run(snap, "what does this button do", 'say("never said")')
    assert loops == ["look"] and not r.calls
    assert r.first("error")["message"].startswith("I couldn't see your screen")
    assert r.trace["outcome"] == "error"


# -- step (d): Guide ------------------------------------------------------------------
def test_a_walkthrough_and_its_click_waits_run_as_guide(replay, loops):
    """The first turn plans and waits for the user's click; the overlay's
    continue turn after the click runs as Guide again."""
    snap = replay.fixture("browser-form")
    first = replay.run(snap, "walk me through filling in this form",
                       'plan(["Type your email", "Press Send"])\nstep(1, 2)\nsay("Click the email box.")\n'
                       'wait_for_user("Type your email")')
    assert first.trace["profile"] == "guide" and first.first("wait_user")
    nxt = replay.run(snap, None, 'step(2, 2)\nsay("Now press Send.")\ndone()',
                     continue_guide=True, clicked={"on_target": True})
    assert loops == ["guide", "guide"] and replay.captures == 2
    assert nxt.trace["path"] == "guide_continue" and nxt.trace["profile"] == "guide"
    assert len(nxt.calls) == 1 and nxt.calls[0]["system"] == profiles.GUIDE.instructions


def _cancel_skill() -> dict:
    return {"id": "close-doc", "title": "Close without saving",
            "steps": [{"n": 1, "say": "Press Cancel", "action": "click", "value": "",
                       "target": {"name": "Cancel", "kind": "button"},
                       "window": {"process": "TextEdit", "title": "Untitled"}}]}


@pytest.mark.usefixtures("skills_on")
def test_a_replayed_skill_runs_as_guide_and_points_without_a_model(replay, loops, monkeypatch):
    from backend import skills as skills_mod

    monkeypatch.setattr(skills_mod, "find", lambda name: _cancel_skill())
    snap = replay.fixture("dialog")
    r = replay.run(snap, "run my close doc skill", 'say("never asked")')
    assert loops == ["guide"] and not r.calls  # pointed from the real controls, no model
    assert r.trace["path"] == "skill" and r.trace["profile"] == "guide"
    assert r.first("skill")["id"] == "close-doc"
    target = [m for m in r.marks() if m.get("kind") == "target" or m.get("type") == "target"]
    assert target, r.events


@pytest.mark.usefixtures("skills_on")
def test_a_finished_skill_says_done_without_looking(replay, loops, monkeypatch):
    from backend import skills as skills_mod
    from backend.companion import session

    monkeypatch.setattr(skills_mod, "find", lambda name: _cancel_skill())
    snap = replay.fixture("dialog")
    replay.run(snap, "run my close doc skill", 'say("never asked")')
    ran: list = []
    monkeypatch.setattr(skills_mod, "record_run", lambda *a: ran.append(a))
    before = replay.captures
    r = replay.run(snap, None, 'say("never asked")', continue_guide=True, clicked={"on_target": True})
    assert loops == ["guide", "guide"] and not r.calls and replay.captures == before
    assert any("All done" in (e.get("text") or "") for e in r.of("line")), r.events
    assert ran and ran[0][0] == "close-doc" and ran[0][2] is True  # recorded as completed
