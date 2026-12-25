"""Bug 145: after "trash the pdfs", the user's own "trash everything except todo.txt" in the same task was held to pdfs,
so the right files were refused. The older limit doesn't rule such a request, for that request only; the files it names
may be the ones to keep, so the limit still holds those."""

from __future__ import annotations

import pytest

from backend.companion import scope, tasks
from backend.companion.tasks import Scope, ScopeRule, TaskRecord
from tests.test_own_words_lift_a_limit import HOW, PDFS, left, only, refused, rm, run  # noqa: F401
from tests.test_whose_words_count import LIST, TAPPED, TYPED, UNCLEAR

BUT_TODO = "delete everything except todo.txt"


def same_task(turns) -> bool:
    return len({t.task_id for t in turns}) == 1


@HOW
@pytest.mark.parametrize("words, target", [
    (BUT_TODO, "notes.txt"), ("now trash everything but keep todo.txt", "beach.png"),
    ("now delete all files, not todo.txt", "notes.txt"), ("also trash everything except the images", "notes.txt")])
def test_the_older_limit_does_not_rule_it(run, only, how, words, target):  # noqa: F811
    turns, home = run(LIST, (PDFS, how, "done"), (words, TYPED, rm(target)))
    assert same_task(turns) and target not in left(home) and not refused(turns[2], only)


@HOW
@pytest.mark.parametrize("words, kept", [(BUT_TODO, "todo.txt"), ("now delete all files, not todo.txt", "todo.txt"),
                                         ("also trash everything except the images", "beach.png")])
def test_what_it_names_is_still_held(run, only, how, words, kept):  # noqa: F811
    turns, home = run(LIST, (PDFS, how, "done"), (words, TYPED, rm(kept, "notes.txt")))
    assert same_task(turns) and kept in left(home) and refused(turns[2], only)


@HOW
@pytest.mark.parametrize("words", ["also clean up the rest on my desktop", "also delete the rest on my desktop",
                                   "now tidy the rest of my desktop", "delete them"])
def test_words_that_say_no_files_are_still_held(run, only, how, words):  # noqa: F811
    turns, home = run(LIST, (PDFS, how, "done"), (words, TYPED, rm("notes.txt")))
    assert same_task(turns) and "notes.txt" in left(home) and refused(turns[2], only)


@pytest.mark.parametrize("words", ["clean up the rest", "continue", "yes", "trash the pdfs", "now trash todo.txt"])
def test_these_open_nothing(words):
    assert scope.opened([ScopeRule("trash", "files in /d")], words, ["/d/todo.txt"] if "todo" in words else []) == ()


@pytest.mark.parametrize("how", [TAPPED, UNCLEAR], ids=["tapped", "unclear"])
def test_only_the_users_own_words(run, only, how):  # noqa: F811
    turns, home = run(LIST, (PDFS, TYPED, "done"), (BUT_TODO, how, rm("notes.txt")))
    assert same_task(turns) and "notes.txt" in left(home) and refused(turns[2], only)


@pytest.mark.parametrize("then", ["also clean up the rest on my desktop", "now trash todo.txt"])
def test_for_that_request_only(run, only, then):  # noqa: F811
    turns, home = run(LIST, (PDFS, TYPED, "done"), (BUT_TODO, TYPED, "done"), (then, TYPED, rm("notes.txt")))
    assert same_task(turns) and "notes.txt" in left(home) and refused(turns[3], only)


def test_undo_brings_them_back(run, only):  # noqa: F811
    turns, home = run(LIST, (PDFS, TYPED, "done"), (BUT_TODO, TYPED, rm("notes.txt", "beach.png")),
                      ("undo that", TYPED, "done"))
    assert {"notes.txt", "beach.png"} <= left(home)


def test_it_allows_nothing_by_itself_and_is_never_saved():
    t = tasks.Store().start("trash the pdfs", "files")
    t.set_scope(Scope((ScopeRule("trash", "files in /d | kind: PDF", lifts=True),), 1.0))
    t.open_for_now(scope.opened([ScopeRule("trash", "files in /d")], "trash everything except the images", []))
    assert not scope.off_kind(t.scope, "trash", "/d/a.txt") and scope.off_kind(t.scope, "trash", "/d/a.png")
    assert scope.off_kind(t.scope, "move", "/d/a.txt") == ""  # no limit there, and none made
    assert not scope.covers(Scope(t.open_now), "trash", "/d/a.txt")
    back = TaskRecord.from_dict(t.to_dict())
    assert "open" not in str(t.to_dict()) and scope.off_kind(back.scope, "trash", "/d/a.txt")
