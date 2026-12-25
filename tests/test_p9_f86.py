"""F86: folders.unapprovable resolves symlinks on both sides, so a symlinked
home (or an approved folder that is a link to it) is still the home."""

from __future__ import annotations

import os
import sys

import pytest

from backend.companion import folders, grants

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need rights on Windows")


@pytest.fixture
def linked_home(tmp_path, monkeypatch):
    real = tmp_path / "real" / "sam"
    (real / "Downloads").mkdir(parents=True)
    link = tmp_path / "link-sam"
    os.symlink(real, link)
    monkeypatch.setenv("HOME", str(link))
    return real, link


def test_both_spellings_of_a_symlinked_home_are_the_home(linked_home):
    real, link = linked_home
    for folder in (real, link):
        for home in (real, link):
            assert folders.unapprovable(str(folder), home=str(home), windows=False), (folder, home)
    assert folders.unapprovable(str(real.parent), home=str(link), windows=False)  # above it
    assert not folders.unapprovable(str(real / "Downloads"), home=str(link), windows=False)
    assert not folders.unapprovable(str(link / "Downloads"), home=str(real), windows=False)


def test_an_approved_link_to_the_home_is_not_approved(linked_home, tmp_path):
    real, link = linked_home
    other = tmp_path / "shortcut"
    os.symlink(real, other)
    folders.allow(other, always=True)
    assert real.resolve() not in folders.approved()
    with pytest.raises(ValueError):
        grants.add_files(str(other))


def test_a_link_to_library_is_not_approved(linked_home, tmp_path):
    real, _link = linked_home
    (real / "Library").mkdir()
    other = tmp_path / "lib"
    os.symlink(real / "Library", other)
    assert folders.unapprovable(str(other), windows=False)


def test_windows_paths_are_compared_as_written():
    assert folders.unapprovable("C:\\Users\\sam", home="C:\\Users\\sam", windows=True)
    assert not folders.unapprovable("C:\\Users\\sam\\Downloads", home="C:\\Users\\sam", windows=True)


def test_a_symlinked_home_is_never_offered_for_approval(linked_home):
    """A move to a new folder straight in the home used to offer the whole home when the home was a link."""
    real, _link = linked_home
    v = folders.check(str(real / "NewFolder" ))
    assert not v.ok and v.reason == "unapprovable"


def test_a_request_across_two_new_folders_asks_for_each(monkeypatch, every_card):
    """They share only the home, which can't be approved whole: one folder card each, not a refusal. (Not Movies: the
    words naming a known folder are its answer, with no card, so on a Mac that one would never ask.)"""
    import files_terminal_harness as H

    reply = "```bash\nmv ~/Public/a.txt ~/Public/c.txt\nmv ~/Sketches/b.txt ~/Sketches/d.txt\n```\ndone"
    with monkeypatch.context() as mp:
        r = H.run_one({"id": "two", "text": "rename a.txt to c.txt in Public and b.txt to d.txt in Sketches",
                       "replies": {"bash": [reply]}, "answers": ["allow_once", "allow_once", "confirm", "confirm"],  # then each rename
                       "files": {"Public/a.txt": "1", "Sketches/b.txt": "2"}}, "bash", mp)
    asked = [e["summary"] for e in r.events if e.get("type") == "confirm" and e.get("kind") == "folder"]
    assert len(asked) == 2 and "Public" in asked[0] and "Sketches" in asked[1], asked
    assert r.after_has("Public/c.txt") and r.after_has("Sketches/d.txt")
