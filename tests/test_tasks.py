"""The task record (phase 3, step a): entries are added and never edited,
carry where their content came from (source) and who wrote it (by); only
the lead edits the steps."""

from __future__ import annotations

import dataclasses
import json

import pytest

from backend.companion import tasks
from backend.companion.tasks import Approval, Entry, Scope, ScopeRule, TaskRecord


def test_an_entry_cannot_be_edited():
    t = TaskRecord("switch to dark mode", "guide")
    e = t.add(Entry("finding", "Appearance is in the sidebar", "screen", "guide"))
    with pytest.raises(dataclasses.FrozenInstanceError):
        e.text = "something else"
    with pytest.raises(TypeError):
        e.ref["x"] = 1
    with pytest.raises(AttributeError):
        t.entries.append(e)  # a tuple: the only way in is add()
    assert t.entries == (e,)


def test_entry_text_is_cut_to_300():
    e = Entry("note", "x" * 1000, "user", "guide")
    assert len(e.text) == tasks.TEXT_MAX == 300


@pytest.mark.parametrize("source", ["", None, "guide", "look"])
def test_source_is_required_and_is_never_a_profile(source):
    with pytest.raises(ValueError):
        Entry("note", "hi", source, "guide")


def test_by_is_required():
    with pytest.raises(ValueError):
        Entry("note", "hi", "user", "")


def test_only_the_lead_edits_steps():
    t = TaskRecord("switch to dark mode", "guide")
    t.set_steps(["Open Settings", "Click Appearance", "Click Dark"], by="guide")
    t.set_current(2, by="guide")
    assert [s.status for s in t.steps] == ["done", "active", "pending"] and t.current == 2
    with pytest.raises(PermissionError):
        t.set_current(3, by="look")
    with pytest.raises(PermissionError):
        t.set_steps([], by="query")
    t.steps[0].status = "skipped"  # a copy: the record is unchanged
    assert t.steps[0].status == "done"


def test_a_combined_entry_takes_the_least_trusted_source():
    a = Entry("finding", "the user wants dark mode", "user", "guide")
    b = Entry("finding", "I think it's under Appearance", "model", "guide")
    c = Entry("finding", "the page says: click Dark", "web", "look")
    assert Entry.combined("finding", "ab", "guide", [a, b]).source == "model"
    assert Entry.combined("finding", "abc", "guide", [a, b, c]).source == "web"
    assert tasks.least_trusted("user", "screen", "file") == "screen"


def test_look_adding_a_web_finding_keeps_by_and_source_through_the_dict():
    t = TaskRecord("what does this page say", "look")
    t.add(Entry("finding", "The page lists three plans", "web", "look", ref={"host": "example.com"}))
    back = TaskRecord.from_dict(json.loads(json.dumps(t.to_dict())))
    e = back.entries[0]
    assert (e.kind, e.source, e.by, e.ref["host"]) == ("finding", "web", "look", "example.com")


def test_scope_is_empty_and_typed_and_round_trips():
    t = TaskRecord("send the report to Alex", "guide")
    assert t.scope == Scope() and t.scope.rules == ()
    assert t.set_scope(Scope((ScopeRule("send", "mail to Alex"),), set_at=5.0))
    back = TaskRecord.from_dict(json.loads(json.dumps(t.to_dict())))
    assert back.scope == t.scope


def test_an_approval_is_a_record():
    t = TaskRecord("fill in the form", "guide")
    t.approve(Approval("click", "Submit", "screen", at=12.0))
    back = TaskRecord.from_dict(json.loads(json.dumps(t.to_dict())))
    assert back.approvals == (Approval("click", "Submit", "screen", 12.0),)
    with pytest.raises(ValueError):
        Approval("click", "Submit", "guide")  # a source, not a profile


def test_ending_a_task():
    t = TaskRecord("x", "guide")
    t.set_steps(["a", "b"], by="guide")
    t.set_current(2, by="guide")
    t.end("done", "guide_done")
    assert t.state == "done" and t.end_reason == "guide_done" and [s.status for s in t.steps] == ["done", "done"]
    t.end("cancelled")  # already ended: unchanged
    assert t.state == "done"
    with pytest.raises(ValueError):
        TaskRecord("y", "query").end("active")
