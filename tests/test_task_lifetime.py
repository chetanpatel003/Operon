"""Phase 3, step (b): a task's lifetime and its summary. One active task;
it ends on done, cancel or 15 minutes idle, and leaves a one-line summary
(the last 3 are kept) that the next request's router and context carry.
Offline; the Replay isolates data."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.companion import router, session, tasks
from backend.companion import guide_find
from companion_replay import Replay

GOAL = "walk me through switching to dark mode"


class Clock:
    def __init__(self, t: float = 1_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


# -- the store, on a fake clock --------------------------------------------------------------
def test_task_expires_after_15_min_idle():
    clock = Clock()
    store = tasks.Store(clock)
    t = store.start("what's the weather", "query")
    clock.t += tasks.IDLE_EXPIRE_S - 1
    assert not store.tick() and store.active is t
    store.touch()
    clock.t += tasks.IDLE_EXPIRE_S + 1
    assert store.tick() and store.active is None
    assert t.state == "expired" and t.end_reason == "idle"
    assert store.recent == ['Query: "what\'s the weather" (expired: idle)']


def test_a_fourth_summary_drops_the_oldest():
    store = tasks.Store(Clock())
    for i in range(4):
        store.end(store.start(f"question {i}", "query"), "done", "answered")
    assert store.recent == [f'Query: "question {i}" (done: answered)' for i in (1, 2, 3)]


def test_one_active_task_a_new_one_sets_the_old_aside():
    # F105: the old task is paused, not cancelled: it can be gone back to while under 15 minutes idle.
    store = tasks.Store(Clock())
    a = store.start("first", "look")
    b = store.start("second", "query")
    assert store.active is b and a.state == "paused" and store.others == [a]
    assert store.resume(a) is a and store.active is a and b.state == "paused" and store.others == [b]


def test_a_cancelled_task_takes_its_pending_questions_with_it():
    store = tasks.Store(Clock())
    a = store.start("first", "guide")
    store.ask("new_task", "run youtube")
    store.end(a, "cancelled", "stopped")
    assert store.take("new_task") == ""
    b = store.start("second", "look")
    store.ask("guide", "can I make folders here?")
    store.end(b, "done", "answered")  # done keeps it: Look's offer outlives its answer (F16)
    assert store.take("guide") == "can I make folders here?"


def test_a_walkthrough_summary_has_its_app_and_steps():
    t = tasks.TaskRecord(GOAL, "guide", app="System Settings")
    t.set_steps(["Open Appearance", "Pick Dark"], by="guide")
    t.set_current(2, by="guide")
    t.end("done", "guide_done")
    assert tasks.summary(t) == f'Guide: "{GOAL}" in System Settings, 2/2 steps (done: guide done)'


# -- end to end ------------------------------------------------------------------------------
def test_three_recent_tasks_stay_resumable_and_older_ones_leave_a_summary(replay, monkeypatch):
    seen = []
    real = router.route
    monkeypatch.setattr(router, "route", lambda req: seen.append(req) or real(req))
    topics = ["what is the capital of peru", "how tall is everest", "who wrote hamlet", "when did rome fall",
              "how far away is jupiter"]
    for i, q in enumerate(topics):
        r = replay.run(None, q, f'say("{i}.")')
        assert r.calls and r.trace["profile"] == "query" and r.trace["resolver"]["decision"] == "new"
    # F105: an answer doesn't end its task; a new one sets it aside, and the 3 most recent stay resumable.
    store = session.STATE.tasks
    assert store.active.goal == topics[-1] and [t.goal for t in store.others] == topics[1:4]
    assert [s for s in store.recent] == [f'Query: "{topics[0]}" (expired: set aside)']
    assert seen[-1].recent_tasks == ()  # routing came before the fifth task pushed the first out


def _walkthrough(replay, snap):
    replay.run(snap, GOAL, "\n".join(['plan(["Open Appearance", "Pick Dark"])', "step(1, 2)",
                                      'say("Open Appearance.")']))
    g = session.STATE.guide
    assert g is not None and session.STATE.tasks.active is g.rec and g.rec.lead == "guide" and g.rec.goal == GOAL
    return g.rec


def test_yes_to_stop_that_cancels_the_task_and_starts_a_new_one(replay):
    snap = replay.fixture("system-settings")
    old = _walkthrough(replay, snap)
    asked = replay.run(snap, "run youtube", 'say("never asked")')
    assert asked.trace["router"]["rule"] == "ask:new_task" and session.STATE.tasks.active is old
    yes = replay.run(snap, "yes", 'say("Opening YouTube.")')
    assert yes.first("guide_end")["reason"] == "new_task"
    assert old.state == "cancelled" and old.end_reason == "new_task"
    new = [s for s in session.STATE.tasks.recent if s.startswith(f'{old.lead.title()}: "{GOAL}"')]
    assert new and new[0].endswith("(cancelled: new task)")
    # X is its own task, in the front app (F38), still open (F105)
    assert session.STATE.tasks.active.goal == "run youtube" and session.STATE.tasks.active.app == "System Settings"


def test_an_aside_is_an_entry_on_the_walkthroughs_task(replay):
    snap = replay.fixture("system-settings")
    rec = _walkthrough(replay, snap)
    r = replay.run(snap, "what does this toggle do?", 'say("It switches the theme.")')
    assert r.trace["path"] == "guide_aside" and session.STATE.guide is not None
    note = rec.entries[-1]
    assert (note.kind, note.text, note.source, note.by) == ("note", "what does this toggle do?", "user", "guide")
    assert session.STATE.tasks.active is rec and rec.state == "active"


def test_a_finished_walkthrough_leaves_its_summary(replay, monkeypatch):
    # The model, not the plan-step name match (phase 6 b), answers the next turn here.
    monkeypatch.setattr(guide_find, "PLAN_STEP_MATCH", False)
    snap = replay.fixture("system-settings")
    rec = _walkthrough(replay, snap)
    replay.run(snap, None, 'say("That was the last step.")\ndone()', continue_guide=True)
    assert session.STATE.guide is None and rec.state == "done" and rec.end_reason == "guide_done"
    assert session.STATE.tasks.recent[-1].startswith(f'Guide: "{GOAL}"')
    assert session.STATE.tasks.recent[-1].endswith("(done: guide done)")


def test_stop_with_end_guide_cancels_the_walkthroughs_task(replay):
    snap = replay.fixture("system-settings")
    rec = _walkthrough(replay, snap)
    from backend.main import app

    assert TestClient(app).post("/api/companion/stop", json={"end_guide": True}).json()["ok"]
    assert session.STATE.guide is None and rec.state == "cancelled" and rec.end_reason == "stopped"


def test_open_site_is_a_one_turn_task(replay, monkeypatch):
    monkeypatch.setattr(session.CompanionHost, "open_url", lambda self, url: None)
    snap = replay.fixture("system-settings")
    rec = _walkthrough(replay, snap)
    asked = replay.run(snap, "open youtube", 'say("never asked")')
    # During a walkthrough F26 asks first; on its own the shortcut is its own finished task.
    assert asked.trace["router"]["rule"] == "ask:new_task" and session.STATE.tasks.active is rec
    replay.run(snap, "no", 'step(1, 2)\nsay("Open Appearance.")')
    assert session.STATE.tasks.active is rec and not rec.entries  # "no" answers; it isn't an aside
    session.STATE.end_guide("done", "guide_done")
    r = replay.run(snap, "open youtube", 'say("never asked")')
    # Phase 8 (F79): opening a site is a Files task now ("open it again" follows it).
    assert r.trace["path"] == "files" and r.trace["router"]["rule"] == "words:open_site"
    assert session.STATE.tasks.active.lead == "files" and session.STATE.tasks.files_recent


@pytest.mark.usefixtures("skills_on")
def test_teach_stays_task_free(replay):
    before = list(session.STATE.tasks.recent)
    r = replay.run(None, "watch me do this", 'say("never asked")')
    assert r.trace["router"]["rule"] == "shortcut:teach" and not r.calls
    assert session.STATE.tasks.active is None and session.STATE.tasks.recent == before


# -- step (c): the scattered state lives on the task -----------------------------------------
def test_pending_expiry_rules_are_unchanged():
    clock = Clock()
    store = tasks.Store(clock)
    store.ask("look", "what's this?")
    clock.t += 3600
    assert store.take("look") == "what's this?" and store.take("look") == ""  # next turn only, no time limit
    store.ask("guide", "can I make folders here?")
    clock.t += router.rules.LOOK_FOLLOW_UP_S
    assert store.take("guide", max_age_s=router.rules.LOOK_FOLLOW_UP_S) == ""  # 120 s at most, as before
    store.ask("guide", "again")
    clock.t += router.rules.LOOK_FOLLOW_UP_S - 1
    assert store.take("guide", max_age_s=router.rules.LOOK_FOLLOW_UP_S) == "again"


def test_the_walkthroughs_plan_and_step_live_on_its_task(replay):
    snap = replay.fixture("system-settings")
    rec = _walkthrough(replay, snap)
    g = session.STATE.guide
    assert [s.text for s in rec.steps] == g.plan == ["Open Appearance", "Pick Dark"] and rec.current == g.current == 1
    assert {"target", "target_fp", "app", "repeats", "skill", "touched_at"} <= set(vars(g)) and "plan" not in vars(g)
    assert all(m.get("task") == rec.id for m in session.STATE.history[-2:])  # each turn carries its task id


def test_pending_new_task_belongs_to_the_walkthroughs_task(replay):
    snap = replay.fixture("system-settings")
    old = _walkthrough(replay, snap)
    replay.run(snap, "run youtube", 'say("never asked")')
    assert session.STATE.tasks.peek("new_task").task_id == old.id
