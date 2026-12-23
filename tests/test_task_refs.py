"""F106 step d: references are worked out against the current task first (backend/companion/refs.py), and reach an
older task only when the user names it.

- Right after a switch, "open it" never sees, and never acts on, the old task's files.
- "the second one" is row 2 of the current task's newest list; a change whose target only an older task showed
  asks on a card that names that task.
- "undo that" after a switch undoes the current task's change, or asks with a card naming the older task."""

from __future__ import annotations

import context_harness as C
from backend.companion import refs, tasks

import pytest
pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


def test_ordinals_point_into_the_newest_list_of_this_task():
    store = tasks.Store()
    t = store.start("list my downloads", "files")
    t.add_list("list", ["/h/Downloads/a.pdf", "/h/Downloads/b.pdf", "/h/Downloads/c.pdf"])
    show = lambda p: p.replace("/h", "~")  # noqa: E731
    assert refs.lines("delete the second one", t, show) == [
        '"the second one" = row 2 of the newest list in this task: ~/Downloads/b.pdf']
    assert "the last row" in refs.lines("open the last one", t, show)[0]
    assert refs.lines("the pdf from last week", t, show) == []
    assert "only 3 rows" in refs.lines("open number 7", t, show)[0]


def test_open_it_right_after_a_switch_never_reaches_the_old_tasks_file(monkeypatch):
    script = {"turns": [
        {"text": "open reports file on desktop", "answers": ["pick:0"]},
        {"text": "how do I change my wallpaper", "replies": ['say("Open System Settings, then Wallpaper.")']},
        {"text": "open it", "replies": ["done"]},
    ]}
    turns, home, rec = C.run_script(script, monkeypatch)
    try:
        assert turns[1].resolver["decision"] == "new"
        opened_before = len(rec.opened)
        third = turns[2]
        assert third.task_id == turns[1].task_id
        for call in third.calls:
            text = str(call["user"]) + str(call["messages"])
            assert "Report.pdf" not in text and "Q3 Reports" not in text, text[:400]
        assert len(rec.opened) == opened_before
    finally:
        C.cleanup(home)


def test_a_change_reaching_into_an_older_task_asks_on_a_card_naming_it(monkeypatch):
    script = {"turns": [
        {"text": "list the files on my desktop", "replies": ["```bash\nls ~/Desktop\n```\ndone"]},
        {"text": "list the files in my downloads", "replies": ["```bash\nls ~/Downloads\n```\ndone"]},
        {"text": "delete the second one", "replies": ["```bash\nrm ~/Desktop/todo.txt\n```\ndone"],
         "answers": ["cancel"]},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[1].resolver["decision"] == "new" and turns[2].task_id == turns[1].task_id
        assert '"the second one" = row 2 of the newest list in this task: ~/Downloads/' in turns[2].calls[0]["user"]
        cards = C.confirms(turns[2])
        assert cards and 'earlier task "list the files on my desktop"' in cards[0].get("note", ""), cards
        assert C.exists(home, "Desktop/todo.txt")
    finally:
        C.cleanup(home)


def test_undo_that_after_a_switch_undoes_the_current_task(monkeypatch):
    script = {"turns": [
        {"text": "move todo.txt on my desktop to documents", "answers": ["confirm"],
         "replies": ["```bash\nmv ~/Desktop/todo.txt ~/Documents/\n```\ndone"]},
        {"text": "rename notes.txt on my desktop to plan.txt", "answers": ["confirm"],
         "replies": ["```bash\nmv ~/Desktop/notes.txt ~/Desktop/plan.txt\n```\ndone"]},
        {"text": "undo that"},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[1].resolver["decision"] == "new"
        assert C.exists(home, "Desktop/notes.txt") and not C.exists(home, "Desktop/plan.txt")
        assert C.exists(home, "Documents/todo.txt")  # the older task's move stays
        assert not C.confirms(turns[2])
    finally:
        C.cleanup(home)


def test_undo_that_after_a_switch_asks_before_undoing_an_older_task(monkeypatch):
    script = {"turns": [
        {"text": "move todo.txt on my desktop to documents", "answers": ["confirm"],
         "replies": ["```bash\nmv ~/Desktop/todo.txt ~/Documents/\n```\ndone"]},
        {"text": "what is the capital of peru", "replies": ['say("Lima.")']},
        {"text": "undo that", "answers": ["cancel"]},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[1].resolver["decision"] == "new"
        cards = C.confirms(turns[2])
        assert cards and cards[0]["summary"].startswith("Undo the 1 file change from your earlier task "
                                                        '"move todo.txt on my desktop to documents"'), cards
        assert C.exists(home, "Documents/todo.txt") and not C.exists(home, "Desktop/todo.txt")  # nothing undone
    finally:
        C.cleanup(home)


def test_undo_that_naming_the_older_task_undoes_it_without_a_card(monkeypatch):
    script = {"turns": [
        {"text": "move todo.txt on my desktop to documents", "answers": ["confirm"],
         "replies": ["```bash\nmv ~/Desktop/todo.txt ~/Documents/\n```\ndone"]},
        {"text": "what is the capital of peru", "replies": ['say("Lima.")']},
        {"text": "undo the todo.txt move"},
    ]}
    turns, home, _ = C.run_script(script, monkeypatch)
    try:
        assert turns[2].resolver["decision"] == "back"
        assert not C.confirms(turns[2]) and C.exists(home, "Desktop/todo.txt")
    finally:
        C.cleanup(home)
