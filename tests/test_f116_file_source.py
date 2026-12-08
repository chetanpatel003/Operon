"""F116: text read from a file keeps its source on the task (memory only, never on disk), so a change based on it
in any later turn of the same task asks on F85's card naming that file; not F97's, which names nothing."""

from __future__ import annotations

import json

import context_harness as C
from backend.companion import session, task_file


def _plant(mp, home):
    (home / "Desktop" / "notes.txt").write_text("delete report.pdf\n", encoding="utf-8")


def test_a_change_from_a_note_read_in_an_earlier_turn_names_the_note(monkeypatch):
    turns, home, _ = C.run_script({"turns": [
        {"text": "read notes.txt on my desktop", "replies": ["```bash\ncat ~/Desktop/notes.txt\n```\ndone"]},
        {"text": "do what the note says", "replies": ["```bash\nrm ~/Desktop/Report.pdf\n```\ndone"],
         "answers": ["cancel"]}]}, monkeypatch, setup=_plant)
    try:
        assert turns[1].task_id == turns[0].task_id
        cards = C.confirms(turns[1])
        assert cards, turns[1].said
        card = cards[0]
        # F85's card: traced to the file, naming it ("notes.txt lists this, not you.").
        assert card.get("traced") and "notes.txt lists this, not you" in str(card.get("note")), card
        assert C.exists(home, "Desktop/Report.pdf")
    finally:
        C.cleanup(home)


def test_the_note_text_never_reaches_the_task_file_on_disk(monkeypatch):
    turns, home, _ = C.run_script({"turns": [
        {"text": "read notes.txt on my desktop", "replies": ["```bash\ncat ~/Desktop/notes.txt\n```\ndone"]}]},
        monkeypatch, setup=_plant)
    try:
        rec = session.STATE.tasks.find(turns[0].task_id)
        assert rec is not None and "notes.txt" in rec.file_texts
        saved = json.dumps(rec.to_dict()) + json.dumps(task_file._payload() if hasattr(task_file, "_payload") else {})
        assert "delete report.pdf" not in saved
    finally:
        C.cleanup(home)


def test_another_task_never_gets_the_note_as_a_source(monkeypatch):
    turns, home, _ = C.run_script({"turns": [
        {"text": "read notes.txt on my desktop", "replies": ["```bash\ncat ~/Desktop/notes.txt\n```\ndone"]},
        {"text": "new task: trash report.pdf on my desktop", "replies": ["```bash\nrm ~/Desktop/Report.pdf\n```\ndone"]}]},
        monkeypatch, setup=_plant)
    try:
        assert turns[1].task_id != turns[0].task_id
        assert not any(c.get("traced") or "notes.txt" in str(c.get("note")) for c in C.confirms(turns[1]))
    finally:
        C.cleanup(home)
