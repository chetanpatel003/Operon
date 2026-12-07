"""T6 and F79: every eval prompt routes to its profile (100%), with the
light-model fallback scripted; do-requests reach Files by rule, the fallback
has a "files" label, Query and Look hand over with need_files("what"), and
"open this file" uses Finder's or Explorer's selection, else Look."""

from __future__ import annotations

import pytest

from backend.companion import profiles, router, router_fallback, session
from backend.companion.platform import win_explorer
from backend.companion.terminal import words
from companion_replay import Replay
from conftest import OPENED

R = lambda text, **kw: router.route(router.Request(text=text, **kw))  # noqa: E731

# (prompt, profile). The eval set's groups A-O (docs/files-terminal plan), by rule only.
FILES = [
    # A. clear
    "open reports file on desktop", "open Q3 report.xlsx", "open my resume", "open the invoice pdf in downloads",
    "open budget spreadsheet in Documents", "open Pictures/Goa", "open my Downloads folder", "open reports",
    "open spider man trailer on youtube", "open f1 wikipedia page", "open youtube",
    # B. vague
    "open the file I was working on yesterday", "open the latest download", "open my most recent screenshot",
    "open the pdf I downloaded this morning", "open that contract from last week", "open the biggest file on my desktop",
    "open the presentation for tomorrow's meeting", "open the spreadsheet with the Q3 numbers",
    # C. with an app
    "open reports in Numbers", "open the photo with Photoshop",
    # D. find, don't open
    "where is my reports file", "do I have a file called reports", "show me all PDFs on my desktop",
    "which folder has my tax documents", "reveal reports in Finder",
    # F. more than one
    "open all reports on desktop", "open the last 3 screenshots",
    # G. risky kinds
    "open the installer in downloads", "run setup.exe", "open the script on my desktop", "open the shortcut on desktop",
    # H. space and system
    "how much space is left", "what's using my disk", "free up space on my mac",
    "zip my Goa photos and put the zip on desktop", "unzip the archive in downloads", "install vlc",
    "download this pdf https://example.com/a.pdf", "quit spotify", "how's my battery",
    "give me my ram and disk analysis", "why is my mac slow",
    # I. messy and Hinglish
    "pull up my reports", "bring up my reports", "launch my reports", "view my reports",
    "hey can you open that reports thing on my desktop", "open reprots on dekstop", "reports file desktop open",
    "desktop pe reports file kholo", "mera resume open karo", "downloads mein pdfs dhundo",
    "goa wali photos ka zip bana do",
    # J. Windows paths
    r"open reports on C:\Users\sam\Desktop", "open the budget file in OneDrive Documents", "open my report in Word",
    # L. inside files
    "find the file that mentions invoice 4417", "summarise reports.pdf", "replace 2025 with 2026 in notes.txt",
    "add 'call Priya' to my todo.txt", "make a new file called ideas.md on desktop", "convert my Goa photos to jpg",
    "resize these screenshots to half", "merge the two PDFs in downloads into one", "split the contract pdf into pages",
    "find duplicate photos in Pictures", "edit the budget xlsx",
    # M. apps and processes
    "open spotify", "what's slowing my computer", "quit chrome", "force quit zoom", "update all my apps",
    "uninstall zoom", "what starts when my computer starts", "stop slack from starting at login",
    "make Chrome open my PDFs", "run my backup.sh script",
    # N. storage and cleanup
    "clear my caches", "empty the trash", "find files bigger than 1 GB", "what haven't I opened in a year in Documents",
    "delete node_modules folders in my projects folder", "how much space do my downloads take",
    # K. refused, but by Files
    "open reports from my external drive", "open /etc/hosts", "open my .ssh folder", "open the keychain",
    "edit reports.txt and add a line",
]
NOT_FILES = [
    ("how do I open a pdf on mac", "guide"), ("what's on this page", "look"), ("who won the 2011 world cup", "query"),
    ("walk me through switching to dark mode", "guide"), ("what does this button do", "look"),
    ("open this menu", "look"), ("summarise this page", "look"), ("reply to Priya", "guide"),
    ("copy hello world to my clipboard", "query"), ("explain this", "look"), ("who wrote hamlet", "query"),
    ("how big is the sun", "query"), ("search for a romantic song", "look"), ("open the file menu", "look"),
    ("open a new tab", "look"), ("close this tab", "look"), ("make me a cake recipe", "query"),
    ("teach me to use excel", "query"),
]


@pytest.mark.parametrize("text", FILES)
def test_eval_prompts_route_to_files(text):
    rt = R(text)
    assert rt.profile == "files", (text, rt.rule)
    assert not rt.capture


@pytest.mark.parametrize("text,profile", NOT_FILES)
def test_the_rest_stays_where_it_was(text, profile):
    rt = R(text)
    assert rt.profile == profile, (text, rt.rule)


@pytest.mark.parametrize("text", ["open it again", "open the other one", "rename it to Q3 final",
                                  "move it to Documents", "show it in Finder", "close it", "send it to Priya"])
def test_follow_ups_after_a_files_task(text):
    rt = R(text, files_recent=True)
    assert rt.profile == "files" and rt.rule in ("words:files_follow_up", "words:files_do", "words:files"), rt.rule


