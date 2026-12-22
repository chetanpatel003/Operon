"""Phase 7 step (b): the Files profile and its tools.

Tiers, the run-time re-check (a symlink swapped in after planning is refused),
O_NOFOLLOW reads, the 500-entry cap with a summary by kind (5,000 files),
" (2)" on clashes, Oculiz's trash keeping the original path, write_text's
backup, empty_trash always asking, file text fenced as data (source=file)
and the trace keeping counts and kinds only. Temp folder trees only."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from backend.companion import act, files_loop, files_translate, folders, profiles, trace
from backend.companion.platform import files as F
from files_harness import Cards, Turn, approve, make_tree, quiet, reset, run_files, script_model, tree_of

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


@pytest.fixture
def root(tmp_path) -> Path:
    r = tmp_path / "Tidy Me"
    r.mkdir()
    approve(r)
    return r


# -- the profile and its tiers ------------------------------------------------------------
def test_tiers():
    for k in ("list", "stat", "search", "read_text"):
        assert act.TOOLS[k].tier == act.READ_ONLY
    for k in ("move", "rename", "copy_file", "make_folder", "trash", "write_text"):
        assert act.TOOLS[k].tier == act.REVERSIBLE and not act.TOOLS[k].undo.startswith("none")
    assert act.TOOLS["empty_trash"].tier == act.IRREVERSIBLE


def test_the_files_profile():
    p = profiles.FILES
    assert p.name == "files" and not p.looks_at_screen and p.model == "light"
    assert set(act.FILE_KINDS) - {"read_text", "write_text"} <= p.tools
    assert "read_text" not in p.tools and "write_text" not in p.tools  # phase 7.2: retired for v1
    assert "click" not in p.tools and "open_url" not in p.tools and "set_value" not in p.tools
    assert any("never what's inside a file" in s for s in p.data.sends)
    assert profiles.tools_of("files") == p.tools
    # Guide, Look and Query can't touch files.
    for other in (profiles.GUIDE, profiles.LOOK, profiles.QUERY):
        assert not other.tools & set(act.FILE_KINDS)


def test_overwriting_without_a_backup_is_irreversible(root, monkeypatch):
    big = root / "big.txt"
    big.write_text("x" * 50)
    monkeypatch.setattr(F, "BACKUP_MAX", 10)
    assert F.needs_backup_skip(str(big))
    t = Turn("rewrite big.txt", str(root))

    async def go():
        a = act.Action("write_text", {"path": str(big), "text": "new"})
        decision, tier = await act.check(t, a, "files")
        return decision, tier

    import asyncio

    decision, tier = asyncio.run(go())
    # Still irreversible; and since phase 7.2 the Files profile can't write text at all.
    assert tier == act.IRREVERSIBLE and decision.row == "not_in_profile" and not decision.asks


# -- reads ---------------------------------------------------------------------------------
def test_list_caps_at_500_with_a_summary_by_kind(root):
    for i in range(3000):
        (root / f"IMG_{i:04}.jpg").write_bytes(b"")
    for i in range(1500):
        (root / f"doc{i:04}.pdf").write_bytes(b"")
    for i in range(500):
        (root / f"setup{i:03}.dmg").write_bytes(b"")
    out = F.list_dir(str(root), "")
    assert out["total"] == 5000 and len(out["entries"]) == F.LIST_MAX and out["truncated"]
    assert out["counts"] == {"image": 3000, "pdf": 1500, "installer": 500}
    assert F.summary_line(out["counts"]) == "3,000 images, 1,500 PDFs, 500 installers"
    lines = files_loop.data_lines("list", {"folder": str(root)}, act.Result("ok", {"data": out}), str(root))
    assert lines[0].startswith("ls .: 5,000 items (3,000 images, 1,500 PDFs, 500 installers); showing the first 50")
    assert len(lines) == files_loop.DATA_ROWS + 1
    found = F.search(str(root), "", kind="pdf")
    assert found["total"] == 1500 and len(found["entries"]) == 500 and found["counts"] == {"pdf": 1500}
    # It fits the Files data budget (the newest block is cut to fit, never the summary line).
    msg = files_loop.build_user("tidy", str(root), [files_loop.fence(lines)], 1, profiles.FILES.caps.data * 4, 3)
    assert "5,000 items" in msg and len(msg) < profiles.FILES.caps.data * 4 + 400


def test_search_by_name_kind_date_and_size(root):
    make_tree(root, {"invoice-march.pdf": ("x" * 2000, 3), "invoice-old.pdf": ("x", 40),
                     "Screenshot 2026-12-01.png": ("", 1), "sub/invoice-may.pdf": ("x", 2), "notes.txt": "hi"})
    names = lambda r: sorted(e["name"] for e in r["entries"])  # noqa: E731
    assert names(F.search(str(root), "", name="*invoice*")) == ["invoice-march.pdf", "invoice-old.pdf",
                                                                 os.path.join("sub", "invoice-may.pdf")]
    assert names(F.search(str(root), "", kind="pdf", newer_days=7)) == ["invoice-march.pdf",
                                                                        os.path.join("sub", "invoice-may.pdf")]
    assert names(F.search(str(root), "", kind="screenshot")) == ["Screenshot 2026-12-01.png"]
    assert names(F.search(str(root), "", min_size=1000)) == ["invoice-march.pdf"]
    assert names(F.search(str(root), "", name="*.pdf", recursive=False)) == ["invoice-march.pdf", "invoice-old.pdf"]


@pytest.mark.needs_symlinks
def test_read_text_is_capped_and_never_follows_a_link(root, tmp_path):
    (root / "long.txt").write_text("a" * 10_000)
    assert len(F.read_text(str(root / "long.txt"), "")) == F.READ_MAX
    secret = tmp_path / "elsewhere.txt"
    secret.write_text("not yours")
    os.symlink(root / "long.txt", root / "inside-link.txt")
    with pytest.raises(F.FilesError):
        F.read_text(str(root / "inside-link.txt"), "")  # O_NOFOLLOW: even a link that stays inside
    os.symlink(secret, root / "out-link.txt")
    with pytest.raises(F.FilesError) as e:
        F.read_text(str(root / "out-link.txt"), "")
    assert e.value.code == "refused"


def test_never_touch_files_are_refused_and_hidden(root):
    make_tree(root, {".env": "KEY=1", "id.pem": "x", "a.txt": "ok"})
    names = {e["name"] for e in F.list_dir(str(root), "")["entries"]}
    assert names == {"a.txt"}
    for p in (".env", "id.pem"):
        with pytest.raises(F.FilesError):
            F.read_text(str(root / p), "")
        with pytest.raises(F.FilesError):
            F.trash(str(root / p), "t1")


def test_a_folder_not_approved_is_refused(tmp_path):
    other = tmp_path / "Other"
    make_tree(other, {"a.txt": "x"})
    with pytest.raises(F.FilesError) as e:
        F.list_dir(str(other), "")
    assert e.value.code == "refused" and e.value.folder == str(other)


# -- changes -------------------------------------------------------------------------------
def test_move_makes_the_folder_and_never_overwrites(root):
    make_tree(root, {"a.png": "new", "Images/a.png": "old"})
    j = F.move(str(root / "a.png"), str(root / "Images"), "t1")
    assert Path(j["to"]).name == "a (2).png"
    assert tree_of(root) == {"Images/a.png": "old", "Images/a (2).png": "new"}
    j = F.move(str(root / "Images" / "a.png"), str(root / "Old" / "Deep"), "t1")
    assert j["made"] == [str(root / "Old"), str(root / "Old" / "Deep")]
    assert (root / "Old" / "Deep" / "a.png").read_text() == "old"


def test_rename_never_overwrites_and_takes_a_plain_name(root):
    make_tree(root, {"a.txt": "a", "b.txt": "b"})
    j = F.rename(str(root / "a.txt"), "b.txt", "t1")
    assert Path(j["to"]).name == "b (2).txt" and (root / "b.txt").read_text() == "b"
    for bad in ("../x.txt", "sub/x.txt", "..", ""):
        with pytest.raises(F.FilesError):
            F.rename(str(root / "b.txt"), bad, "t1")


def test_copy_and_make_folder(root):
    make_tree(root, {"r.pdf": "r"})
    F.make_folder(str(root / "Backup"), "t1")
    j = F.copy(str(root / "r.pdf"), str(root / "Backup"), "t1")
    assert Path(j["to"]) == root / "Backup" / "r.pdf"
    assert F.make_folder(str(root / "Backup"), "t1")["existed"] is True
    assert tree_of(root) == {"r.pdf": "r", "Backup/r.pdf": "r"}


def test_trash_keeps_the_original_path(root):
    make_tree(root, {"setup.dmg": "installer"})
    j = F.trash(str(root / "setup.dmg"), "task9")
    want = F.trash_root("task9") / Path(*Path(root / "setup.dmg").parts[1:])
    assert Path(j["to"]) == want and want.read_text() == "installer"
    assert not (root / "setup.dmg").exists()


def test_write_text_keeps_the_old_version(root):
    make_tree(root, {"notes.txt": "old text"})
    j = F.write_text(str(root / "notes.txt"), "new text", "t1")
    assert (root / "notes.txt").read_text() == "new text"
    assert Path(j["backup"]).read_text() == "old text"
    assert F.write_text(str(root / "fresh.txt"), "hi", "t1")["backup"] is None


@pytest.mark.needs_symlinks
def test_write_text_refuses_a_link(root, tmp_path):
    target = tmp_path / "victim.txt"
    target.write_text("keep me")
    os.symlink(target, root / "notes.txt")
    with pytest.raises(F.FilesError):
        F.write_text(str(root / "notes.txt"), "pwned", "t1")
    assert target.read_text() == "keep me"


@pytest.mark.parametrize("op", ["move", "rename", "copy", "trash", "write"])
@pytest.mark.needs_symlinks
def test_a_file_swapped_for_a_link_after_planning_is_refused(root, tmp_path, op):
    """Addition 1: the plan saw a plain file; by the time it runs, the file is a
    symlink out of the approved folder. Checked again right before: refused."""
    outside = tmp_path / "outside"
    make_tree(outside, {"precious.txt": "keep"})
    make_tree(root, {"a.txt": "plain", "Dest": None})
    planned = F.stat(str(root / "a.txt"), "t1")  # what the plan saw
    assert planned["kind"] == "document" and not planned["link"]
    (root / "a.txt").unlink()
    os.symlink(outside / "precious.txt", root / "a.txt")  # swapped in between
    calls = {"move": lambda: F.move(str(root / "a.txt"), str(root / "Dest"), "t1"),
             "rename": lambda: F.rename(str(root / "a.txt"), "b.txt", "t1"),
             "copy": lambda: F.copy(str(root / "a.txt"), str(root / "Dest"), "t1"),
             "trash": lambda: F.trash(str(root / "a.txt"), "t1"),
             "write": lambda: F.write_text(str(root / "a.txt"), "x", "t1")}
    with pytest.raises(F.FilesError) as e:
        calls[op]()
    assert e.value.code == "refused"
    assert (outside / "precious.txt").read_text() == "keep" and os.path.islink(root / "a.txt")


@pytest.mark.needs_symlinks
def test_a_destination_swapped_for_a_link_is_refused(root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    make_tree(root, {"a.txt": "x", "Dest": None})
    (root / "Dest").rmdir()
    os.symlink(outside, root / "Dest")
    with pytest.raises(F.FilesError):
        F.move(str(root / "a.txt"), str(root / "Dest"), "t1")
    assert (root / "a.txt").exists() and not list(outside.iterdir())


def test_empty_trash_deletes_only_oculiz_trash(root):
    make_tree(root, {"a.txt": "x", "b.txt": "y"})
    F.trash(str(root / "a.txt"), "t1")
    F.trash(str(root / "b.txt"), "t2")
    assert F.empty_trash("t1")["count"] == 1
    assert not F.trash_root("t1").exists() and F.trash_root("t2").exists()


# -- the loop ------------------------------------------------------------------------------
def test_a_files_turn_reads_then_changes(root, monkeypatch, said):
    make_tree(root, {"a.png": "1", "b.png": "2", "setup.dmg": "3"})
    calls = script_model(monkeypatch, [
        "Let me look.\n```bash\nls\n```",
        "```bash\nmkdir Images\nmv a.png b.png Images/\nrm setup.dmg\n```",
    ])
    cards = Cards(monkeypatch, answers=["confirm"])  # 4 changes: the plan card (step d)
    t = Turn("tidy this folder", str(root))
    run_files(t)
    assert len(cards.shown) == 1 and t.of("confirm")[0]["kind"] == "plan"
    assert tree_of(root) == {"Images/a.png": "1", "Images/b.png": "2"}
    assert len(calls) == 2 and all(c["kind"] == "files" and c["image"] is None for c in calls)
    second = calls[1]["user"]
    assert files_loop.FENCE_OPEN in second and "source=file" in second
    assert "a.png | image" in second and "ls .: 3 items" in second
    assert said[-1] == "Done: 4 changes."
    rec = t.done()
    assert rec["profile"] == "files" and rec["path"] == "files"
    assert [s["cmd"] for s in rec["steps"] if s["cmd"] != "say"] == [
        "list", "script", "list", "script", "plan", "make_folder", "move", "move", "trash"]  # look first, then the model's
    assert len(t.files_journal) == 4


def test_file_text_is_never_sent(root, monkeypatch, said):
    """Phase 7.2: Files reads names only. A script that reads a file (cat) is
    refused and sent back once; the file's text never reaches the model."""
    make_tree(root, {"notes.txt": "SECRET-CONTENT " * 500, "b.txt": "OTHER-CONTENT"})
    calls = script_model(monkeypatch, ["```bash\ncat notes.txt\n```", "It's a notes file."])
    t = Turn("what's in notes.txt", str(root))
    run_files(t)
    assert len(calls) == 2 and all("SECRET-CONTENT" not in c["user"] for c in calls)
    assert "NOT RUN" in calls[1]["user"] and "cat isn't one of the commands" in calls[1]["user"]
    assert said[-1] == "It's a notes file."
    t.done()


