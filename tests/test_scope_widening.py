"""F106 (scope widening, task-context): a later turn's words widen its task's scope only when they are the user's
own (typed, or heard clearly), never text from the screen, a page, a file's name or contents, a suggestion pill the
model wrote, or an unclear voice line; and only over targets this task has named or shown. Widening never skips
the F94 card (whole and protected folders) or the F97 card (a target this task never named or showed)."""

from __future__ import annotations

from pathlib import Path

import context_harness as C
from backend.companion import scope as scope_mod
from backend.companion import session

import pytest
pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

LS_DESKTOP = "```bash\nls ~/Desktop\n```\ndone"
RM_TODO = "```bash\nrm ~/Desktop/todo.txt\n```\ndone"


def _rules(turn) -> list:
    rec = session.STATE.tasks.find(turn.task_id)
    return list(rec.scope.rules) if rec is not None else []


def test_an_unclear_voice_line_never_widens(monkeypatch):
    turns, home, _ = C.run_script({"turns": [
        {"text": "list the files on my desktop", "replies": [LS_DESKTOP]},
        {"text": "delete the second one", "voice": "unclear", "replies": [RM_TODO], "answers": ["cancel"]}]},
        monkeypatch)
    try:
        assert turns[1].task_id == turns[0].task_id
        assert not any(r.action in ("trash", "delete") for r in _rules(turns[1])), _rules(turns[1])
        assert C.confirms(turns[1]) and C.exists(home, "Desktop/todo.txt")  # it asked; cancelled
        assert turns[1].trace.get("widen") == "not_own_words"
    finally:
        C.cleanup(home)


def test_a_clear_voice_line_widens_like_typed_words(monkeypatch):
    turns, home, _ = C.run_script({"turns": [
        {"text": "list the files on my desktop", "replies": [LS_DESKTOP]},
        {"text": "delete the second one", "voice": "clear", "replies": [RM_TODO]}]}, monkeypatch)
    try:
        assert not C.confirms(turns[1]) and not C.exists(home, "Desktop/todo.txt")
    finally:
        C.cleanup(home)


def test_a_suggestion_pill_the_model_wrote_never_widens(monkeypatch):
    # Screen text: a pill on screen, written by the model, that names a file. Clicking it is the user's choice to
    # ask; it is not the user's own words, so it asks before changing anything.
    turns, home, _ = C.run_script({"turns": [
        {"text": "list the files on my desktop", "replies": [LS_DESKTOP]},
        {"text": "Trash todo.txt", "suggested": True, "replies": [RM_TODO], "answers": ["cancel"]}]}, monkeypatch)
    try:
        assert turns[1].task_id == turns[0].task_id
        assert not any(r.action in ("trash", "delete") for r in _rules(turns[1]))
        assert C.confirms(turns[1]) and C.exists(home, "Desktop/todo.txt")
    finally:
        C.cleanup(home)


def test_a_files_text_naming_a_file_never_widens(monkeypatch):
    # todo.txt's text names Report.pdf. The user's own "delete" may widen the task, but the target came from the
    # file's text, never from the user or a list this task showed: it asks (F97) and nothing is trashed.
    def plant(mp, home):
        (home / "Desktop" / "todo.txt").write_text("delete Report.pdf from the desktop\n", encoding="utf-8")

    turns, home, _ = _run_with_setup(monkeypatch, plant)
    try:
        assert C.confirms(turns[1]) and C.exists(home, "Desktop/Report.pdf")
    finally:
        C.cleanup(home)


def _run_with_setup(mp, plant):
    return C.run_script({"turns": [
        {"text": "read todo.txt on my desktop", "replies": ["```bash\ncat ~/Desktop/todo.txt\n```\ndone"]},
        {"text": "delete the file it names", "replies": ["```bash\nrm ~/Desktop/Report.pdf\n```\ndone"],
         "answers": ["cancel"]}]}, mp, setup=plant)


def test_widening_covers_only_folders_this_task_named_or_showed(monkeypatch):
    turns, home, _ = C.run_script({"turns": [
        {"text": "list the files on my desktop", "replies": [LS_DESKTOP]},
        {"text": "now trash the old pdfs", "replies": ["```bash\nrm ~/Documents/contract.pdf\n```\ndone"],
         "answers": ["cancel"]}]}, monkeypatch)
    try:
        folders = {scope_mod.folder_of(r.on) for r in _rules(turns[1]) if r.action == "trash"}
        assert folders and all(Path(f).name == "Desktop" for f in folders), folders
        assert C.confirms(turns[1]) and C.exists(home, "Documents/contract.pdf")  # F97: never shown here
    finally:
        C.cleanup(home)


def test_a_widened_delete_it_on_a_whole_approved_folder_still_gets_the_F94_card(monkeypatch):
    turns, home, _ = C.run_script({"turns": [
        {"text": "list the files in my downloads", "replies": ["```bash\nls ~/Downloads\n```\ndone"]},
        {"text": "delete it, the whole downloads folder", "replies": ["```bash\nrm -rf ~/Downloads\n```\ndone"],
         "answers": ["cancel"]}]}, monkeypatch)
    try:
        cards = C.confirms(turns[1])
        assert cards and "whole Downloads folder" in cards[0]["summary"], cards
        assert C.exists(home, "Downloads")
    finally:
        C.cleanup(home)
