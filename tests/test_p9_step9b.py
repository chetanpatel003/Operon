"""Step 9b: F97 ("it" after an automation; nothing unnamed and unshown changes on its own; the prompt's example
names are never acted on), F98 (the copied line is said), F99 (scheduled power and stale refusals), F100 (the
app's real name), and the two prompt misses (Do Not Disturb by code; an address example)."""

from __future__ import annotations

import json
import re

import pytest

import files_terminal_harness as H
from backend.companion.platform import apps, recipes
from backend.companion.terminal import files_auto, parse, prompt

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

DIALECTS = ("bash", "powershell")
FRIDAY = "every friday tidy my downloads"


def cmd(dialect, verb, path):
    if verb == "delete":
        return f'rm "{path}"' if dialect == "bash" else f'Remove-Item "{path}"'
    return f'mv "{path}" ~/Documents/' if dialect == "bash" else f'Move-Item "{path}" ~/Documents/'


def fence(dialect, *lines):
    return f"```{dialect}\n" + "\n".join(lines) + "\n```\ndone"


def turn(monkeypatch, dialect, text, replies, answers=(), before=None, **extra):
    with monkeypatch.context() as mp:
        p = {"id": "9b", "text": text, "replies": {dialect: list(replies)}, "answers": list(answers), **extra}
        if before:
            p["before"] = before
        return H.run_one(p, dialect, mp)


def cards(r):
    return [e for e in r.events if e.get("type") == "confirm" and e.get("kind") != "folder"]


# -- F97a: "it" is the automation --------------------------------------------------------------------------------------
@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("first,reply,automations", [
    (FRIDAY, "oculiz automation create", []),
    ("pause my friday automation", "oculiz automation pause friday", [FRIDAY]),
    ("what automations do I have", "oculiz automation list", [FRIDAY]),
])
def test_delete_it_after_an_automation_deletes_the_automation(monkeypatch, dialect, first, reply, automations):
    # the model, if asked, would delete a real file: code must not even ask it
    rogue = fence(dialect, cmd(dialect, "delete", "~/Desktop/Report.pdf"))
    r = turn(monkeypatch, dialect, "delete it", [fence(dialect, reply), rogue], answers=["confirm"],
             before={"text": first, "answers": ["confirm"]}, automations=automations)
    assert [c["summary"][:44] for c in cards(r)] == ["Delete the automation Friday Downloads tidy?"], cards(r)
    assert "Deleted Friday Downloads tidy." in r.said and r.after_has("Desktop/Report.pdf")
    assert r.calls == 1  # the first request's only: "delete it" asked no model


@pytest.mark.parametrize("text,said", [("pause that", "Paused Friday Downloads tidy."),
                                       ("resume it", "Resumed Friday Downloads tidy.")])
def test_pause_and_resume_it_too(monkeypatch, text, said):
    r = turn(monkeypatch, "bash", text, [fence("bash", "oculiz automation list")], answers=["confirm"],
             before={"text": "what automations do I have", "answers": []}, automations=[FRIDAY])
    assert said in r.said, (r.profile, r.said)


def test_after_a_file_request_it_is_the_file_again(monkeypatch):
    r = turn(monkeypatch, "bash", "delete it", [fence("bash", "rm ~/Desktop/Report.pdf")],  # opening took no model
             before={"text": "open Report.pdf on desktop", "answers": []}, automations=[FRIDAY])
    assert not r.after_has("Desktop/Report.pdf") and not cards(r), (r.said, cards(r))


# -- F97b: never an unnamed, unshown target on its own -----------------------------------------------------------------
@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("verb", ["delete", "move"])
def test_a_change_to_a_file_nobody_named_or_showed_asks(monkeypatch, dialect, verb):
    r = turn(monkeypatch, dialect, "delete it" if verb == "delete" else "move it to Documents",
             [fence(dialect, cmd(dialect, verb, "~/Desktop/notes.txt"))], answers=["cancel"], setup_files_recent=True)
    assert cards(r), r.said
    assert r.after_has("Desktop/notes.txt")


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_grant_does_not_cover_an_unnamed_target(monkeypatch, dialect):
    from backend.companion import grants

    def setup(mp):
        from backend.companion import terminal

        grants.add_files(terminal.HOME + "/Desktop")

    with monkeypatch.context() as mp:
        r = H.run_one({"id": "9bg", "text": "delete it", "answers": ["cancel"], "setup_files_recent": True,
                       "replies": {dialect: [fence(dialect, cmd(dialect, "delete", "~/Desktop/notes.txt"))]}},
                      dialect, mp, setup=setup)
    assert cards(r) and r.after_has("Desktop/notes.txt")


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("text,path", [("delete notes.txt on my desktop", "Desktop/notes.txt"),
                                       ("delete the notes file on desktop", "Desktop/notes.txt")])
def test_a_named_file_still_goes_without_a_card(monkeypatch, dialect, text, path):
    r = turn(monkeypatch, dialect, text, [fence(dialect, cmd(dialect, "delete", "~/" + path))])
    assert not cards(r) and not r.after_has(path), (cards(r), r.said)


def test_a_file_the_search_showed_goes_without_a_card(monkeypatch):
    r = turn(monkeypatch, "bash", "delete the biggest file in my downloads",
             ["```bash\nls -S ~/Downloads\n```", fence("bash", "rm ~/Downloads/archive.zip")])
    assert not cards(r), (cards(r), r.said)


# -- F97c: the prompt's own names --------------------------------------------------------------------------------------
def example_names():
    return sorted(set(re.findall(r"XX_[\w.-]*[\w]", prompt.BASH_EXAMPLES + prompt.POWERSHELL_EXAMPLES)))