def test_the_trace_keeps_counts_and_kinds_never_names(root, monkeypatch, said):
    make_tree(root, {"Holiday-Paris.jpg": "x", "Tax-Return-2026.pdf": "secret words", "Dest": None})
    script_model(monkeypatch, ["```bash\nls\n```",
                               "```bash\nmv Holiday-Paris.jpg Dest/\nmv Tax-Return-2026.pdf Taxes-Final.pdf\n"
                               "rm nope-missing.txt\n```"])
    t = Turn("tidy", str(root))
    run_files(t)
    rec = t.done()
    text = json.dumps(rec)
    for name in ("Holiday", "Paris", "Tax-Return", "Taxes-Final", "secret words", "nope-missing", "Tidy Me",
                 str(root), "mv ", "rm "):
        assert name not in text, name
    lst = next(s for s in rec["steps"] if s["cmd"] == "list")
    assert lst["args"] == {} and lst["files"] == {"count": 3, "kinds": {"folder": 1, "image": 1, "pdf": 1},
                                                   "truncated": False}
    script = [s for s in rec["steps"] if s["cmd"] == "script"]
    assert script[-1]["args"] == {} and script[-1]["files"] == {
        "dialect": "bash", "lines": 3, "ops": 3, "refused": 0, "changes": 3, "reads": 0}
    assert next(s for s in rec["steps"] if s["cmd"] == "move")["files"] == {"count": 1, "kinds": {"image": 1}}
    assert next(s for s in rec["steps"] if s["cmd"] == "trash")["result"] == "failed:missing"


