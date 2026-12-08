"""F96: a file the user takes back from an automation stays: that automation skips it from then on. A new copy
with the same name is a new file and still moves."""

from __future__ import annotations

import pytest

import files_terminal_harness as H
from backend import testclock
from backend.agents import jobs
from backend.companion import grants
from backend.companion.terminal import did, files_auto
from test_p9_automations import FRIDAY, THURSDAY, make, put

WEEK = 7 * 86400


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    (h / "Downloads").mkdir(parents=True)
    monkeypatch.setattr(testclock, "now", lambda: THURSDAY)
    monkeypatch.setattr(jobs, "broadcast", lambda ev: None)
    grants.add_files(str(h / "Downloads"))
    return h


def undo_last():
    row = [r for r in did._load() if r["undo"] and not r["undone"]][-1]
    assert did.undo(row["id"])["ok"]


def test_an_undone_file_is_left_by_later_tidies(home):
    d = home / "Downloads"
    make(home, "every friday tidy my downloads")
    put(d, "keep.jpg")
    files_auto.tick(FRIDAY)
    undo_last()
    put(d, "fresh.jpg", age=-WEEK + 3600)
    files_auto.tick(FRIDAY + WEEK)
    files_auto.tick(FRIDAY + 2 * WEEK)
    assert (d / "keep.jpg").exists() and not (d / "Images" / "keep.jpg").exists()
    assert (d / "Images" / "fresh.jpg").exists()


def test_a_new_copy_with_the_same_name_still_moves(home):
    d = home / "Downloads"
    make(home, "every friday tidy my downloads")
    put(d, "photo.jpg")
    files_auto.tick(FRIDAY)
    undo_last()
    (d / "photo.jpg").unlink()
    put(d, "photo.jpg", age=120)  # downloaded again
    files_auto.tick(FRIDAY + WEEK)
    assert (d / "Images" / "photo.jpg").exists()


def test_it_is_remembered_per_automation(home, monkeypatch):
    d = home / "Downloads"
    make(home, "every friday tidy my downloads")
    put(d, "keep.jpg")
    files_auto.tick(FRIDAY)
    undo_last()
    monkeypatch.setattr(testclock, "now", lambda: FRIDAY + 3600)  # made later, due the next evening
    make(home, "every day tidy my downloads")  # a different automation has not been told to leave it
    files_auto.tick(FRIDAY + 86400)
    assert (d / "Images" / "keep.jpg").exists()


@pytest.mark.parametrize("dialect", ["bash", "powershell"])
def test_a_file_moved_through_review_then_undone_stays_too(monkeypatch, dialect):
    later = testclock.now() + 3600
    monkeypatch.setattr(testclock, "now", lambda: later)
    monkeypatch.setattr(jobs, "broadcast", lambda ev: None)
    seen: dict = {}

    def setup(mp):
        from backend.companion import terminal

        seen["home"] = terminal.HOME
        seen["id"] = make(__import__("pathlib").Path(terminal.HOME), "every friday tidy my downloads")["id"]
        real = files_auto.remember

        def remember(aid, marks):
            seen.setdefault("marks", []).extend(marks)
            return real(aid, marks)

        mp.setattr(files_auto, "remember", remember)

    with monkeypatch.context() as mp:
        H.run_one({"id": "f96", "text": "review my Friday Downloads tidy", "answers": ["confirm"],
                   "files": {f"Downloads/review{i}.jpg": "x" for i in range(5)},
                   "replies": {dialect: [f"```{dialect}\noculiz automation review\n```\ndone"]}},
                  dialect, mp, setup=setup)
    assert len([m for m in seen["marks"] if m.startswith("review")]) == 5
