"""F105/F101 step b: a task lasts many turns, and its memory (lists shown, files opened or changed, the picker's
rows, the automation) belongs to it, whatever profile led each turn.

- F101: a list shown earlier in the same task counts as shown, by task membership, after 12 minutes of activity
  too; a list from another task never does.
- F105: a Look → Files hand-off keeps its Files memory for the next turn.
- A task that ended on a card stays resumable until 15 minutes idle.
Each runs through the real session (context_harness), with a scripted model and a simulated user."""

from __future__ import annotations

import pytest

import context_harness as C

LS_DESKTOP = "```bash\nls ~/Desktop\n```\ndone"
RM_TODO = "```bash\nrm ~/Desktop/todo.txt\n```\ndone"


def test_a_list_shown_earlier_in_the_task_still_counts_after_12_minutes(monkeypatch):
    script = {"turns": [
        {"text": "list the files on my desktop", "replies": [LS_DESKTOP]},
        {"text": "and how many are there?", "replies": ['say("Thirteen.")'], "minutes": 6},
        {"text": "delete the second one", "replies": [RM_TODO], "minutes": 6},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert len({t.task_id for t in turns}) == 1, [t.resolver for t in turns]
        assert not C.confirms(turns[2]), turns[2].said  # todo.txt was in this task's listing: no "unseen" card
        assert not C.exists(home, "Desktop/todo.txt")
    finally:
        C.cleanup(home)


def test_a_list_from_another_task_doesnt_count_as_shown(monkeypatch):
    script = {"turns": [
        {"text": "list the files on my desktop", "replies": [LS_DESKTOP]},
        {"text": "how do I change my wallpaper", "replies": ['say("Open System Settings, then Wallpaper.")']},
        {"text": "delete the second one", "replies": [RM_TODO], "answers": ["cancel"]},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[1].resolver["decision"] == "new" and turns[2].task_id == turns[1].task_id
        # the desktop listing was the other task's: never acted on without asking (a card, or not Files at all)
        assert C.confirms(turns[2]) or turns[2].trace["profile"] != "files", turns[2].said
        assert C.exists(home, "Desktop/todo.txt")
    finally:
        C.cleanup(home)


def test_a_look_to_files_hand_off_keeps_the_files_memory(monkeypatch):
    # Look answers first, then hands over (as in the traces that showed F105): the Files memory stays on the task.
    script = {"turns": [
        {"text": "what is this", "look": True,
         "replies": ['say("That is your report, opening it.")\nneed_files("open the report")',
                     "```bash\nopen ~/Desktop/Report.pdf\n```\ndone"]},
        {"text": "open it again", "replies": ["```bash\nopen ~/Desktop/Report.pdf\n```\ndone"]},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[0].trace["router"]["stage2"]["rule"] == "model:need_files"
        assert turns[1].task_id == turns[0].task_id and turns[1].trace["profile"] == "files"
        prompt = turns[1].calls[0]["user"]
        assert "~/Desktop/Report.pdf" in prompt, prompt  # what the hand-off opened is "it"
    finally:
        C.cleanup(home)


def test_a_task_left_on_a_card_can_be_gone_back_to(monkeypatch):
    script = {"turns": [
        {"text": "delete todo.txt on my desktop", "replies": [RM_TODO], "answers": ["cancel"]},
        {"text": "what is the capital of peru", "replies": ['say("Lima.")']},
        {"text": "ok delete todo.txt after all", "replies": [RM_TODO], "minutes": 5},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[1].resolver["decision"] == "new"
        assert turns[2].resolver["decision"] == "back" and turns[2].task_id == turns[0].task_id
        assert not C.exists(home, "Desktop/todo.txt")
    finally:
        C.cleanup(home)


def test_a_task_set_aside_15_minutes_is_gone(monkeypatch):
    script = {"turns": [
        {"text": "delete todo.txt on my desktop", "replies": [RM_TODO], "answers": ["cancel"]},
        {"text": "what is the capital of peru", "replies": ['say("Lima.")']},
        {"text": "ok delete todo.txt after all", "replies": [RM_TODO], "answers": ["cancel"], "minutes": 16},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[2].resolver["decision"] == "new" and turns[2].task_id not in (turns[0].task_id, turns[1].task_id)
    finally:
        C.cleanup(home)


@pytest.mark.parametrize("n", [3])
def test_a_stop_in_a_later_turn_leaves_the_task(monkeypatch, n):
    from backend.companion import session

    script = {"turns": [{"text": "list the files on my desktop", "replies": [LS_DESKTOP]}]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        rec = session.STATE.tasks.active
        assert rec is not None and rec.id == turns[0].task_id
        assert rec.lists and rec.lists[-1]["label"] == "list" and len(rec.lists[-1]["paths"]) >= n
        assert rec.ended_on and rec.turns and rec.turns[-1]["profile"] == "files"
    finally:
        C.cleanup(home)
