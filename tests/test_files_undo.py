"""Phase 7 step (e): "undo that" takes back the whole last Files task, newest
first: moves and renames back, trashed files to their original paths, old
text restored, copies and new folders removed. A file changed since is
skipped and only the count is reported. Through the real session (the
undo shortcut), temp folder trees only."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from backend.companion import session
from backend.companion.platform import files as F
from companion_replay import Replay
from files_harness import Cards, approve, make_tree, reset, tree_of

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


def spoken(r) -> str:
    return json.dumps(r.events)


def tidy(tmp_path, monkeypatch, extra_reply: str = ""):
    root = tmp_path / "Inbox"
    spec = {**{f"IMG_{i:02}.jpg": f"img{i}" for i in range(10)}, "a.pdf": "pdf", "setup.dmg": "dmg",
            "Screenshot 1.png": "shot", "notes.txt": "old notes", "Images/IMG_03.jpg": "already there"}
    make_tree(root, spec)
    replay = Replay(monkeypatch, tmp_path / "data")
    approve(root)
    reply = "\n".join([
        "```bash", "mkdir Documents", "mv IMG_*.jpg Images/", "mv a.pdf Documents/", "rm setup.dmg",
        'mv "Screenshot 1.png" "2026-12-06 Screenshot.png"', "cp Documents/a.pdf Backup/", extra_reply, "```"])
    # One plan card: the copy isn't in a tidy's scope, but it stays in the folder, so it's on the card.
    cards = Cards(monkeypatch, answers=["confirm"])
    r = replay.run(None, f"tidy up and organise the files in {root}", [reply])
    return root, spec, replay, cards, r


def test_undo_after_a_tidy_puts_every_file_back(tmp_path, monkeypatch):
    root, spec, replay, cards, r = tidy(tmp_path, monkeypatch)
    assert r.trace["profile"] == "files" and len(cards.shown) == 1
    after = tree_of(root)
    assert after["Images/IMG_03 (2).jpg"] == "img3" and after["notes.txt"] == "old notes"
    assert after["Backup/a.pdf"] == "pdf"  # copy made its folder
    assert "setup.dmg" not in after and after["2026-12-06 Screenshot.png"] == "shot"
    assert session.STATE.tasks.can_undo
    u = replay.run(None, "undo that", [""])
    assert u.trace["path"] == "shortcut:undo" and u.calls == []
    assert tree_of(root) == spec  # every path back, the Backup and Documents folders gone
    assert not (root / "Backup").exists() and not (root / "Documents").exists()
    step = next(s for s in u.trace["steps"] if s["cmd"] == "files_undo")
    assert step["args"] == {} and step["files"] == {"count": 15, "skipped": 0} and step["undo"] is True
    assert "Undone: the 15 file changes." in spoken(u)
    text = json.dumps(u.trace)
    for name in ("IMG_", "setup", "Screenshot", "notes", "Inbox", str(root)):
        assert name not in text, name


def test_a_file_changed_since_is_skipped_and_counted(tmp_path, monkeypatch):
    root, spec, replay, cards, r = tidy(tmp_path, monkeypatch)
    changed = root / "Images" / "IMG_05.jpg"
    changed.write_text("edited after the tidy")
    t = time.time() + 5
    os.utime(changed, (t, t))
    u = replay.run(None, "undo that", [""])
    tree = tree_of(root)
    want = {k: v for k, v in spec.items() if k != "IMG_05.jpg"}
    want["Images/IMG_05.jpg"] = "edited after the tidy"
    assert tree == want
    step = next(s for s in u.trace["steps"] if s["cmd"] == "files_undo")
    assert step["files"] == {"count": 14, "skipped": 1}
    said = spoken(u)
    assert "Undone: 14 file changes. 1 file changed since, so I left it." in said
    assert "IMG_05" not in said


@pytest.mark.needs_symlinks
def test_a_file_swapped_for_a_link_is_skipped(tmp_path, monkeypatch):
    root, spec, replay, cards, r = tidy(tmp_path, monkeypatch)
    outside = make_tree(tmp_path / "outside", {"x.jpg": "not yours"})
    moved = root / "Images" / "IMG_01.jpg"
    moved.unlink()
    os.symlink(outside / "x.jpg", moved)
    replay.run(None, "undo that", [""])
    assert os.path.islink(moved) and not (root / "IMG_01.jpg").exists()
    assert (outside / "x.jpg").read_text() == "not yours"


def test_an_original_place_taken_since_is_skipped(tmp_path, monkeypatch):
    root, spec, replay, cards, r = tidy(tmp_path, monkeypatch)
    (root / "a.pdf").write_text("a new file with the old name")
    u = replay.run(None, "undo that", [""])
    assert (root / "a.pdf").read_text() == "a new file with the old name"
    assert (root / "Documents" / "a.pdf").read_text() == "pdf"
    step = next(s for s in u.trace["steps"] if s["cmd"] == "files_undo")
    assert step["files"]["skipped"] == 1


def test_undo_restores_trash_to_its_original_path(tmp_path):
    root = make_tree(tmp_path / "Deep", {"a/b/c.txt": "c"})
    approve(root)
    j = F.trash(str(root / "a" / "b" / "c.txt"), "t9")
    (root / "a" / "b").rmdir()
    (root / "a").rmdir()
    assert F.undo([j], "t9") == {"restored": 1, "skipped": 0}
    assert (root / "a" / "b" / "c.txt").read_text() == "c"


def test_undo_only_takes_from_its_own_trash(tmp_path):
    root = make_tree(tmp_path / "Deep", {"c.txt": "c"})
    approve(root)
    j = F.trash(str(root / "c.txt"), "t1")
    bad = dict(j, to=str(Path(j["to"]).parent.parent.parent / "elsewhere.txt"))
    assert F.undo([bad], "t1") == {"restored": 0, "skipped": 1}


def test_a_new_file_written_is_removed_and_nothing_else(tmp_path):
    root = make_tree(tmp_path / "W", {"keep.txt": "k"})
    approve(root)
    j = F.write_text(str(root / "new.txt"), "fresh", "t1")
    assert F.undo([j], "t1") == {"restored": 1, "skipped": 0}
    assert tree_of(root) == {"keep.txt": "k"}
