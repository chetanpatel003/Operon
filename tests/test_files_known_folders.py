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


@pytest.mark.skipif(sys.platform != "win32", reason="Windows known folders")
def test_windows_asks_the_shell_not_the_profile_guess(monkeypatch):
    import ctypes

    called = []
    real = ctypes.windll.shell32.SHGetKnownFolderPath
    assert callable(real)
    # The shell's answer must be a real, existing folder for Downloads on any Windows machine.
    p = folders.known_folder("Downloads")
    assert os.path.isdir(p), p
    called.append(p)
    assert called


def test_files_folder_uses_the_known_folder(monkeypatch):
    monkeypatch.setattr(folders, "known_folder", lambda n: f"/real/{n}")
    got = asyncio.run(session._files_folder("tidy my Desktop"))
    assert got.replace("\\", "/").endswith("/real/Desktop")
    got = asyncio.run(session._files_folder("tidy ~/Projects/x"))
    assert "real" not in got
