"""Windows: a named folder is where this computer keeps it (OneDrive moves Desktop/Documents)."""
import asyncio
import os
import sys

import pytest

from backend.companion import folders, session


def test_known_folder_names_and_unknown():
    assert folders.known_folder("nope") == ""
    for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Movies", "download"):
        p = folders.known_folder(n)
        assert p and os.path.isabs(p)


@pytest.mark.real_known_folders
@pytest.mark.skipif(sys.platform != "win32", reason="Windows known folders")
def test_windows_asks_the_shell_not_the_profile_guess(monkeypatch):
    import ctypes

    import home_guard

    called = []
    real = ctypes.windll.shell32.SHGetKnownFolderPath
    assert callable(real)
    # The shell answers for every known folder with an absolute path. Not checked to exist: under the home
    # guard USERPROFILE is a temp folder, and a Downloads that follows it (%USERPROFILE%\Downloads) isn't
    # there; a Desktop OneDrive moved is the real one, which a test must not touch.
    for n in ("Desktop", "Documents", "Downloads"):
        p = folders.known_folder(n)
        assert p and os.path.isabs(p), (n, p)
        called.append(p)
    assert len(called) == 3
    assert home_guard.take() == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows known folders")
def test_in_a_test_known_folders_are_the_temp_homes():
    """The shell's answer is the REAL Desktop/Documents (OneDrive's) whatever USERPROFILE says; a test
    gets the temp home's, so Files never scans the real ones (the guard blocked j01 for that)."""
    from pathlib import Path

    for n in ("Desktop", "Documents", "Downloads", "Pictures"):
        p = Path(folders.known_folder(n))
        assert p.parent == Path.home() and p.name == n, p


def test_files_folder_uses_the_known_folder(monkeypatch):
    monkeypatch.setattr(folders, "known_folder", lambda n: f"/real/{n}")
    got = asyncio.run(session._files_folder("tidy my Desktop"))
    assert got.replace("\\", "/").endswith("/real/Desktop")
    got = asyncio.run(session._files_folder("tidy ~/Projects/x"))
    assert "real" not in got