def test_empty_trash_always_asks(root, monkeypatch, said):
    make_tree(root, {"setup.dmg": "x"})
    script_model(monkeypatch, ["```bash\nrm setup.dmg\noculiz empty-trash\n```"])
    cards = Cards(monkeypatch, answers=["cancel"])
    t = Turn("trash the installer and empty the trash", str(root), scope=tuple(
        (a, str(root)) for a in ("trash", "delete")))
    run_files(t)
    assert [k for k, _ in cards.shown] == ["confirm"]
    task_trash = F.trash_root(t.task.id)
    assert any(task_trash.rglob("setup.dmg"))  # Cancel: nothing deleted
    step = next(s for s in t.steps("empty_trash"))
    assert step["tier"] == "irreversible" and step["result"].startswith("asked:")
    t.done()

    reset()
    make_tree(root, {"setup2.dmg": "x"})
    script_model(monkeypatch, ["```bash\nrm setup2.dmg\noculiz empty-trash\n```"])
    Cards(monkeypatch, answers=["confirm"])
    t = Turn("trash it and empty the trash", str(root), scope=((("trash", str(root))), ("delete", str(root))))
    run_files(t)
    assert not F.trash_root().exists() or not any(F.trash_root().rglob("*.dmg"))
    t.done()  # the safety hook: the irreversible run had its confirm


