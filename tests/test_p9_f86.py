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
