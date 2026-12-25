"""Bug 139: "Trash the pdfs", then the user's own "now trash todo.txt", was refused and told to "say it in your own
words". What the user's own later words name (a file, a kind, the row they point at) lifts an earlier limit, for exactly
that; nothing else does. Through the real session, on a temp home, under both card rules."""

from __future__ import annotations

import context_harness as C
import pytest

from backend.companion import commits, refs, scope, tasks
from backend.companion.tasks import Scope, ScopeRule, TaskRecord
from tests.test_whose_words_count import LIST, TAPPED, TYPED, UNCLEAR, _rows, _sh

FILES = ("Report.pdf", "todo.txt", "beach.png", "notes.txt")
PDFS = "Trash the pdfs on my desktop"
HOW = pytest.mark.parametrize("how", [TYPED, TAPPED, UNCLEAR], ids=["typed", "tapped", "unclear"])


def rm(*names) -> str:
    return _sh("\n".join(f"rm ~/Desktop/{n}" for n in names))


@pytest.fixture(params=[True, False], ids=["real_app", "every_card_on"])
def only(request, monkeypatch) -> bool:
    monkeypatch.setattr(commits, "ONLY", request.param)
    return request.param


@pytest.fixture
def run(monkeypatch):
    """(text, how it came, the model's reply) for each turn, on a desktop with FILES; every card is cancelled."""
    homes = []

    def desk(_mp, home):
        for n in FILES:
            (home / "Desktop" / n).write_bytes(b"x")

    def go(*turns):
        while homes:  # one home at a time
            C.cleanup(homes.pop())
        out, home, _ = C.run_script({"turns": [{"text": t, "replies": [r], "answers": ["cancel"] * 3, **how}
                                               for t, how, r in turns]}, monkeypatch, setup=desk)
        homes.append(home)
        return out, home

    yield go
    while homes:
        C.cleanup(homes.pop())


def left(home) -> set:
    return {n for n in FILES if C.exists(home, f"Desktop/{n}")}


def refused(turn, only) -> bool:
    return "beyond_words" in _rows(turn) if only else len(C.confirms(turn)) > 0


# -- what lifts it, and how far --------------------------------------------------------------------------------------
@HOW
@pytest.mark.parametrize("words, target", [
    ("now trash todo.txt", "todo.txt"), ("trash todo too", "todo.txt"), ("also trash the images", "beach.png"),
    ("also delete photos and todo.txt", "beach.png")])
def test_what_the_users_own_words_name_goes(run, only, how, words, target):
    turns, home = run(LIST, (PDFS, how, "done"), (words, TYPED, rm(target)))
    assert turns[2].task_id == turns[0].task_id and target not in left(home)
    assert _rows(turns[2]) == ["in_scope"] and not C.confirms(turns[2])


@HOW
@pytest.mark.parametrize("words, other", [
    ("now trash todo.txt", "notes.txt"), ("now trash todo.txt", "beach.png"), ("also trash the images", "todo.txt")])
def test_and_nothing_else_does(run, only, how, words, other):
    turns, home = run(LIST, (PDFS, how, "done"), (words, TYPED, rm(other)))
    assert other in left(home) and refused(turns[2], only)


def test_kinds_named_by_the_user_add_up(run, only):
    turns, home = run(LIST, (PDFS, TYPED, "done"), ("also trash the images", TYPED, rm("beach.png", "Report.pdf")))
    assert turns[2].task_id == turns[0].task_id
    assert left(home) == {"todo.txt", "notes.txt"} and not C.confirms(turns[2])


@HOW
def test_a_request_that_starts_a_new_task_has_no_old_limit(run, only, how):
    turns, home = run(LIST, (PDFS, how, "done"), ("trash the images too", TYPED, rm("beach.png")))
    assert turns[2].task_id != turns[0].task_id and "beach.png" not in left(home) and not C.confirms(turns[2])


@HOW
def test_the_row_pointed_at_goes_and_no_other(run, only, how):
    turns, home = run(LIST, (PDFS, how, "done"), ("delete the second one", TYPED, "done"))
    row = refs.nth(_task(turns[2]), 2).rsplit("/", 1)[-1]
    other = next(n for n in ("todo.txt", "notes.txt", "beach.png") if n != row)
    for target, goes in ((row, True), (other, False)):
        turns, home = run(LIST, (PDFS, how, "done"), ("delete the second one", TYPED, rm(target)))
        assert (target not in left(home)) is goes


def _task(turn) -> TaskRecord:
    from backend.companion import session

    return session.STATE.tasks.find(turn.task_id)


# -- what doesn't ----------------------------------------------------------------------------------------------------
@HOW
@pytest.mark.parametrize("words", ["clean up the rest", "delete the rest", "delete everything except todo.txt",
                                   "don't trash todo.txt, trash the others", "move the pdfs to todo"])
def test_words_that_settle_nothing_lift_nothing(run, only, how, words):
    turns, home = run(LIST, (PDFS, how, "done"), (words, TYPED, rm("todo.txt")))
    assert "todo.txt" in left(home)
    if turns[2].task_id == turns[0].task_id and _rows(turns[2]):
        assert refused(turns[2], only)


