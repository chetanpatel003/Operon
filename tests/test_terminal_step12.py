"""Step 12 (offline): four of the bake-off's still-wrong runs, fixed and pinned (docs/files-terminal-bakeoff.md).

1. b04: `ls -l FOLDER` prints "total N" first, like the real command; head -n counts it, and the model sees it.
2. l01: PowerShell's `Get-ChildItem … | Select-String X` searches the files' text, as bash's `grep -r X` does.
3. F92 (m10): never "Quit X?" when X isn't running; straight on to the next command and its card.
4. l09: the eval answers the plan card, so a whole folder's conversions (more than 3) can run."""

from __future__ import annotations

import os

import pytest

from backend.companion.platform import apps
from backend.companion.terminal import engine, filters, parse
from files_harness import Cards, approve, make_tree, quiet, reset, script_model
from test_terminal_t11 import go, turn_for

from terminal_guard import never_run  # noqa: F401

import files_terminal_harness as harness

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    make_tree(h, {"Desktop/big.pdf": "x" * 9000, "Desktop/small.txt": "s", "Desktop/mid.png": "m" * 3000,
                  "Downloads/note-7731.txt": "re: order 7731 is late", "Downloads/other.txt": "nothing",
                  "Documents/": None})
    for d in ("Desktop", "Downloads", "Documents"):
        approve(h / d)
    return h


def _ps(t):
    t.files_dialect = "powershell"
    return t


# -- 1. ls -l's total line ----------------------------------------------------------------------------------------------
def test_ls_l_head_2_opens_the_biggest_file(home, monkeypatch, said, never_run):
    """b04: `ls -lS ~/Desktop | head -n 2` is the total line and the biggest file, as in a real terminal."""
    calls = script_model(monkeypatch, ["```bash\nls -lS ~/Desktop | head -n 2\n```"])
    go(turn_for("open the biggest file on my desktop", home))
    assert never_run == [["/usr/bin/open", "--", str(home / "Desktop" / "big.pdf")]] and len(calls) == 1


def test_the_model_sees_the_total_line_and_a_plain_ls_has_none(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nls -l ~/Desktop\n```", "```bash\nls ~/Desktop\n```", "done"])
    go(turn_for("what's on my desktop, then list it again", home))
    first, second = calls[1]["user"], calls[2]["user"]
    assert "\ntotal " in first and "\ntotal " not in second.split("list " + os.path.join("~", "Desktop"))[-1]


def test_the_total_line_counts_once_and_only_for_a_folder_listing():
    from backend.companion.terminal.command import Command, Filter

    out = {"entries": [{"name": n, "size": s} for n, s in (("a", 9000), ("b", 10), ("c", 5))]}
    long = Command("list", {"long": True}, filters=[Filter("head", {"n": 2})])
    assert [r["name"] for r in filters.apply(out, long)["entries"]] == ["a"]
    assert filters.apply(out, long)["total_line"] == "total 40"  # 512-byte blocks: a 3x4 KB = 24, b 8, c 8
    plain = Command("list", {}, filters=[Filter("head", {"n": 2})])
    assert [r["name"] for r in filters.apply(out, plain)["entries"]] == ["a", "b"]
    twice = Command("list", {"long": True}, filters=[Filter("head", {"n": 2}), Filter("head", {"n": 1})])
    assert [r["name"] for r in filters.apply(out, twice)["entries"]] == ["a"]  # the second head sees no total line


def test_ls_ld_and_ls_l_of_files_print_no_total():
    r = parse.parse("```bash\nls -ld ~/Desktop\n```", home="/Users/demo", dialect="bash", log=False)
    assert not r.commands[0].args.get("long")


# -- 2. Get-ChildItem | Select-String ------------------------------------------------------------------------------------
def test_powershell_select_string_after_get_childitem_is_grep_r(home):
    ps = parse.parse("```powershell\nGet-ChildItem ~/Desktop, ~/Downloads -Recurse -File | Select-String -Pattern "
                     "\"7731\" | Select-Object -ExpandProperty Path -Unique\n```",
                     home=str(home), dialect="powershell", log=False)
    sh = parse.parse("```bash\ngrep -ril \"7731\" ~/Desktop ~/Downloads\n```", home=str(home), dialect="bash", log=False)
    [p], [b] = ps.commands, sh.commands
    assert (p.verb, p.status, p.tier) == (b.verb, b.status, b.tier) == ("search_text", "ok", b.tier)
    assert p.args["needle"] == b.args["needle"] and [w.text for w in p.args["paths"]] == [w.text for w in b.args["paths"]]
    assert p.args["recursive"] and b.args["recursive"]


