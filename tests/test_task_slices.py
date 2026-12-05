"""Phase 3, step (d): a profile is given a slice of its task (the goal, the
current step and only the entries it needs), and the context builder puts
what was read off a screen, page or file in as fenced data with its source.
Only the user's own entries go in as plain text. Offline."""

from __future__ import annotations

import re

import pytest

from backend.companion import context, profiles, prompt, session, tasks
from backend.companion.tasks import Entry, TaskRecord
from companion_replay import Replay

GOAL = "walk me through switching to dark mode"


def _fenced(text: str) -> str:
    """Everything inside the task section's DATA fence."""
    m = re.search(re.escape(prompt.DATA_FENCE_OPEN) + r"\n(.*?)\n" + re.escape(prompt.DATA_FENCE_CLOSE), text, re.S)
    return m.group(1) if m else ""


def _prompt(prof, rec: TaskRecord, ask: str) -> str:
    sl = tasks.slice(rec, prof.needs)
    built = context.build(prof, task=context.Task(goal=sl.goal, step=sl.step,
                                                  entries=[(e.source, e.text) for e in sl.entries]), ask=ask)
    return built.messages[-1]["content"]


def test_a_screen_entry_keeps_its_source_and_is_fenced():
    rec = TaskRecord(GOAL, "guide")
    rec.add(Entry("finding", "Appearance is the third item in the sidebar", "screen", "guide"))
    rec.add(Entry("note", "I want the darkest one", "user", "guide"))
    sl = tasks.slice(rec, profiles.GUIDE.needs)
    assert [(e.source, e.by) for e in sl.entries] == [("screen", "guide"), ("user", "guide")]
    text = _prompt(profiles.GUIDE, rec, "what next?")
    assert "[screen] Appearance is the third item in the sidebar" in _fenced(text)
    assert "I want the darkest one" in text and "I want the darkest one" not in _fenced(text)  # the user's: plain


def test_look_adding_a_web_finding_keeps_by_and_source_through_a_slice():
    rec = TaskRecord("what plans does this page offer", "look")
    rec.add(Entry("finding", "The page lists three plans: Free, Pro, Team", "web", "look"))
    e = tasks.slice(rec, profiles.LOOK.needs).entries[0]
    assert (e.by, e.source) == ("look", "web")
    assert "[web] The page lists three plans: Free, Pro, Team" in _fenced(_prompt(profiles.LOOK, rec, "which is cheapest?"))


def test_querys_slice_has_no_screen_entries():
    rec = TaskRecord("what does this error mean", "look")
    rec.add(Entry("finding", "The dialog says: disk full", "screen", "look"))
    rec.add(Entry("finding", "The log file says: disk full", "file", "look"))
    rec.add(Entry("note", "it's my work laptop", "user", "look"))
    sl = tasks.slice(rec, profiles.QUERY.needs)
    assert [e.source for e in sl.entries] == ["file", "user"]
    assert "dialog says" not in _prompt(profiles.QUERY, rec, "how do I fix it?")


def test_a_combined_entry_is_fenced_as_its_least_trusted_source():
    rec = TaskRecord("summarise this page", "look")
    a = Entry("note", "keep it short", "user", "look")
    b = Entry("finding", "the page is about pricing", "web", "look")
    rec.add(Entry.combined("finding", "a short summary of the pricing page", "look", [a, b]))
    assert "[web] a short summary of the pricing page" in _fenced(_prompt(profiles.LOOK, rec, "and?"))


def test_step_entries_and_the_current_step():
    rec = TaskRecord(GOAL, "guide")
    rec.set_steps(["Open Appearance", "Pick Dark"], by="guide")
    rec.set_current(2, by="guide")
    rec.add(tasks.step_entry({"action": "click", "target": {"name": "Appearance", "kind": "button"}}))
    sl = tasks.slice(rec, profiles.GUIDE.needs)
    assert sl.step == "Step 2 of 2: Pick Dark" and sl.entries == ()  # steps are in the plan already
    assert tasks.slice(rec, tasks.Needs(kinds=frozenset({"step"}))).entries[0].source == "screen"


def test_the_goal_survives_a_trim_at_the_cap():
    rec = TaskRecord("find the invoice from March and tell me the total", "look")
    for i in range(40):
        rec.add(Entry("finding", f"row {i}: " + "x" * 280, "screen", "look"))
    prof = profiles.LOOK
    sl = tasks.slice(rec, prof.needs)
    built = context.build(prof, task=context.Task(goal=sl.goal, entries=[(e.source, e.text) for e in sl.entries]),
                          ask="what's the total?")
    text = built.messages[-1]["content"]
    assert "task" in built.trimmed and built.sizes["task"] <= prof.caps.task
    assert "Task: find the invoice from March and tell me the total" in text  # the goal always stays
    assert text.count("[screen] row") < 40                                    # entries went first


def test_a_helper_gets_only_its_slice():
    rec = TaskRecord(GOAL, "guide")
    rec.add(Entry("finding", "Dark is the second tile", "screen", "guide"))
    sl = tasks.slice(rec, profiles.QUERY.needs)
    built = context.build(profiles.QUERY, task=context.Task(goal=sl.goal, entries=[(e.source, e.text) for e in sl.entries]),
                          ask="what is dark mode?", turns=[{"role": "user", "content": "earlier"}], helper=True)
    assert len(built.messages) == 1 and "Dark is the second tile" not in built.messages[0]["content"]


# -- through a real turn ---------------------------------------------------------------------
@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_a_screen_finding_reaches_the_next_walkthrough_turn_fenced(replay):
    snap = replay.fixture("system-settings")
    replay.run(snap, GOAL, "\n".join(['plan(["Open Appearance", "Pick Dark"])', "step(1, 2)", 'say("Open Appearance.")']))
    rec = session.STATE.guide.rec
    rec.add(Entry("finding", "The Dark tile is the second one", "screen", "guide"))
    r = replay.run(snap, "which one is dark?", 'say("The second tile.")')
    content = r.calls[0]["messages"][-1]["content"]
    assert "[screen] The Dark tile is the second one" in _fenced(content)
    assert content.count("which one is dark?") == 1  # the aside's own note isn't repeated