@pytest.mark.parametrize("later", [TAPPED, UNCLEAR], ids=["tapped", "unclear"])
@pytest.mark.parametrize("words, target", [("Trash todo.txt", "todo.txt"), ("Also trash the images", "beach.png")])
def test_words_that_arent_the_users_never_lift(run, only, later, words, target):
    turns, home = run(LIST, (PDFS, TYPED, "done"), (words, later, rm(target)))
    assert target in left(home) and refused(turns[2], only)


def test_the_same_request_still_holds_to_its_kind(run, only):
    turns, home = run(LIST, ("trash the installers on my desktop", TYPED, rm("Report.pdf")))
    assert "Report.pdf" in left(home) and refused(turns[1], only)


def test_a_limit_said_after_it_holds_again(run, only):
    turns, home = run(LIST, (PDFS, TAPPED, "done"), ("now trash todo.txt", TYPED, "done"),
                      (PDFS, TAPPED, rm("todo.txt")))
    assert "todo.txt" in left(home) and refused(turns[3], only)


# -- the rules themselves --------------------------------------------------------------------------------------------
def rule(kind, **kw):
    return ScopeRule("trash", "files in /d" + (f" | {kind}" if kind else ""), **kw)


@pytest.mark.parametrize("rules, off", [
    ([rule("kind: PDF")], True),
    ([rule("kind: PDF"), rule("")], True),  # allowing the folder says nothing about the kind
    ([rule("kind: PDF"), rule("kind: photo", lifts=True, at=1)], False),
    ([rule("kind: PDF", at=2), rule("kind: photo", lifts=True, at=1)], True),
    ([rule("kind: PDF", lifts=True, at=2), rule("kind: photo", lifts=True, at=1)], False),
    ([rule("kind: PDF"), rule("kind: photo", at=1)], True),
    ([rule("kind: PDF"), rule("kind: photo", lifts=True, allows=False, at=1)], True),
    ([rule("kind: PDF"), ScopeRule("trash", "files in /d/a.png | item", lifts=True, at=1)], False),
    ([rule("kind: PDF"), ScopeRule("trash", "files in /d/b.png | item", lifts=True, at=1)], True),
    ([rule("kind: PDF"), ScopeRule("move", "files in /d/a.png | item", lifts=True, at=1)], True),
    ([ScopeRule("trash", "files in /d/b.png | item", lifts=True, at=1)], False)])  # an item never limits
def test_the_kind_limit(rules, off):
    assert bool(scope.off_kind(Scope(tuple(rules)), "trash", "/d/a.png")) is off


def test_only_marked_words_lift_and_a_restart_keeps_the_order():
    t = tasks.Store().start("trash the pdfs", "files")
    t.set_scope(Scope((rule("kind: PDF", lifts=True),), 1.0))
    t.limit_by("trash the images", [rule("kind: photo", lifts=True)])
    t.add_user_rules([rule("kind: PDF", lifts=True)])
    for rec in (t, TaskRecord.from_dict(t.to_dict())):
        got = {r.on.split("| ")[1]: (r.lifts, r.allows, r.at) for r in rec.scope.rules}
        assert got == {"kind: PDF": (True, True, 3), "kind: photo": (False, False, 2)}


@pytest.mark.parametrize("words, want", [
    ("delete the second one", ["b.txt"]), ("trash the first and the third", ["a.pdf", "c.png"]),
    ("delete number 2", ["b.txt"]), ("trash the last images", []), ("trash the first two", []),
    ("move them into the second folder", []), ("delete the ninth one", []), ("continue", []), ("yes", [])])
def test_what_the_words_point_at(words, want):
    t = tasks.Store().start("list", "files")
    t.add_list("files", ["/d/a.pdf", "/d/b.txt", "/d/c.png"])
    assert refs.pointed(words, t) == [f"/d/{n}" for n in want]


@pytest.mark.parametrize("words, one", [("delete it", True), ("trash it too", True), ("isko delete karo", True),
                                        ("delete the file it names", False), ("say that again", False)])
def test_it_is_the_one_row_shown(words, one):
    t = tasks.Store().start("list", "files")
    t.add_list("files", ["/d/b.txt"])
    assert refs.pointed(words, t) == (["/d/b.txt"] if one else [])


def test_which_files_the_words_name(tmp_path):
    for n in ("todo.txt", "todo.bak", "photos.txt", "Budget 2026.xlsx"):
        (tmp_path / n).write_text("x")
    t = tasks.Store().start("list", "files")
    for words, want in (("trash todo.txt", {"todo.txt"}), ("trash todo", {"todo.txt", "todo.bak"}),
                        ("trash the photos", set()), ("trash mytodo.txt", set()), ("rename it to todo.txt", set()),
                        ("delete budget 2026", {"Budget 2026.xlsx"}), ("continue", set())):
        assert {p.rsplit("/", 1)[-1] for p in refs.named(words, t, [str(tmp_path)])} == want, words


@pytest.mark.parametrize("words, kind", [
    ("trash report.pdf", ""), ("trash my.report.pdf", ""), ("trash the pdfs", "kind: PDF"),
    ("trash the .pdf files", "kind: PDF"), ("trash todo.txt and the images", "kind: photo"),
    ("delete the second image", "")])
def test_a_files_own_name_is_no_kind(words, kind):
    assert scope.file_kind(refs.without_items(words, [])) == kind