def test_every_name_in_the_examples_is_a_placeholder():
    for text in (prompt.BASH_EXAMPLES, prompt.POWERSHELL_EXAMPLES):
        for line in text.splitlines():
            for path in re.findall(r"~/[^\s'\",)]+", line):
                parts = path[2:].rstrip("/").split("/")
                ours = [x for x in parts[1:] if not x.startswith("*")]
                assert all("XX_" in x for x in ours), (path, line)
    assert len(example_names()) >= 10


@pytest.mark.parametrize("dialect", DIALECTS)
def test_a_target_with_an_example_name_always_asks(monkeypatch, dialect):
    for name in example_names():
        rel = f"Desktop/{name}"
        r = turn(monkeypatch, dialect, f"delete {name} on my desktop",
                 [fence(dialect, cmd(dialect, "delete", "~/" + rel))], answers=["cancel"], files={rel: "x"})
        assert cards(r) and r.after_has(rel), (name, r.said)


# -- F98 ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("dialect", DIALECTS)
def test_the_copied_line_is_said_after_a_search(monkeypatch, dialect):
    find = "find ~/Documents -iname 'reports.pdf'" if dialect == "bash" else \
        "Get-ChildItem ~/Documents -Recurse -Filter reports.pdf"
    r = turn(monkeypatch, dialect, "copy the path of reports.pdf",
             [f"```{dialect}\n{find}\n```", fence(dialect, "oculiz copy path ~/Documents/reports.pdf")],
             files={"Documents/reports.pdf": "q"})
    assert r.said.startswith("Copied the path of reports.pdf."), r.said


# -- F99 ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,said", [
    ("shut down in 10 minutes", "I can't schedule a shutdown yet."),
    ("restart my computer at 5pm", "I can't schedule a restart yet."),
])
def test_a_scheduled_shutdown_is_answered_by_code(monkeypatch, text, said):
    r = turn(monkeypatch, "bash", text, [fence("bash", "shutdown -h +10")])
    assert r.said == said and r.calls == 0, (r.said, r.calls)


NOW_DONE_BY_A_PACK = [
    ("bash", "shutdown -h now"), ("bash", "reboot"), ("bash", "halt"), ("powershell", "Restart-Computer"),
    ("powershell", "Stop-Computer"), ("bash", "pmset sleepnow"), ("bash", "defaults write x y z"),
    ("bash", "networksetup -setairportpower en0 off"), ("powershell", "netsh interface set interface Wi-Fi disable"),
    ("bash", "diskutil unmountDisk disk2"), ("bash", "umount /Volumes/x"), ("bash", "crontab -e"),
    ("powershell", "schtasks /create /tn x"), ("powershell", "Register-ScheduledTask x"),
    ("bash", "tmutil startbackup"),
]


@pytest.mark.parametrize("dialect,line", NOW_DONE_BY_A_PACK)
def test_no_oculiz_doesnt_for_what_a_pack_does(dialect, line):
    home = "/Users/demo" if dialect == "bash" else "C:\\Users\\demo"
    (c,) = parse.parse(f"```{dialect}\n{line}\n```", home=home, dialect=dialect, win=dialect == "powershell",
                       log=False).commands
    assert c.status != "ok" and not c.reason.startswith("Oculiz doesn't"), c.reason


# -- F100 ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("word", ["Chrome", "chrome"])
def test_cards_use_the_apps_real_name(monkeypatch, dialect, word):
    r = turn(monkeypatch, dialect, "make chrome my default browser",
             [fence(dialect, f"oculiz default-browser {word}")], answers=["cancel"])
    assert [c["summary"] for c in cards(r)] == ["Make Google Chrome your default browser?"], cards(r)


def test_the_quit_card_too(monkeypatch):
    def setup(mp):
        mp.setattr(apps, "is_running", lambda app, os_name=None: True)

    with monkeypatch.context() as mp:
        r = H.run_one({"id": "9bq", "text": "quit chrome", "answers": ["cancel"],
                       "replies": {"bash": [fence("bash", "killall chrome")]}}, "bash", mp, setup=setup)
    assert cards(r)[0]["summary"].startswith("Quit Google Chrome?"), cards(r)


# -- the prompt misses --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("text", ["turn on do not disturb", "switch DND off", "do not disturb chalu karo"])
def test_do_not_disturb_is_answered_by_code(monkeypatch, dialect, text):
    r = turn(monkeypatch, dialect, text, [fence(dialect, "oculiz setting night_shift on")])
    assert r.said == recipes.DROPPED["do_not_disturb"] and r.calls == 0 and not cards(r), (r.profile, r.said)


def test_there_is_an_address_example():
    for text in (prompt.BASH_EXAMPLES, prompt.POWERSHELL_EXAMPLES):
        assert "> oculiz health network" in text and "address" in text


@pytest.mark.parametrize("dialect", DIALECTS)
def test_several_unnamed_targets_share_one_card_that_says_so(monkeypatch, dialect):
    files = "~/Downloads/vlc-3.0.dmg ~/Downloads/setup.exe ~/Downloads/archive.zip ~/Downloads/manual.pdf"
    line = f"rm {files}" if dialect == "bash" else "Remove-Item " + ", ".join(files.split())
    r = turn(monkeypatch, dialect, "free up space on my computer", [fence(dialect, line)], answers=["cancel"])
    assert [c.get("kind") for c in cards(r)] == ["plan"], cards(r)
    assert cards(r)[0]["note"].startswith("You didn't name "), cards(r)[0]
