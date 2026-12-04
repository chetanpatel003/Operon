"""The context builder (K1) and the control under the cursor (F13), on the
recorded fixtures. Offline; the data dir is isolated by the Replay fixture."""

from __future__ import annotations

import pytest

from backend.companion import prompt
from companion_replay import Replay, controls_in_prompt


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)  # isolates the data dir before anything runs


def test_dialog_marks_cancel_as_under_the_cursor(replay):
    """F13: the pointer is on Cancel; the prompt lists Cancel first and labels it."""
    snap = replay.fixture("dialog")
    r = replay.run(snap, "what does this button do", 'say("ok")')
    listed = controls_in_prompt(r.prompt)
    assert listed and listed[0]["name"].lower() == "cancel"
    first = next(line for line in r.prompt.splitlines() if line.startswith("["))
    assert prompt.UNDER_POINTER in first
    assert 'It is on [' in r.prompt and '"Cancel"' in r.prompt


@pytest.mark.parametrize("name,question", [
    ("finder", "how do I make a new folder here"),
    ("browser-form", "walk me through filling in this form"),
    ("system-settings", "walk me through switching to dark mode"),
    ("spreadsheet", "how do I add a chart to this spreadsheet"),
    ("dialog", "what does this button do"),
])
def test_trace_records_each_section_and_stays_under_the_ceiling(replay, name, question):
    r = replay.run(replay.fixture(name), question, 'say("ok")')
    ctx = r.trace["context"]
    for section in ("system", "task", "turns", "screen", "image", "data", "total", "ceiling"):
        assert section in ctx, section
    assert ctx["image"] > 0 and ctx["total"] <= ctx["ceiling"]
