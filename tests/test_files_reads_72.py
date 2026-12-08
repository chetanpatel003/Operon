"""Phase 7.2 (g): the read-only actions scripts need, in platform/files.py:
size (du -s), list sorted and limited (ls -S / -t, Select-Object -First),
search by type and depth, sorted over every match. Temp trees only."""

from __future__ import annotations

import os

import pytest

from backend.companion import folders
from backend.companion.platform import files as F
from files_harness import make_tree, reset


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "Downloads"
    make_tree(r, {"big.zip": "x" * 900, "mid.pdf": ("x" * 500, 40), "small.txt": ("x" * 10, 3),
                  ".hidden": "h", "Sub/deep.mov": "x" * 2000, "Sub/More/deeper.png": "x" * 50,
                  ".ssh/id_rsa": "KEY"})
    folders.allow(r, always=True)
    return r


def _on_disk(p) -> int:
    """F102: what a file takes on disk (allocated blocks; size on disk on Windows)."""
    from backend.companion.platform import walk

    return walk.allocated(str(p), os.lstat(p))


def test_size_adds_up_a_folder_and_skips_the_never_touch_list(root):
    out = F.size(str(root), "t")
    kept = ["big.zip", "mid.pdf", "small.txt", ".hidden", "Sub/deep.mov", "Sub/More/deeper.png"]
    assert out["bytes"] == sum(_on_disk(root / k) for k in kept) and out["files"] == 6  # not .ssh/id_rsa
    assert F.size(str(root / "big.zip"), "t") == {"path": str(root / "big.zip"), "bytes": _on_disk(root / "big.zip"),
                                                  "files": 1, "unreadable": 0, "partial": "", "skipped": []}
    assert F.size(str(root), "t", on_disk=False)["bytes"] == 900 + 500 + 10 + 1 + 2000 + 50


def test_list_sorts_by_size_or_date_and_limits(root):
    names = [e["name"] for e in F.list_dir(str(root), "t", sort="size", hidden=False)["entries"]]
    assert names[0] == "big.zip" and names.index("mid.pdf") < names.index("small.txt")
    assert [e["name"] for e in F.list_dir(str(root), "t", sort="size", limit=1)["entries"]] == ["big.zip"]
    newest = [e["name"] for e in F.list_dir(str(root), "t", sort="modified", reverse=True, hidden=False)["entries"]]
    assert newest[0] == "mid.pdf"  # reverse: oldest first
    assert ".hidden" not in [e["name"] for e in F.list_dir(str(root), "t", hidden=False)["entries"]]


def test_search_ten_biggest_sorts_over_every_match(root, monkeypatch):
    monkeypatch.setattr(F, "LIST_MAX", 2)  # a match beyond the first page still wins the sort
    rows = F.search(str(root), "t", sort="size", limit=2)["entries"]
    assert [r["name"].replace("\\", "/") for r in rows] == ["Sub/deep.mov", "big.zip"]  # native separators on Windows


def test_search_by_type_and_depth(root):
    dirs = {r["name"].replace("\\", "/") for r in F.search(str(root), "t", type="d")["entries"]}
    assert dirs == {"Sub", "Sub/More"}
    top = {r["name"].replace("\\", "/") for r in F.search(str(root), "t", max_depth=1)["entries"]}
    assert "Sub/deep.mov" not in top and "big.zip" in top
    two = {r["name"].replace("\\", "/") for r in F.search(str(root), "t", max_depth=2)["entries"]}
    assert "Sub/deep.mov" in two and "Sub/More/deeper.png" not in two