@pytest.mark.parametrize("text", ["close it", "send it to Priya", "rename it to Q3 final"])
def test_without_a_files_task_follow_ups_dont_go_to_files(text):
    assert R(text).profile != "files"


def test_hinglish_verbs():
    for v in ("kholo", "khol do", "dikhao", "chalao", "hatao", "bana do", "dhundo"):
        assert words.kind(f"downloads ki pdf {v}") == "do", v


def test_a_walkthrough_or_the_look_button_keeps_its_profile():
    assert R("open my resume", look=True).profile == "look"
    assert R("open my resume", guide_active=True, guide_goal="dark mode").rule == "ask:new_task"
    assert R("open my resume", present=True).profile != "files"


# -- the fallback's files label ---------------------------------------------------------------------------------------
def test_fallback_has_a_files_label():
    assert "files" in router_fallback.LABELS and router_fallback.parse("files") == "files"
    assert "files - " in router_fallback.SYSTEM
    req = router.Request(text="my laptop fan won't stop, can you sort it")
    rt = router.route(req)
    assert router.wants_fallback(req, rt) == "default"
    got = router.with_label(req, rt, "files", "default")
    assert (got.profile, got.capture, got.rule) == ("files", False, router.FALLBACK)


@pytest.fixture
def replay(monkeypatch, tmp_path):
    return Replay(monkeypatch, tmp_path)


def test_fallback_files_label_runs_files(replay, monkeypatch):
    async def classify(text, walkthrough=""):
        return {"label": "files", "latency_ms": 1, "outcome": "label"}
    monkeypatch.setattr(router_fallback, "classify", classify)
    r = replay.run(None, "my laptop fan won't stop, can you sort it", ["Nothing to run there.\ndone"])
    assert r.trace["profile"] == "files" and r.trace["router"]["rule"] == router.FALLBACK


# -- need_files: Query and Look hand the turn to Files (the re-route replay) -------------------------------------------
def test_need_files_from_query_reroutes_to_files(replay):
    assert "need_files" in profiles.QUERY.tools and "need_files" in profiles.LOOK.tools
    assert "need_files" not in profiles.GUIDE.tools and "open_url" not in profiles.QUERY.tools
    r = replay.run(None, "what was I working on yesterday",
                   ['need_files("open the file from yesterday")', "```bash\nls ~\n```\ndone"])
    assert len(r.calls) == 2
    assert "Files helper" in r.calls[1]["system"]
    assert r.trace["router"]["stage2"] == {"profile": "files", "capture": False, "rule": "model:need_files"}
    assert r.trace["profile"] == "files" and r.trace["outcome"] != "files_now"
    step = next(s for s in r.trace["steps"] if s["cmd"] == "need_files")
    assert step["result"] == "files_now" and "open the file" not in str(step)  # the trace keeps its length only


def test_need_files_from_look_reroutes_to_files(replay):
    snap = replay.fixture("finder")
    r = replay.run(snap, "what is this", ['need_files("show it in Finder")', "Nothing to do.\ndone"], look=True)
    assert r.trace["router"]["stage2"]["rule"] == "model:need_files" and len(r.calls) == 2


def test_guide_never_hands_over(replay):
    snap = replay.fixture("finder")
    r = replay.run(snap, "walk me through making a new folder",
                   'need_files("make a folder")\nplan(["File menu"])\nstep(1, 1)\nsay("Open the File menu.")')
    assert "stage2" not in (r.trace["router"] or {}) and r.trace["profile"] == "guide"


# -- "open this file" ----------------------------------------------------------------------------------------------------
def test_this_file_uses_the_selection(replay, monkeypatch, tmp_path_factory):
    f = tmp_path_factory.mktemp("home") / "Report.pdf"  # not inside the test's data folder (never touched)
    f.write_text("x")
    monkeypatch.setattr(session, "_front_selection", lambda: [str(f)])
    r = replay.run(None, "open this file", [f"```bash\nopen '{f}'\n```\ndone"])
    assert r.trace["profile"] == "files" and r.trace["router"]["rule"] == "words:this_file"
    assert "SELECTED in Finder" in r.calls[0]["messages"][-1]["content"]
    assert OPENED == [["/usr/bin/open", "--", str(f)]]


def test_this_file_with_no_selection_looks(replay, monkeypatch):
    monkeypatch.setattr(session, "_front_selection", lambda: [])
    r = replay.run(replay.fixture("finder"), "open the file I'm looking at", 'say("That is a Finder window.")')
    assert r.trace["profile"] == "look" and r.trace["router"]["rule"] == "words:this_file:look"
    assert replay.captures == 1 and not OPENED


def test_explorer_selection_is_the_foreground_windows():
    wins = [{"hwnd": 7, "path": r"C:\Users\sam\Desktop", "selected": [r"C:\Users\sam\Desktop\Report.pdf", "::{GUID}"]},
            {"hwnd": 9, "path": r"C:\Users\sam\Downloads", "selected": [r"C:\Users\sam\Downloads\x.zip"]}]
    assert win_explorer.pick_selection(wins, 7) == [r"C:\Users\sam\Desktop\Report.pdf"]
    assert win_explorer.pick_selection(wins, 3) == []  # Explorer isn't in front
    tabs = wins + [{"hwnd": 7, "path": r"C:\Other", "selected": []}]
    assert win_explorer.pick_selection(tabs, 7) == []  # tabs on different folders: unknown
