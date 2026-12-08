"""T11's live run, replayed offline, found these; each is fixed in Files and pinned here:

- read results name each file by its full path (the model stopped guessing where things are);
- the prompt carries the approved folders, and "it" (what the last Files request opened or changed, a moment ago);
- bare names (`oculiz text replace notes.txt …`) land in the one approved folder that has them;
- find -o, and pipes after a several-folder find;
- PowerShell's `… | ForEach-Object { Invoke-Item $_.FullName }` is a find, opened by code;
- open by code keeps the app the words name ("open reports in Numbers");
- AppleScript gets one rewrite instead of ending the turn."""

from __future__ import annotations

import asyncio
import os

import pytest

from backend.companion import profiles, session
from backend.companion import files_translate as T
from backend.companion.terminal import engine, parse, words
from files_harness import Cards, Host, Turn, approve, make_tree, quiet, reset, script_model

from terminal_guard import never_run  # noqa: F401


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
    make_tree(h, {"Desktop/notes.txt": "plan 2025\n", "Desktop/Report.pdf": "r", "Desktop/Q3 Reports.xlsx": "q",
                  "Downloads/manual.pdf": "m", "Documents/": None})
    for d in ("Desktop", "Downloads", "Documents"):
        approve(h / d)
    return h


def turn_for(text, home, folder=""):
    """A Files turn with the scope session._files_prep builds from the words."""
    import time

    from backend.companion import scope as scope_mod, tasks

    t = Turn(text, str(folder or ""), scope=())
    t.files_home = str(home)
    t.files_dialect = "bash"
    base = scope_mod.files_rules(text, str(folder or "")) + scope_mod.settings_rules(text)
    t.task._scope = tasks.Scope(base + scope_mod.terminal_rules(text, str(folder or ""), base), set_at=time.time())
    return t


def go(t):
    asyncio.run(engine.run(profiles.FILES, t, Host()))
    return t.done()


def test_read_results_carry_full_paths_and_the_prompt_the_approved_folders(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nfind ~/Desktop -iname '*report*'\n```", "done"])
    go(turn_for("where are my reports", home))
    assert os.path.join("~", "Desktop", "Report.pdf") + " | pdf" in calls[1]["user"]
    assert "APPROVED FOLDERS" in calls[0]["user"] and os.path.join("~", "Desktop") in calls[0]["user"]


def test_a_bare_name_lands_in_the_one_approved_folder_that_has_it(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\noculiz text replace notes.txt 2025 2026\n```\ndone"])
    t = turn_for("replace 2025 with 2026 in notes.txt", home)
    go(t)
    assert (home / "Desktop" / "notes.txt").read_text() == "plan 2026\n"
    assert any(s.startswith("Replaced") for s in said), said


def test_a_bare_name_in_two_approved_folders_isnt_guessed(home, monkeypatch, said, never_run):
    (home / "Documents" / "notes.txt").write_text("other 2025\n")
    script_model(monkeypatch, ["```bash\noculiz text replace notes.txt 2025 2026\n```\ndone"])
    Cards(monkeypatch, answers=["deny", "cancel", "cancel"])
    go(turn_for("replace 2025 with 2026 in notes.txt", home))
    assert (home / "Desktop" / "notes.txt").read_text() == "plan 2025\n"
    assert (home / "Documents" / "notes.txt").read_text() == "other 2025\n"


def test_it_is_what_the_last_files_request_opened(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nopen ~/Desktop/Report.pdf\n```\ndone"])
    t = turn_for("open my report", home)
    go(t)
    assert str(home / "Desktop" / "Report.pdf") in t.task.files
    session.STATE.tasks.end(t.task, "done")
    assert session.STATE.tasks.files_last == [str(home / "Desktop" / "Report.pdf")]
    calls = script_model(monkeypatch, ["```bash\nopen ~/Desktop/Report.pdf\n```\ndone"])
    t2 = turn_for("open it again", home)
    t2.files_earlier = list(session.STATE.tasks.files_last)
    go(t2)
    assert "EARLIER" in calls[0]["user"] and os.path.join("~", "Desktop", "Report.pdf") in calls[0]["user"]


def test_find_or_and_a_pipe_after_several_folders():
    r = parse.parse("```bash\nfind ~/Desktop ~/Pictures -iname '*a*' -o -iname '*b*' 2>/dev/null | head -n 5\n```",
                    home="/h", dialect="bash", log=False)
    assert [(c.verb, c.args["name"], len(c.filters)) for c in r.commands] == [
        ("find", "*a*", 1), ("find", "*a*", 1), ("find", "*b*", 1), ("find", "*b*", 1)]
    r = parse.parse("```bash\nfind ~ -name a -o -name b -delete\n```", home="/h", dialect="bash", log=False)
    assert r.commands[0].status == "unsupported"


def test_powershell_find_then_invoke_item_is_a_find():
    ops = T._ps_line("Get-ChildItem /h/Downloads -Filter *.pdf | Sort-Object LastWriteTime -Descending | "
                     "Select-Object -First 1 | ForEach-Object { Invoke-Item $_.FullName }", "/h", True)
    assert [k for k, _ in ops] == ["find"] and ops[0][1]["then_open"] and ops[0][1]["limit"] == 1
    assert T._ps_line("Get-ChildItem /h/Downloads | Invoke-Item", "/h", True)[0][0] in ("find", "list")


@pytest.mark.parametrize("text,app", [("open reports in Numbers", "Numbers"), ("open my report in Word", "Microsoft Word"),
                                      ("open this pdf in Chrome", "Google Chrome"), ("open the invoice in downloads", ""),
                                      ("reveal reports in Finder", ""), ("open reports file on desktop", "")])
def test_the_app_the_words_name(text, app):
    assert words.app_named(text) == app


def test_open_by_code_keeps_the_app(home, monkeypatch, said, never_run):
    from backend.companion.platform import apps

    monkeypatch.setattr(apps, "_mac_apps", lambda: {"numbers": "/Applications/Numbers.app"})
    script_model(monkeypatch, ["```bash\nfind ~/Desktop -iname '*Q3*'\n```"])
    t = turn_for("open the Q3 sheet in Numbers", home)
    go(t)
    assert any("/Applications/Numbers.app" in " ".join(x) for x in never_run), never_run


def test_applescript_gets_one_rewrite(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nosascript -e 'quit app \"Spotify\"'\n```",
                                       "Spotify can be quit with killall.\ndone"])
    go(turn_for("quit spotify", home))
    assert len(calls) == 2 and "NOT RUN" in calls[1]["user"] and never_run == []