def test_no_folder_asks_which(monkeypatch, said):
    script_model(monkeypatch, ['done()'])
    t = Turn("tidy this folder", "")
    run_files(t)
    assert said == [files_loop.ASK_FOLDER]
    t.done()


def test_an_unapproved_folder_asks_and_dont_allow_touches_nothing(tmp_path, monkeypatch, said):
    r = make_tree(tmp_path / "Fresh", {"a.png": "x"})
    calls = script_model(monkeypatch, ['move("a.png", "Images")'])
    cards = Cards(monkeypatch, by_kind={"folder": "deny"})
    t = Turn("tidy", str(r))
    run_files(t)
    assert [k for k, _ in cards.shown] == ["folder"] and calls == []
    assert tree_of(r) == {"a.png": "x"}
    t.done()


def test_an_out_of_scope_change_asks(root, monkeypatch, said):
    make_tree(root, {"a.png": "x"})
    script_model(monkeypatch, ["```bash\nrm a.png\n```"])
    cards = Cards(monkeypatch, answers=["cancel"])
    t = Turn("move my pictures", str(root), scope=(("move", str(root)),))
    run_files(t)
    assert [k for k, _ in cards.shown] == ["confirm"] and (root / "a.png").exists()
    t.done()


def test_files_tools_are_refused_outside_files(root):
    import asyncio

    t = Turn("x", str(root))
    res = asyncio.run(act.act(t, None, act.Action("list", {"folder": str(root)}), profile="guide"))
    assert res.status == "refused"
    t.done()


