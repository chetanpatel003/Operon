"""Phase 7.2 (a): look first. The folder's listing goes with the request, so
the model can plan in one call: name, kind, size and modified date, one
level deep, at most 200 entries; each subfolder with its file count and
first 20 names. Names only, never contents. A look request that names no
folder searches every folder the user always allowed; with none, or for a
change, Oculiz asks which folder. Temp folder trees only."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.companion import files_loop, folders
from files_harness import Turn, approve, make_tree, quiet, reset, run_files, script_model


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


@pytest.fixture
def root(tmp_path) -> Path:
    r = tmp_path / "Downloads"
    r.mkdir()
    approve(r)
    return r


def test_the_first_call_carries_the_listing(root, monkeypatch, said):
    make_tree(root, {"a.png": "12345", "notes.txt": "SECRET-CONTENT", "Projects/2026/report.pdf": "r",
                     "Projects/2026/draft.txt": "d", "Projects/old.zip": "z"})
    calls = script_model(monkeypatch, ['say("Three things.")\ndone()'])
    run_files(Turn("what's in this folder", str(root)))
    assert len(calls) == 1
    first = calls[0]["user"]
    assert files_loop.FENCE_OPEN in first and "source=file" in first
    assert "LISTING of" in first and "3 items" in first
    assert "a.png | image | 5 bytes |" in first
    assert "Projects/ | folder |" in first and "1 files: 2026/, old.zip" in first
    assert "SECRET-CONTENT" not in first  # names only, never contents


def test_the_listing_is_capped_at_200_entries(root, monkeypatch, said):
    make_tree(root, {f"f{i:03}.txt": "x" for i in range(260)})
    calls = script_model(monkeypatch, ['done()'])
    run_files(Turn("what's in this folder", str(root)))
    first = calls[0]["user"]
    assert first.count(" | document | ") == files_loop.LISTING_MAX
    assert "… 60 more not shown" in first and "260 items" in first


def test_a_subfolder_shows_its_count_and_first_20_names(root, monkeypatch, said):
    make_tree(root, {f"Big/p{i:02}.jpg": "x" for i in range(30)})
    calls = script_model(monkeypatch, ['done()'])
    run_files(Turn("what's in this folder", str(root)))
    line = next(x for x in calls[0]["user"].splitlines() if x.startswith("Big/"))
    assert "30 files: p00.jpg" in line and "p19.jpg" in line and "p20.jpg" not in line and "… 10 more" in line


def test_a_look_with_no_folder_searches_the_always_allowed_folders(tmp_path, monkeypatch, said):
    docs, dl = tmp_path / "Documents", tmp_path / "Downloads"
    make_tree(docs, {"resume-2026.pdf": "r"})
    make_tree(dl, {"setup.dmg": "s"})
    approve(docs)
    approve(dl)
    calls = script_model(monkeypatch, ['say("It\'s in Documents.")\ndone()'])
    run_files(Turn("where's my resume", ""))
    first = calls[0]["user"]
    assert "resume-2026.pdf" in first and "setup.dmg" in first
    assert first.count("LISTING of") == 2


def test_a_look_with_no_folder_and_none_allowed_asks(monkeypatch, said):
    calls = script_model(monkeypatch, ['done()'])
    run_files(Turn("where's my resume", ""))
    assert not calls and said[-1] == files_loop.ASK_FOLDER


def test_a_change_with_no_folder_asks_even_with_allowed_folders(tmp_path, monkeypatch, said):
    approve(tmp_path)
    calls = script_model(monkeypatch, ['done()'])
    run_files(Turn("tidy up", ""))
    assert not calls and said[-1] == files_loop.ASK_FOLDER


def test_look_folders_rules(tmp_path):
    approve(tmp_path)
    assert files_loop.look_folders("tidy my Downloads", "/x") == ["/x"]
    assert files_loop.look_folders("move my invoices", "") == []
    assert files_loop.look_folders("where's my resume", "") == [str(folders.normalise(tmp_path))]
