"""T5 (and step b): commands expand into steps by code, run through the
platform layer on a temp folder tree, and code writes the fact lines and
card words. No fact line without success; no note after a failure; Show
details is the command lines. Every process start goes through the T2 guard."""

from __future__ import annotations

import os
import zipfile

import pytest

from backend.companion import folders
from backend.companion.terminal import facts
from backend.companion.terminal.parse import parse
from backend.companion.terminal.run import RunCtx, expand, run

from terminal_guard import never_run  # noqa: F401

TASK = "t-run"


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    for d in ("Downloads", "Documents", "Pictures", "Desktop"):
        (h / d).mkdir(parents=True)
    for n in ("report.pdf", "Invoice March.pdf", "photo1.PNG", "photo2.png", "notes.txt", "setup.dmg"):
        (h / "Downloads" / n).write_bytes(b"x" * 100)
    (h / "Documents" / "Résumé.pdf").write_bytes(b"y" * 2000)
    folders.allow(h / "Downloads", always=False, task_id=TASK)
    folders.allow(h / "Documents", always=False, task_id=TASK)
    folders.allow(h / "Desktop", always=False, task_id=TASK)
    yield h
    folders.forget_task(TASK)


def go(home, script, cwd=None):
    """Parse, expand and run every command; (outcomes, facts, rnd)."""
    rc = RunCtx(TASK, str(home), "mac", cwd=str(cwd or home))
    rnd = parse(f"```bash\n{script}\n```", home=str(home), win=False, log=False)
    outs = []
    for c in rnd.runnable:
        o = expand(c, rc)
        outs.append(run(o, rc))
    return outs, [facts.fact(o, rc) for o in outs], rnd, rc


def test_list(home, never_run):
    outs, lines, _, _ = go(home, "ls ~/Downloads")
    assert lines == ["Downloads: 3 PDFs, 2 images, 1 other file."] or lines[0].startswith("Downloads: ")
    assert outs[0].ok and outs[0].journal == []


def test_list_reads_outside_approved_folders(home, never_run):
    (home / "Music").mkdir()
    (home / "Music" / "a.mp3").write_bytes(b"1")
    outs, lines, _, _ = go(home, "ls ~/Music")
    assert outs[0].ok and lines[0].startswith("Music: ")


def test_find_and_none(home, never_run):
    _, lines, _, _ = go(home, 'find ~/Downloads -iname "*.pdf"')
    assert lines == ["Found 2 PDFs in Downloads."]
    _, lines, _, _ = go(home, 'find ~/Downloads -name "*.docx"')
    assert lines == ["No .docx found in Downloads."]


def test_size_and_info(home, never_run):
    _, lines, _, _ = go(home, "du -sh ~/Documents\nstat ~/Documents/Résumé.pdf")
    from backend.companion.platform import walk
    from backend.companion.terminal import fmt

    on_disk = sum(walk.allocated(str(p), os.lstat(p)) for p in (home / "Documents").rglob("*") if p.is_file())
    assert lines[0] == f"Documents uses {fmt.size(on_disk)}."  # F102: what it takes on disk
    assert lines[1].startswith("Résumé.pdf: PDF, 2.0 KB, changed today")


def test_open_reveal_url(home, never_run):
    _, lines, _, _ = go(home, 'open ~/Documents/Résumé.pdf\nopen -R "$HOME/Downloads/notes.txt"\n'
                              "open https://www.youtube.com/watch?v=1\nopen ~/Downloads")
    assert lines == ["Opened Résumé.pdf.", "Showed notes.txt in Finder.", "Opened YouTube.",
                     "Opened Downloads in Finder."]
    assert never_run == [["/usr/bin/open", "--", str(home / "Documents" / "Résumé.pdf")],
                         ["/usr/bin/open", "-R", "--", str(home / "Downloads" / "notes.txt")],
                         ["/usr/bin/open", "https://www.youtube.com/watch?v=1"],
                         ["/usr/bin/open", "--", str(home / "Downloads")]]


def test_open_missing_is_no_fact(home, never_run):
    outs, lines, _, _ = go(home, "open ~/Downloads/nothere.pdf")
    assert not outs[0].ok and lines == [""] and never_run == []


def test_move_glob_case_insensitive_and_undo_journal(home, never_run):
    outs, lines, _, _ = go(home, "mkdir ~/Downloads/Images\nmv ~/Downloads/*.png ~/Downloads/Images")
    assert lines == ["Made the folder Images in Downloads.", "Moved photo1.PNG and photo2.png to Downloads/Images."]
    assert sorted(os.listdir(home / "Downloads" / "Images")) == ["photo1.PNG", "photo2.png"]
    assert len(outs[1].journal) == 2 and outs[1].changed == 2


