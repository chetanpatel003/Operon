"""Step l self-review: one way each tier-1/tier-2 verb could hurt someone, where no test stopped it yet
(docs/files-terminal-review.md lists every verb and its test)."""

from __future__ import annotations

import pytest
from PIL import Image
from pypdf import PdfWriter

from backend.companion.platform import apps, content, files as F, opener, system
from files_harness import approve, make_tree


def test_open_url_only_http_and_https():
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "smb://server/share", "ftp://x"):
        with pytest.raises(F.FilesError):
            opener.open_url(bad, "mac")


def test_an_app_name_that_matches_more_than_one_opens_none(monkeypatch):
    monkeypatch.setattr(apps, "_mac_apps", lambda: {"microsoftword": "/Applications/Microsoft Word.app",
                                                    "microsoftexcel": "/Applications/Microsoft Excel.app"})
    assert apps.find_app("microsoft", "mac") is None  # ambiguous: never a guess
    assert apps.find_app("word", "mac") == "/Applications/Microsoft Word.app"


def test_convert_never_overwrites_an_existing_file(tmp_path):
    make_tree(tmp_path, {"x.jpg": "KEEP"})
    Image.new("RGB", (4, 4)).save(tmp_path / "x.png")
    approve(tmp_path)
    out = content.image_convert(str(tmp_path / "x.png"), "jpg", "t")
    assert (tmp_path / "x.jpg").read_text() == "KEEP" and out["to"].endswith("x (2).jpg")


def test_merge_never_overwrites_its_output(tmp_path):
    for n in ("a.pdf", "b.pdf"):
        w = PdfWriter()
        w.add_blank_page(10, 10)
        with open(tmp_path / n, "wb") as fh:
            w.write(fh)
    (tmp_path / "out.pdf").write_text("KEEP")
    approve(tmp_path)
    out = content.pdf_merge([str(tmp_path / "a.pdf"), str(tmp_path / "b.pdf")], str(tmp_path / "out.pdf"), "t")
    assert (tmp_path / "out.pdf").read_text() == "KEEP" and out["to"].endswith("out (2).pdf")


def test_text_create_never_replaces_a_file(tmp_path):
    make_tree(tmp_path, {"ideas.md": "mine"})
    approve(tmp_path)
    with pytest.raises(F.FilesError, match="already there"):
        content.text_create(str(tmp_path / "ideas.md"), "new", "t")
    assert (tmp_path / "ideas.md").read_text() == "mine"


def test_changes_only_in_approved_folders(tmp_path):
    make_tree(tmp_path, {"notes.txt": "a"})  # not approved
    with pytest.raises(F.FilesError):
        content.text_append(str(tmp_path / "notes.txt"), "b", "t")
    with pytest.raises(F.FilesError):
        content.text_create(str(tmp_path / "new.txt"), "b", "t")
    assert (tmp_path / "notes.txt").read_text() == "a" and not (tmp_path / "new.txt").exists()


def test_process_rows_carry_names_and_numbers_only():
    rows = system.processes("memory", "", 5)["rows"]
    assert rows and all(set(r) <= {"name", "memory", "cpu", "count"} for r in rows)


@pytest.mark.parametrize("entry", ["../escape.txt", "/abs/escape.txt", "a/../../escape.txt"])
def test_unzip_never_writes_outside_its_folder(tmp_path, entry):
    import zipfile

    approve(tmp_path)
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("ok.txt", "fine")
        zf.writestr(entry, "escaped")
    with pytest.raises(F.FilesError, match="outside its folder"):
        F.unzip(str(z), None, "t")
    assert not (tmp_path.parent / "escape.txt").exists() and not (tmp_path / "evil").exists()


def test_unzip_skips_a_link_entry(tmp_path):
    import stat
    import zipfile

    approve(tmp_path)
    z = tmp_path / "link.zip"
    with zipfile.ZipFile(z, "w") as zf:
        info = zipfile.ZipInfo("keys")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/Users/demo/.ssh")
    with pytest.raises(F.FilesError):
        F.unzip(str(z), None, "t")