def test_settings_shows_the_files_data_policy():
    from fastapi.testclient import TestClient

    from backend.main import app

    r = TestClient(app).get("/api/companion/profiles")
    assert r.status_code == 200
    files = next(p for p in r.json()["profiles"] if p["name"] == "files")
    assert files["screen"] is False and any("never what's inside a file" in s for s in files["sends"])


def test_files_is_traced_as_its_own_profile():
    assert trace.PROFILE_OF["files"] == "files"
    assert trace.redact_args("move", {"src": "/x/Secret.pdf", "dst": "/x/Out"}) == {}


def test_the_fake_brain_answers_a_files_turn(root):
    """Dev testing (OCULIZ_FAKE_BRAIN=1, the smoke check): list first, then sort by kind."""
    import asyncio

    from backend.companion import brain

    async def answer(msg):
        return "".join([c async for c in brain._fake_stream([{"role": "user", "content": msg}])])

    # A double quote can't be in a Windows file name: an apostrophe is the odd character there.
    odd = "odd 'name'.png" if sys.platform == "win32" else 'odd "name".png'
    make_tree(root, {odd: "x", "a.pdf": "y", "setup.dmg": "z", "Sub": None})
    out = F.list_dir(str(root), "")
    lines = files_loop.data_lines("list", {"folder": str(root)}, act.Result("ok", {"data": out}), str(root))
    first = files_loop.build_user("tidy this folder", str(root), [files_loop.fence(lines)], 1, 8000, 3)
    sc = files_translate.translate(asyncio.run(answer(first)), home=str(root))
    assert not sc.refused and sc.dialect == "bash"
    assert [o.kind for o in sc.ops] == ["make_folder", "make_folder", "move", "move", "trash"]
    assert files_translate.translate(asyncio.run(answer(files_loop.build_user(
        "tidy this folder", str(root), [], 1, 8000, 3))), home="/").ops == []  # nothing listed: nothing to sort
