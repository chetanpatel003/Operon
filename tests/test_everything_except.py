"""Bug 144: "trash everything except the images" was read as "only the images": the files to keep went, with no card,
and the right ones were refused. Words name a kind only when code can read all of them (scope.plain); otherwise the
kind neither allows nor refuses. And what a card's yes covers is on the card, and what was trashed is told by name."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import context_harness as C
import pytest

from backend.companion import commits, scope

FILES = ("a.pdf", "b.png", "c.png", "d.txt", "e.txt")
SIX = ["trash everything except the images on my desktop", "trash everything on my desktop but keep the pdfs",
       "delete all but the pdfs on my desktop", "don't trash the images on my desktop, trash the rest",
       "images ko chhodkar sab delete karo desktop se", "trash everything on my desktop that isn't a pdf"]


@pytest.fixture(params=[True, False], ids=["real_app", "every_card_on"])
def only(request, monkeypatch) -> bool:
    monkeypatch.setattr(commits, "ONLY", request.param)
    return request.param


@pytest.fixture
def run(monkeypatch):
    """(the words, the files the model trashes) for each turn, on a desktop holding FILES (and `more`)."""
    homes = []

    def go(*turns, answer="confirm", more=()):
        def desk(_mp, home):
            for p in (home / "Desktop").iterdir():
                if p.is_file():
                    p.unlink()
            for n in (*FILES, *more):
                (home / "Desktop" / n).write_bytes(b"x")

        out, home, _ = C.run_script({"turns": [
            {"text": t, "answers": [answer] * 6, "replies": ["```bash\n" + "\n".join(
                f"rm ~/Desktop/{n}" for n in names) + "\n```\ndone" if names else "done"]} for t, names in turns]},
            monkeypatch, setup=desk)
        homes.append(home)
        return out, home

    yield go
    for h in homes:
        C.cleanup(h)


def left(home) -> set:
    return {n for n in FILES if C.exists(home, f"Desktop/{n}")}


# -- through a whole session -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("words", SIX)
def test_the_right_files_go_and_are_named_and_undo_brings_them_all_back(run, only, words):
    right = ["d.txt", "e.txt"]
    turns, home = run((words, right), ("undo that", None))
    assert left(home) == set(FILES)  # after the undo
    assert "beyond what you asked" not in turns[0].said and all(n in turns[0].said for n in right)
    turns, home = run((words, right))
    assert left(home) == set(FILES) - set(right)


@pytest.mark.parametrize("words", SIX)
def test_the_kind_no_longer_picks_the_files_to_keep(run, only, words):
    """rm * used to take exactly the files to keep. Now no kind limits it: nothing is singled out."""
    for_kind = scope.files_rules(words, "/d")
    assert for_kind and not any(scope.names_kind(r.on) for r in for_kind)


@pytest.mark.parametrize("words, names, gone", [
    ("trash the pdfs on my desktop", ["a.pdf"], {"a.pdf"}), ("trash only the pdfs on my desktop", ["a.pdf"], {"a.pdf"}),
    ("tidy my desktop", ["d.txt"], {"d.txt"})])
def test_plain_requests_are_as_before_with_no_card(run, only, words, names, gone):
    turns, home = run((words, names))
    assert left(home) == set(FILES) - gone and not C.confirms(turns[0])


def test_a_plain_kind_still_limits(run, monkeypatch):
    monkeypatch.setattr(commits, "ONLY", True)
    turns, home = run(("trash only the pdfs on my desktop", ["a.pdf", "d.txt"]))
    assert left(home) == set(FILES) - {"a.pdf"} and "beyond what you asked" in turns[0].said


# -- told by name, and a yes covers only what is shown ---------------------------------------------------------------
def test_every_file_trashed_is_named_on_the_caption_and_undone(run, only):
    many = [f"note{i}.txt" for i in range(12)]
    turns, home = run(("tidy my desktop", ["*.txt"]), ("undo that", None), more=many)
    assert all(n in turns[0].said for n in [*many, "d.txt", "e.txt"])
    assert all(C.exists(home, f"Desktop/{n}") for n in many) and left(home) == set(FILES)


def _card(turn) -> dict:
    return C.confirms(turn)[0]


def test_the_plan_card_names_every_file(run, monkeypatch):
    monkeypatch.setattr(commits, "ONLY", False)
    turns, home = run((SIX[0], ["a.pdf", "b.png", "d.txt", "e.txt"]), answer="cancel")
    assert left(home) == set(FILES) and _card(turns[0])["files"] == ["a.pdf", "b.png", "d.txt", "e.txt"]


def test_the_other_kind_card_names_every_file_a_yes_covers(run, monkeypatch):
    monkeypatch.setattr(commits, "ONLY", False)
    many = [f"note{i}.txt" for i in range(12)]
    turns, _home = run(("trash the pdfs on my desktop", ["*.txt", "a.pdf"]), more=many, answer="cancel")
    card = _card(turns[0])
    assert {x.split(" — ")[0] for x in card["lines"]} == {*many, "d.txt", "e.txt"} and card["files"] == ["a.pdf"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_card_shows_them_all():
    js = Path(__file__).parents[1] / "frontend" / "confirm-card.js"
    lines = [f"n{i}.txt — not a PDF" for i in range(50)]
    ev = {"summary": "s", "kind": "plan", "off_kind": True, "lines": lines, "files": ["a.pdf", "b.pdf"]}
    code = """
