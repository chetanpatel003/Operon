"""F76 (phase 7.4): a Guide plan's last step that closes or quits the app or window
is dropped unless the request asked for it; and a step that opens a menu goes on to
the item it names (dl-save-desktop's "Choose Desktop from the Where menu"). Offline:
the saved replies of the live p73 run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import guide_eval as ge
from backend.companion.guide_find import drop_closing_step, is_closing_step
from eval.world import load_tasks

REPLIES = Path(__file__).resolve().parent / "eval" / "replies" / "live-oculiz-flash-lite-p73"
WORDS = {t["id"]: t["words"] for t in load_tasks()}


def saved_plan(task_id: str) -> list[str]:
    text = json.loads((REPLIES / f"{task_id}.json").read_text(encoding="utf-8"))["calls"][0]["text"]
    line = next(x for x in text.splitlines() if x.startswith("plan("))
    return json.loads(line[len("plan("):-1])


@pytest.mark.parametrize("task_id", ["ss-purple", "dl-discard", "dl-save-desktop"])
def test_the_saved_plans_now_end_at_the_goal(task_id):
    plan = drop_closing_step(saved_plan(task_id), WORDS[task_id])
    assert plan and not is_closing_step(plan[-1]), plan
    assert len(plan) == {"ss-purple": 1, "dl-discard": 1, "dl-save-desktop": 3}[task_id]


@pytest.mark.parametrize("task_id", ["ss-purple", "dl-discard", "dl-save-desktop"])
def test_replaying_them_rings_no_wrong_control(task_id):
    """The live run rang System Settings / TextEdit (the close step) and Save before Desktop
    (the Where menu): now every target is a step of the task. The run stops where the live
    replies end (a reply the old run never needed)."""
    [r] = ge.run_tasks("replay", [task_id], replies="live-oculiz-flash-lite-p73")
    assert r.targets and all(t["ok"] for t in r.targets), r.targets
    if task_id == "dl-save-desktop":
        assert [t["as"] for t in r.targets] == ["optional", "step", "step", "step"]


@pytest.mark.parametrize("request_,plan,kept", [
    ("close TextEdit without saving", ["Click Delete", "Close TextEdit"], 2),
    ("quit TextEdit", ["Click Delete", "Quit TextEdit"], 2),
    ("how do I close this window", ["Click Save", "Press ⌘W"], 2),
    ("how do I close the app", ["Click Delete", "Quit TextEdit"], 2),
    ("how do I close it and throw away my changes", ["Click Delete", "Close TextEdit"], 1),
    ("save it", ["Click Save", "Click the red button to close the window"], 1),
    ("turn on dark mode", ["Click Dark", "Click Save to close the dialog"], 2),  # Save is the step
    ("close TextEdit", ["Quit TextEdit"], 1),  # a one-step plan stays
    ("turn on dark mode", ["Close System Settings"], 1),
])
def test_a_close_step_stays_only_when_asked_for(request_, plan, kept):
    assert len(drop_closing_step(plan, request_)) == kept
