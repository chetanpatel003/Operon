"""The Windows disk scan: junctions, folders Windows won't let us list, cloud-only files, size on disk and long
paths, all in a temp profile."""

from __future__ import annotations

import asyncio
import builtins
import ctypes
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from backend.companion import profiles
from backend.companion.platform import walk
from backend.companion.terminal import engine, rules
from files_harness import Host, quiet, reset, script_model
from test_terminal_t11 import turn_for

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows")

OFFLINE, RECALL_ON_DATA_ACCESS = 0x1000, 0x400000
BLOCK = 131072  # a whole number of clusters on any NTFS volume
VERBATIM = chr(92) * 2 + "?" + chr(92)


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


def blob(path, n=BLOCK):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(n))


def junction(target, at):
    import _winapi

    _winapi.CreateJunction(str(target), str(at))


@contextmanager
def no_listing(link):
    """Deny listing on the junction itself, as Windows does on a profile's old "Application Data"."""
    def icacls(*args):
        subprocess.run(["icacls", str(link), *args, "/L"], check=True, capture_output=True)

    icacls("/deny", "*S-1-1-0:(RD)")
    try:
        with pytest.raises(PermissionError):
            os.scandir(str(link)).close()
        yield
    finally:
        icacls("/remove:d", "*S-1-1-0")


def _limits():
    return walk.Limits(deadline=time.monotonic() + 20)  # a followed loop fails here instead of hanging


# -- a junction loop ---------------------------------------------------------------------------------------------
def test_a_junction_loop_is_neither_followed_nor_counted_twice(tmp_path):
    home = tmp_path / "home"
    blob(home / "Documents" / "a.bin")
    junction(home / "Documents", home / "Documents" / "again")   # points at itself
    junction(home, home / "Documents" / "up")                    # points back at its parent
    junction(home / "Documents", home / "My Documents")          # a second way in, at the top level

    out = walk.size(str(home / "Documents"), _limits())
    assert (out["bytes"], out["items"], out["unreadable"], out["partial"]) == (BLOCK, 1, 0, "")
    report = walk.disk_report(str(home), "win", _limits())
    assert [(r["name"], r["bytes"]) for r in report["folders"]] == [("Documents", BLOCK)]
    assert report["partial"] == "" and report["unreadable"] == 0
    seen = walk.Walked()
    files = [n for _d, _ds, ns in walk.dirs(str(home), _limits(), walked=seen) for n in ns]
    assert files == ["a.bin"] and seen.partial == ""


# -- a junction Windows won't let us list ------------------------------------------------------------------------
def test_a_denied_junction_is_one_folder_that_couldnt_be_read(tmp_path):
    home = tmp_path / "home"
    blob(home / "Documents" / "a.bin")
    blob(home / "AppData" / "Roaming" / "b.bin")
    junction(home / "AppData" / "Roaming", home / "Application Data")
    with no_listing(home / "Application Data"):
        report = walk.disk_report(str(home), "win", _limits())
        assert report["unreadable"] == 1
        assert [r["name"] for r in report["folders"]] == ["Documents"]
        whole = walk.size(str(home), _limits(), skip=walk.size_skip(str(home), "win"))
        assert (whole["bytes"], whole["unreadable"]) == (BLOCK, 1)
        seen = walk.Walked()
        list(walk.dirs(str(home), _limits(), prune=walk.size_skip(str(home), "win"), walked=seen))
        assert seen.unreadable == 1


def test_the_disk_analysis_says_couldnt_read_1_folder(tmp_path, monkeypatch):
    said = quiet(monkeypatch)
    home = tmp_path / "home"
    blob(home / "Documents" / "a.bin")
    blob(home / "AppData" / "Roaming" / "b.bin")
    junction(home / "AppData" / "Roaming", home / "Application Data")
    calls = script_model(monkeypatch, ["done"])
    t = turn_for("give me the disk analysis", home)
    t.files_dialect = "powershell"
    t.files_rules = rules.answer("give me the disk analysis", str(home), True)
    with no_listing(home / "Application Data"):
        asyncio.run(asyncio.wait_for(engine.run(profiles.FILES, t, Host()), 20))
    text = " ".join(said)
    assert "Couldn't read 1 folder." in text, said
    assert "AppData (app data) isn't counted." in text and "Application Data" not in text, said
    assert calls == []


def test_a_wildcard_size_leaves_a_junction_out(tmp_path, monkeypatch):
    said = quiet(monkeypatch)
    home = tmp_path / "home"
    blob(home / "Documents" / "a.bin")
    junction(home / "Documents", home / "My Documents")
    script_model(monkeypatch, [chr(10).join(["```bash", "du -sh ~/*", "```", "done"])])
    asyncio.run(asyncio.wait_for(engine.run(profiles.FILES, turn_for("how big are my folders", home), Host()), 20))
    text = " ".join(said)
    assert "Documents" in text and "My Documents" not in text, said


# -- cloud-only files (OneDrive's "online only") -----------------------------------------------------------------
class _Marked:
    """A directory entry whose attributes also carry `bit` (Windows won't let a test set the recall flag)."""

    def __init__(self, entry, bit):
        self._e, self._bit, self.name, self.path = entry, bit, entry.name, entry.path

    def is_dir(self, **kw):
        return self._e.is_dir(**kw)

    def stat(self, **kw):
        s = self._e.stat(**kw)
        extra = self._bit if self.name == "cloud.bin" else 0
        return SimpleNamespace(st_mode=s.st_mode, st_size=s.st_size, st_dev=s.st_dev, st_ino=s.st_ino,
                               st_nlink=s.st_nlink, st_file_attributes=s.st_file_attributes | extra)