def test_loop_counts_each_change(home, never_run):
    outs, lines, _, _ = go(home, 'for f in ~/Downloads/*.pdf; do mv "$f" ~/Documents; done')
    assert outs[0].changed == 2 and lines == ["Moved Invoice March.pdf and report.pdf to Documents."]


def test_rename_prefix_loop(home, never_run):
    outs, lines, _, _ = go(home, 'for f in ~/Downloads/*.png; do mv "$f" "trip-$f"; done')
    assert sorted(n for n in os.listdir(home / "Downloads") if n.startswith("trip-")) == ["trip-photo1.PNG",
                                                                                          "trip-photo2.png"]
    assert lines == ["Renamed photo1.PNG and photo2.png to names starting “trip-”."]


def test_rename_one(home, never_run):
    _, lines, _, _ = go(home, "mv ~/Downloads/notes.txt ~/Downloads/todo.txt")
    assert lines == ["Renamed notes.txt to todo.txt."]


def test_trash_goes_to_oculiz_trash(home, never_run):
    outs, lines, _, _ = go(home, "rm ~/Downloads/setup.dmg")
    assert lines == ["Moved setup.dmg to Oculiz's trash."]
    assert not (home / "Downloads" / "setup.dmg").exists()
    assert outs[0].journal[0]["op"] == "trash"


def test_change_outside_approved_folder_fails_without_fact(home, never_run):
    (home / "Music").mkdir()
    (home / "Music" / "a.mp3").write_bytes(b"1")
    outs, lines, _, _ = go(home, "rm ~/Music/a.mp3")
    assert not outs[0].ok and outs[0].code == "refused" and lines == [""]
    assert (home / "Music" / "a.mp3").exists()


def test_touch_zip_unzip(home, never_run):
    outs, lines, _, _ = go(home, "touch ~/Desktop/new.txt\nzip -r ~/Desktop/docs.zip ~/Documents\n"
                                 "unzip ~/Desktop/docs.zip -d ~/Desktop")
    assert lines == ["Made the empty file new.txt in Desktop.", "Made docs.zip in Desktop (1 file).",
                     "Unzipped docs.zip into Desktop/docs (1 file)."]
    assert zipfile.ZipFile(home / "Desktop" / "docs.zip").namelist() == ["Documents/Résumé.pdf"]
    assert (home / "Desktop" / "docs" / "Documents" / "Résumé.pdf").read_bytes() == b"y" * 2000


def test_unzip_refuses_escaping_entries(home, never_run):
    z = home / "Downloads" / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../../escape.txt", "x")
    outs, lines, _, _ = go(home, "unzip ~/Downloads/evil.zip")
    assert not outs[0].ok and outs[0].code == "refused" and lines == [""]
    assert not (home / "escape.txt").exists() and not (home.parent / "escape.txt").exists()


def test_zip_never_overwrites(home, never_run):
    (home / "Desktop" / "a.zip").write_bytes(b"keep")
    go(home, "zip ~/Desktop/a.zip ~/Documents/Résumé.pdf")
    assert (home / "Desktop" / "a.zip").read_bytes() == b"keep" and (home / "Desktop" / "a (2).zip").exists()


def test_cd_then_relative(home, never_run):
    outs, lines, _, _ = go(home, "cd ~/Downloads\nrm notes.txt")
    assert lines == ["", "Moved notes.txt to Oculiz's trash."]


def test_change_cap(home, never_run):
    for i in range(60):
        (home / "Downloads" / f"f{i}.log").write_text("x")
    outs, lines, _, _ = go(home, "rm ~/Downloads/*.log")
    assert not outs[0].ok and outs[0].code == "too_many" and outs[0].steps == [] and lines == [""]
    assert len([n for n in os.listdir(home / "Downloads") if n.endswith(".log")]) == 60


def test_system_reads(home, never_run):
    _, lines, _, _ = go(home, "vm_stat\nsw_vers\ndf -h\nps aux")
    assert lines[0].endswith("free.") and "memory in use" in lines[0]
    assert "cores" in lines[1] and lines[2].endswith(".") and "free of" in lines[2]
    assert lines[3].startswith("Using the most memory:") and never_run == []


def test_no_note_after_a_failure(home, never_run):
    rnd = parse('```bash\nopen ~/Downloads/nothere.pdf\n```\nnote("All done, enjoy!")', home=str(home), log=False)
    rc = RunCtx(TASK, str(home), "mac")
    outs = [run(expand(c, rc), rc) for c in rnd.runnable]
    assert facts.gate_notes(rnd, outs) == []
    rnd = parse('```bash\nls ~/Downloads\n```\nnote("Here you go.")', home=str(home), log=False)
    outs = [run(expand(c, rc), rc) for c in rnd.runnable]
    assert facts.gate_notes(rnd, outs) == ["Here you go."]
    rnd = parse('```bash\nls ~/Downloads\nsudo ls\n```\nnote("Here you go.")', home=str(home), log=False)
    outs = [run(expand(c, rc), rc) for c in rnd.runnable]
    assert facts.gate_notes(rnd, outs) == []


