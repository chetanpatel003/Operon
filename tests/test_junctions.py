"""Windows folder junctions are links, though os.path.islink says they aren't. Nothing that walks, copies, zips or
deletes a folder may go through one found inside it."""

from __future__ import annotations

import os
import stat
import sys
import zipfile
from pathlib import Path

import pytest

from backend.companion import folders
from backend.companion.platform import content, files as F
from backend.companion.terminal import rules, run, trash

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions")

NEEDLE = "needle-4417"


def junction(target: Path, at: Path) -> None:
    import _winapi

    _winapi.CreateJunction(str(target), str(at))


def is_junction(p: Path) -> bool:
    return getattr(os.lstat(p), "st_reparse_tag", 0) == stat.IO_REPARSE_TAG_MOUNT_POINT


def real_files(top: Path) -> list[str]:
    """Every file that is really inside `top`: junctions are not gone into."""
    out = []
    for d, ds, ns in os.walk(top):
        out += [(Path(d) / n).relative_to(top).as_posix() for n in ns]
        ds[:] = [x for x in ds if not is_junction(Path(d) / x)]
    return sorted(out)


@pytest.fixture
def box(tmp_path, monkeypatch):
    """home/Downloads/work holds one file of its own, a junction to a folder nobody allowed, and one to the keys."""
    home = tmp_path / "home"
    for k in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(k, str(home))
    down, work, outside, keys = home / "Downloads", home / "Downloads" / "work", tmp_path / "outside", home / ".ssh"
    for d in (work, outside, keys):
        d.mkdir(parents=True)
    (work / "a.txt").write_text("mine", encoding="utf-8")
    (outside / "secret.txt").write_text(NEEDLE, encoding="utf-8")
    (keys / "id_rsa").write_text(NEEDLE + " key", encoding="utf-8")
    junction(outside, work / "link")
    junction(keys, work / "keys")
    assert folders.allow(down, always=False, task_id="t")
    yield type("Box", (), {"home": home, "down": down, "work": work, "outside": outside, "keys": keys})
    folders.forget_task("t")


def untouched(box) -> None:
    assert (box.outside / "secret.txt").read_text(encoding="utf-8") == NEEDLE
    assert (box.keys / "id_rsa").read_text(encoding="utf-8") == NEEDLE + " key"


def test_a_search_lists_the_junction_but_nothing_behind_it(box):
    names = [r["name"] for r in F.search(str(box.work), "t")["entries"]]
    assert names == ["a.txt"]
    folders_seen = [r["name"] for r in F.search(str(box.work), "t", type="d")["entries"]]
    assert "link" in folders_seen  # it is there, as a linked folder is


def test_size_and_counts_are_of_what_is_really_there(box):
    assert F.size(str(box.work), "t")["files"] == 1
    assert F.count_files(str(box.work), "t") == 1
    assert run._files_in(str(box.work), 50) == 1
    assert run._tree_size(str(box.work)) == 4
    assert trash._size(str(box.work))[1] == 1


def test_the_name_search_does_not_go_behind_it(box):
    seen = [name for _path, name, _is_dir in rules._walk(str(box.work))]
    assert "secret.txt" not in seen and "a.txt" in seen


def test_looking_inside_files_does_not_read_behind_it(box):
    assert content.search_text([str(box.work)], NEEDLE, "t")["total"] == 0


def test_duplicates_are_not_matched_behind_it(box):
    (box.work / "b.txt").write_text(NEEDLE, encoding="utf-8")  # the same bytes as the file outside
    assert NEEDLE not in str(content.duplicates(str(box.work), "t").get("groups"))
    assert "secret.txt" not in str(content.duplicates(str(box.work), "t"))


def test_a_zip_holds_only_the_folders_own_files(box):
    made = F.zip_paths([str(box.work)], str(box.down / "work.zip"), "t")
    with zipfile.ZipFile(made["to"]) as z:
        assert z.namelist() == ["work/a.txt"]