const mk = () => ({children: [], style: {}, setAttribute(){}, addEventListener(){},
  appendChild(c){this.children.push(c)}});
const all = (e) => [e.textContent || "", ...(e.children || []).flatMap(all)];
const m = require(%s); const C = m;
console.log(JSON.stringify(all(C.build({createElement: mk}, %s, {confirm(){}, cancel(){}}).el)));
""" % (json.dumps(str(js)), json.dumps(ev))
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    text = json.loads(out.stdout)
    assert all(x in text for x in lines) and "Also changing: a.pdf, b.pdf" in text


# -- the reading -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("words, kind", [
    ("trash the pdfs", "kind: PDF"), ("delete old screenshots", "kind: screenshot"), ("tidy my desktop", ""),
    ("trash the pdfs and images on my desktop", "kind: PDF,photo"), ("trash only the pdfs", "kind: PDF"),
    ("delete the installers in my Downloads", "kind: installer"), ("move the pdfs to the trash", "kind: PDF"),
    ("trash the files in my Downloads older than 30 days", "older: 30"), ("trash *.tmp", "name: *.tmp"),
    ("trash everything older than 30 days", "older: 30"), ("pdfs delete kar do", "kind: PDF"),
    ("delete screenshots from last week", "kind: screenshot"), ("trash the pdfs in my Taxes folder", "kind: PDF"),
    ("copy the pdfs to my Documents and delete them", "kind: PDF"), ("trash the pdfs!", "kind: PDF")])
def test_plain_words_settle_their_kind(words, kind):
    assert scope.plain(words, ["/d/Taxes"]) and scope.settled_kind(words, "/d/Taxes") == kind


@pytest.mark.parametrize("words", [
    *SIX, "desktop se images को छोड़कर sab delete karo", "supprime tout sauf les images", "lösche alles außer pdfs",
    "trash the images, leave the pdfs", "delete all non-pdf files", "only trash what isn't a pdf",
    "trash the images and move the pdfs to Documents", "move the pdfs to Documents and trash everything",
    "trash the images, not the pdfs", "delete all files, no pdfs", "trash !pdf", "trash everything - pdfs",
    "trash all minus the pdfs", "delete the blurry screenshots", "trash the pdfs' folder’s"])
def test_anything_code_cannot_read_settles_nothing(words):
    assert not scope.plain(words) and scope.settled_kind(words) == ""