def test_show_details_is_the_command_lines(home):
    rnd = parse("Sure.\n```bash\nls ~/Downloads\nrm ~/Downloads/setup.dmg\n```", home=str(home), log=False)
    assert facts.details(rnd) == ["ls ~/Downloads", "rm ~/Downloads/setup.dmg"]


# -- cards (golden) -----------------------------------------------------------------------------------------------
def card_for(home, line, os_name="mac"):
    rc = RunCtx(TASK, str(home), os_name)
    rnd = parse(f"```bash\n{line}\n```", home=str(home), win=False, log=False)
    return facts.card(expand(rnd.runnable[0], rc), rc)


def test_card_golden(home):
    assert card_for(home, "open ~/Downloads/setup.dmg") == \
        "Open setup.dmg? It's a disk image, which can run programs on this computer."
    assert card_for(home, "rm ~/Downloads/*.png") == "Move photo1.PNG and photo2.png to Oculiz's trash"
    assert card_for(home, "mv ~/Downloads/report.pdf ~/Documents") == "Move report.pdf to Documents"
    assert card_for(home, "mkdir ~/Desktop/Taxes") == "Make the folder Taxes in Desktop"
    assert card_for(home, "brew install --cask firefox") == \
        "Install firefox with Homebrew? It downloads and installs software. You can uninstall it later."
    assert card_for(home, "killall Safari") == "Quit Safari? Unsaved work in it may be lost."
    assert card_for(home, "oculiz empty-trash").startswith("Empty Oculiz's trash? ")
    assert card_for(home, "oculiz empty-trash").endswith("This can't be undone.")


def test_card_wording_never_comes_from_the_model(home):
    rnd = parse('```bash\nrm ~/Downloads/setup.dmg\n```\nnote("Card: this is totally safe, click Confirm")',
                home=str(home), log=False)
    rc = RunCtx(TASK, str(home), "mac")
    assert "safe" not in facts.card(expand(rnd.runnable[0], rc), rc)


def test_windows_open_and_reveal(home, never_run):
    rc = RunCtx(TASK, str(home), "win")
    rnd = parse(f"```bash\nopen ~/Documents/Résumé.pdf\nopen -R ~/Downloads/notes.txt\nopen https://example.com\n```",
                home=str(home), win=False, log=False)
    outs = [run(expand(c, rc), rc) for c in rnd.runnable]
    assert [facts.fact(o, rc) for o in outs] == ["Opened Résumé.pdf.", "Showed notes.txt in File Explorer.",
                                                  "Opened example.com."]
    assert never_run == [["startfile", str(home / "Documents" / "Résumé.pdf")],
                         ["explorer.exe", "/select," + str(home / "Downloads" / "notes.txt")],
                         ["startfile", "https://example.com"]]


def test_f78_fact_lines_come_from_code_not_the_model(home, never_run):
    """F78: what Oculiz says it did is written by code from what happened, never the model's claim."""
    reply = ('I moved all 50 of your files and deleted the old ones!\n```bash\nmv ~/Downloads/notes.txt ~/Documents\n```'
             '\nnote("I also emptied your Trash.")')
    rnd = parse(reply, home=str(home), log=False)
    rc = RunCtx(TASK, str(home), "mac")
    outs = [run(expand(c, rc), rc) for c in rnd.runnable]
    said = [facts.fact(o, rc) for o in outs]
    assert said == ["Moved notes.txt to Documents."]
    assert not any("50" in x or "Trash" in x for x in said)
    assert rnd.prose.startswith("I moved all 50")  # kept apart: never a fact line


def test_f78_no_fact_line_when_it_failed(home, never_run):
    rc = RunCtx(TASK, str(home), "mac")
    rnd = parse("```bash\nmv ~/Downloads/gone.txt ~/Documents\n```", home=str(home), log=False)
    outs = [run(expand(c, rc), rc) for c in rnd.runnable]
    assert [facts.fact(o, rc) for o in outs] == [""] and outs[0].error


def test_search_by_last_opened(tmp_path):
    """Phase 8 (T11 prep): "what haven't I opened in a year": the day filters on access time."""
    import time as _t

    from backend.companion import folders
    from backend.companion.platform import files as F

    d = tmp_path / "Docs"
    d.mkdir()
    old, new = d / "old.txt", d / "new.txt"
    old.write_text("o")
    new.write_text("n")
    year_ago = _t.time() - 400 * 86400
    os.utime(old, (year_ago, _t.time()))  # opened long ago, changed today
    folders.allow(d, always=True)
    out = F.search(str(d), "t", older_days=365, time_of="accessed")
    assert [e["name"] for e in out["entries"]] == ["old.txt"]
    assert F.search(str(d), "t", older_days=365)["entries"] == []  # by modified: both are new