def test_a_copy_keeps_the_junction_and_copies_nothing_behind_it(box):
    made = F.copy(str(box.work), str(box.down / "backup"), "t")
    copy = Path(made["to"])
    assert real_files(copy) == ["a.txt"]
    assert is_junction(copy / "link") and (copy / "link" / "secret.txt").exists()
    F.undo([made], "t")
    assert not copy.exists()
    untouched(box)


def test_a_move_to_another_drive_takes_the_junction_not_its_contents(box, monkeypatch):
    real_rename = os.rename

    def other_drive(src, dst, *a, **kw):
        if Path(src) == box.work:
            raise OSError(18, "another drive")
        return real_rename(src, dst, *a, **kw)

    monkeypatch.setattr(F, "_same_device", lambda a, b: False)
    monkeypatch.setattr(os, "rename", other_drive)
    made = F.move(str(box.work), str(box.down / "elsewhere"), "t")
    moved = Path(made["to"])
    assert not box.work.exists() and real_files(moved) == ["a.txt"] and is_junction(moved / "link")
    untouched(box)


def test_emptying_the_trash_never_deletes_behind_a_junction(box):
    F.trash(str(box.work), "t")
    F.empty_trash("t")
    untouched(box)


def test_emptying_all_of_oculiz_trash_never_deletes_behind_a_junction(box):
    F.trash(str(box.work), "t")
    trash.empty()
    untouched(box)


@pytest.mark.parametrize("act", ["trash", "move", "rename"])
def test_a_junction_to_outside_cannot_itself_be_changed(box, act):
    args = {"trash": (), "move": (str(box.down / "x"),), "rename": ("other",)}[act]
    with pytest.raises(F.FilesError):
        getattr(F, act)(str(box.work / "link"), *args, "t")
    untouched(box)


def test_a_file_behind_it_cannot_be_changed(box):
    with pytest.raises(F.FilesError):
        F.write_text(str(box.work / "link" / "secret.txt"), "changed", "t")
    untouched(box)


def test_a_junction_to_nowhere_does_not_stop_a_copy(box):
    gone = box.home / "gone"
    gone.mkdir()
    junction(gone, box.work / "dangling")
    gone.rmdir()
    copy = Path(F.copy(str(box.work), str(box.down / "backup"), "t")["to"])
    assert real_files(copy) == ["a.txt"]


def test_a_onedrive_style_reparse_point_is_not_taken_for_a_junction(tmp_path, monkeypatch):
    from backend.companion.platform import links

    (tmp_path / "d").mkdir()
    assert not links.is_junction(tmp_path / "d") and not links.is_junction(tmp_path / "missing")
    cloud = type("St", (), {"st_reparse_tag": 0x9000001A})()  # IO_REPARSE_TAG_CLOUD
    monkeypatch.setattr(links.os, "lstat", lambda p: cloud)
    assert not links.is_junction("anything")


def test_a_wildcard_does_not_step_through_a_junction(box):
    """work/*/x.txt: the folder names a * matches are real folders, never links out."""
    import ntpath

    own = box.work / "own"
    own.mkdir()
    (own / "secret.txt").write_text("mine", encoding="utf-8")
    ctx = type("Ctx", (), {"pm": ntpath, "gone": set()})()
    assert run._deep(str(box.work) + os.sep + "*" + os.sep + "secret.txt", ctx, read=True) == [str(own / "secret.txt")]


def test_the_disk_report_does_not_count_what_is_behind_one(box):
    from backend.companion.platform import walk

    junction(box.outside, box.home / "shortcut")  # one directly in home, one inside Downloads
    out = walk.disk_report(str(box.home), "win")
    assert "shortcut" not in [r["name"] for r in out["folders"]]
    assert walk.size(str(box.work), on_disk=False)["bytes"] == 4
    untouched(box)