@pytest.mark.parametrize("bit", [OFFLINE, RECALL_ON_DATA_ACCESS], ids=["offline", "recall-on-data-access"])
def test_a_cloud_only_file_takes_nothing_and_is_never_opened(tmp_path, monkeypatch, bit):
    home = tmp_path / "home"
    blob(home / "OneDrive" / "cloud.bin")
    blob(home / "OneDrive" / "local.bin")
    if bit == OFFLINE:
        assert ctypes.windll.kernel32.SetFileAttributesW(str(home / "OneDrive" / "cloud.bin"), OFFLINE)
    else:
        real_scandir = os.scandir

        @contextmanager
        def marked(path):
            with real_scandir(path) as it:
                yield [_Marked(e, bit) for e in it]

        monkeypatch.setattr(walk.os, "scandir", marked)
    touched = []

    def spy(owner, name):
        real = getattr(owner, name)

        def seen(path, *a, **kw):
            if str(path).endswith("cloud.bin"):
                touched.append(name)
            return real(path, *a, **kw)

        monkeypatch.setattr(owner, name, seen)

    for owner, name in ((os, "lstat"), (os, "open"), (builtins, "open"), (walk, "_alloc_win")):
        spy(owner, name)
    out = walk.size(str(home / "OneDrive"), _limits())
    assert (out["bytes"], out["items"]) == (BLOCK, 2)  # listed, but takes nothing here
    assert touched == []


def test_one_cloud_only_file_on_its_own_is_zero(tmp_path):
    blob(tmp_path / "cloud.bin")
    assert ctypes.windll.kernel32.SetFileAttributesW(str(tmp_path / "cloud.bin"), OFFLINE)
    assert walk.size(str(tmp_path / "cloud.bin"))["bytes"] == 0


# -- size on disk ------------------------------------------------------------------------------------------------
def test_size_on_disk_rounds_up_to_whole_clusters(tmp_path):
    blob(tmp_path / "one.bin", 1)
    n = walk.size(str(tmp_path / "one.bin"))["bytes"]
    assert n >= 512 and n % 512 == 0


def test_a_size_windows_cant_give_is_not_4_gb(tmp_path):
    """GetCompressedFileSizeW answers 0xFFFFFFFF when it fails; that must not be counted as a size."""
    n = walk.allocated(str(tmp_path / "gone.bin"), SimpleNamespace(st_size=1234, st_file_attributes=0))
    assert 1234 <= n <= 65536


# -- paths over 260 characters -----------------------------------------------------------------------------------
def _deep(home):
    d = home / "Documents"
    for i in range(6):
        d = d / (f"{i}" + "x" * 49)
    f = d / "deep.bin"
    assert len(str(f)) > 300
    os.makedirs(VERBATIM + str(d), exist_ok=True)
    with open(VERBATIM + str(f), "wb") as fh:
        fh.write(os.urandom(BLOCK))
    return f


def test_a_path_over_260_characters_is_walked(tmp_path):
    home = tmp_path / "home"
    _deep(home)
    out = walk.size(str(home / "Documents"), _limits())
    assert (out["bytes"], out["items"], out["partial"]) == (BLOCK, 1, "")
    assert walk.disk_report(str(home), "win", _limits())["folders"][0]["bytes"] == BLOCK


def test_a_long_path_is_walked_where_windows_long_paths_are_off(tmp_path, monkeypatch):
    """Most PCs have LongPathsEnabled off: a plain path over 260 then fails, and only the \\\\?\\ form works."""
    home = tmp_path / "home"
    _deep(home)
    for name in ("scandir", "lstat"):
        real = getattr(os, name)

        def limited(path, *a, _real=real, **kw):
            p = os.fspath(path)
            if len(p) >= 260 and not p.startswith(VERBATIM):
                raise FileNotFoundError(3, "path too long", p)
            return _real(path, *a, **kw)

        monkeypatch.setattr(walk.os, name, limited)
    out = walk.size(str(home / "Documents"), _limits())
    assert (out["bytes"], out["items"]) == (BLOCK, 1)
    seen = walk.Walked()
    assert [n for _d, _ds, ns in walk.dirs(str(home), _limits(), walked=seen) for n in ns] == ["deep.bin"]


def test_the_home_guard_sees_through_the_long_path_form():
    import home_guard

    plain = os.path.join("C:" + os.sep, "Users", "someone", "file.txt")
    assert home_guard._norm(VERBATIM + plain) == home_guard._norm(plain)


# -- a big folder, and the off-limits list while listing it ------------------------------------------------------
def test_listing_resolves_only_the_links(tmp_path, monkeypatch):
    from backend.companion import folders
    from backend.companion.platform import files as F

    big, keys = tmp_path / "home" / "Big", tmp_path / "home" / ".ssh"
    for d in (big, keys):
        d.mkdir(parents=True)
    for i in range(300):
        (big / f"f{i}.txt").write_bytes(b"")
    junction(keys, big / "innocent")  # a junction to the keys must still be left out
    resolved = []
    real = os.path.realpath
    monkeypatch.setattr(folders.os.path, "realpath", lambda p, *a, **kw: resolved.append(p) or real(p, *a, **kw))
    out = F.list_dir(str(big), "t", anywhere=True)
    assert out["total"] == 300 and "innocent" not in [e["name"] for e in out["entries"]]
    assert len(resolved) < 30, len(resolved)