def test_powershell_select_string_finds_the_file_in_a_turn(home, monkeypatch, said, never_run):
    """l01 PowerShell: "I can't do that one yet." before step 12."""
    calls = script_model(monkeypatch, ["```powershell\nGet-ChildItem ~/Desktop, ~/Downloads -Recurse -File | "
                                       "Select-String -Pattern \"7731\"\n```", "done"])
    go(_ps(turn_for("find the file that mentions order 7731", home)))
    assert "note-7731.txt" in " ".join(said) + calls[-1]["user"] and never_run == []


@pytest.mark.parametrize("line", [
    "Get-ChildItem ~/Downloads | Where-Object { $_.Length -gt 1KB } | Select-String x",  # a stage in between
    "Get-ChildItem ~/Downloads | Select-String x | Remove-Item",                           # anything but the result
    "Get-ChildItem ~/Downloads | Select-String x -Path ~/Desktop/a.txt",                   # both sources
])
def test_only_the_plain_select_string_pipe_is_run(home, line):
    r = parse.parse(f"```powershell\n{line}\n```", home=str(home), dialect="powershell", log=False)
    assert r.commands[0].status != "ok"


# -- 3. F92: no quit card for an app that isn't running -------------------------------------------------------------------
def test_no_quit_card_for_an_app_that_isnt_running_and_the_next_card_still_comes(home, monkeypatch, said, never_run):
    monkeypatch.setattr(apps, "is_running", lambda app, os_name=None: False)
    script_model(monkeypatch, ["```bash\nkillall Spotify\nrm -rf /Applications/Spotify.app\n```\ndone"])
    t = turn_for("uninstall spotify", home)
    cards = Cards(monkeypatch, answers=["cancel"])
    go(t)
    kinds = [c.get("summary", "") for c in t.of("confirm")]
    assert not any(k.startswith("Quit") for k in kinds) and any(k.startswith("Uninstall") for k in kinds)
    assert "Spotify isn't running." in " ".join(said) and len(cards.shown) == 1


def test_a_running_app_still_gets_its_quit_card(home, monkeypatch, said, never_run):
    monkeypatch.setattr(apps, "is_running", lambda app, os_name=None: True)
    script_model(monkeypatch, ["```bash\nkillall Spotify\n```\ndone"])
    t = turn_for("quit spotify", home)
    Cards(monkeypatch, answers=["cancel"])
    go(t)
    assert [c["summary"] for c in t.of("confirm")][0].startswith("Quit Spotify")


def test_is_running_asks_the_platform_and_never_guesses_no(monkeypatch):
    monkeypatch.setattr(apps, "_mac_running", lambda app: ["x"] if app == "Zoom" else [])
    assert apps.is_running("Zoom", "mac") and not apps.is_running("Slack", "mac")

    def broken(app):
        raise RuntimeError("no AppKit")
    monkeypatch.setattr(apps, "_mac_running", broken)
    assert apps.is_running("Zoom", "mac")  # unknown: the card asks, and the quit step says if it wasn't running


# -- 4. l09: the plan card is answered ------------------------------------------------------------------------------------
def test_l09_answers_the_plan_card():
    [p] = [x for x in harness.load() if x["id"] == "l09"]
    assert p.get("answers") == ["confirm"]


@pytest.mark.parametrize("pid, dialect", [("b04", "bash"), ("l01", "powershell"), ("m10", "bash"),
                                          ("l09", "powershell")])
def test_the_bakeoff_reply_now_passes_offline(pid, dialect):
    from pathlib import Path

    saved = harness.load_saved(Path(harness.__file__).resolve().parents[1] / "eval" / "files-terminal-replies" /
                               "live-bakeoff-flash-lite")
    [p] = [x for x in harness.load() if x["id"] == pid]
    if not harness.runs_here(p, dialect):
        pytest.skip("a Mac-only prompt")
    with pytest.MonkeyPatch.context() as mp:
        r = harness.run_one(p, dialect, mp, saved_replies=saved)
    assert r.ok, r.reasons
