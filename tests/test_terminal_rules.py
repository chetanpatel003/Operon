"""Step f: the rules fast path. The eval set's clear prompts (group A, and
the messy and Hinglish ones that say the same) are answered by code with 0
model calls: a site, a search on a named site, a folder by name, a file by
its name (typos forgiven: one opens, several show the picker), and a kind in
a folder. Vague ones are left to the model. A fixture home in a temp folder."""

from __future__ import annotations

import asyncio
import os
import time

import pytest

from backend.companion import profiles
from backend.companion.terminal import engine, rules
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
    make_tree(h, {
        "Desktop/Report.pdf": "r", "Desktop/Q3 Reports.xlsx": "q", "Desktop/Reports/a.txt": "a",
        "Desktop/notes.txt": "n", "Documents/Resume 2024.pdf": "cv", "Documents/Budget.numbers": "b",
        "Documents/Budget.xlsx": "b2", "Documents/budget-notes.txt": "t", "Pictures/Goa/beach.jpg": "g",
        "Downloads/invoice-1.pdf": "1", "Downloads/Invoice April.pdf": "2", "Downloads/invoice.zip": "z",
        "Downloads/manual.pdf": "m",
    })
    for i, p in enumerate(["Desktop/Reports", "Desktop/Q3 Reports.xlsx", "Desktop/Report.pdf"]):
        t = time.time() - 1000 + i * 100
        os.utime(h / p, (t, t))  # Report.pdf newest
    for d in ("Desktop", "Documents", "Downloads"):
        approve(h / d)
    return h


def ans(text, home, win=False):
    return rules.answer(text, str(home), win)


def go(text, home, cards=None, monkeypatch=None):
    t = Turn(text, "")
    t.files_home, t.files_dialect = str(home), "bash"
    t.files_rules = ans(text, home)
    calls = script_model(monkeypatch, ["the model was asked"]) if monkeypatch else []
    asyncio.run(engine.run(profiles.FILES, t, Host()))
    return t, t.done(), calls


# -- what the rules decide (no disk changes, no model) -------------------------------------------------------------
@pytest.mark.parametrize("text,url", [
    ("open youtube", "https://www.youtube.com"),
    ("open spider man trailer on youtube", "https://www.youtube.com/results?search_query=spider+man+trailer"),
    ("open f1 wikipedia page", "https://en.wikipedia.org/wiki/Special:Search?search=f1&go=Go"),
    ("open the wikipedia page for black holes", "https://en.wikipedia.org/wiki/Special:Search?search=black+holes&go=Go"),
])
def test_sites(text, url, home):
    r = ans(text, home)
    assert r.lines == [f"```bash\nopen '{url}'\n```"]
    assert ans(text, home, win=True).lines == [f"```powershell\nStart-Process '{url}'\n```"]


@pytest.mark.parametrize("text,names", [
    ("open reports file on desktop", {"Report.pdf", "Q3 Reports.xlsx", "Reports"}),
    ("desktop pe reports file kholo", {"Report.pdf", "Q3 Reports.xlsx", "Reports"}),
    ("open reprots on dekstop", {"Report.pdf", "Q3 Reports.xlsx", "Reports"}),
    ("reports file desktop open", {"Report.pdf", "Q3 Reports.xlsx", "Reports"}),
    ("hey can you open that reports thing on my desktop", {"Report.pdf", "Q3 Reports.xlsx", "Reports"}),
    ("pull up my reports", {"Report.pdf", "Q3 Reports.xlsx", "Reports"}),
    ("open Q3 report.xlsx", {"Q3 Reports.xlsx"}),
    ("open my resume", {"Resume 2024.pdf"}),
    ("mera resume open karo", {"Resume 2024.pdf"}),
    ("open the invoice pdf in downloads", {"invoice-1.pdf", "Invoice April.pdf"}),
    ("open budget spreadsheet in Documents", {"Budget.numbers", "Budget.xlsx"}),
    ("open reports", {"Report.pdf", "Q3 Reports.xlsx", "Reports"}),
])
def test_open_by_name(text, names, home):
    r = ans(text, home)
    assert r.rule == "open_match" and {os.path.basename(p) for p in r.open} == names


@pytest.mark.parametrize("text,folder", [("open Pictures/Goa", "Pictures/Goa"), ("open my Downloads folder", "Downloads")])
def test_open_a_folder(text, folder, home):
    r = ans(text, home)
    assert r.rule == "open_folder" and r.open == [str(home / folder)]


def test_find_a_kind_in_a_folder(home):
    r = ans("downloads mein pdfs dhundo", home)
    assert r.rule == "find_kind" and r.lines == [f"```bash\nfind '{home / 'Downloads'}' -iname '*.pdf'\n```"]
    assert ans("downloads mein pdfs dhundo", home, win=True).lines == [
        f"```powershell\nGet-ChildItem '{home / 'Downloads'}' -Recurse -Filter *.pdf\n```"]


@pytest.mark.parametrize("text", [
    "open the file I was working on yesterday", "open the latest download", "open my most recent screenshot",
    "open the pdf I downloaded this morning", "open the biggest file on my desktop", "open reports in Numbers",
    "open the photo with Photoshop", "open all reports on desktop", "open the last 3 screenshots", "open it again",
    "open the spreadsheet with the Q3 numbers", "how do I open a pdf", "open this menu", "goa wali photos ka zip bana do",
    "find the file that mentions invoice 4417", "where is my reports file", "open spotify",
])
def test_vague_ones_are_the_models(text, home):
    assert ans(text, home) is None


def test_never_touch_names_are_skipped(home):
    make_tree(home, {"Desktop/.ssh/id_rsa": "k", "Desktop/keys.pem": "p"})
    assert ans("open keys pem on desktop", home) is None or not ans("open keys pem on desktop", home).open


# -- end to end through the engine: 0 calls ----------------------------------------------------------------------------
def test_picker_with_no_model_call(home, monkeypatch, said, never_run):
    Cards(monkeypatch, answers=["pick:1"])
    t, rec, calls = go("open reports file on desktop", home, monkeypatch=monkeypatch)
    assert calls == []
    card = t.of("confirm")[0]
    assert [r["name"] for r in card["rows"]] == ["Report.pdf", "Q3 Reports.xlsx", "Reports"]  # newest first
    assert never_run == [["/usr/bin/open", "--", str(home / "Desktop" / "Q3 Reports.xlsx")]]
    assert rec["terminal"]["calls"] == 0 and rec["terminal"]["budget_kind"] == "rules"
    assert rec["terminal"]["rule"] == "open_match" and rec["terminal"]["within_budget"]


def test_one_match_opens(home, monkeypatch, said, never_run):
    t, rec, calls = go("open my resume", home, monkeypatch=monkeypatch)
    assert calls == [] and said == ["Opened Resume 2024.pdf."]
    assert never_run == [["/usr/bin/open", "--", str(home / "Documents" / "Resume 2024.pdf")]]


def test_folder_opens(home, monkeypatch, said, never_run):
    t, rec, calls = go("open my Downloads folder", home, monkeypatch=monkeypatch)
    assert calls == [] and never_run == [["/usr/bin/open", "--", str(home / "Downloads")]]


def test_find_says_what_it_found(home, monkeypatch, said, never_run):
    t, rec, calls = go("downloads mein pdfs dhundo", home, monkeypatch=monkeypatch)
    assert calls == [] and never_run == [] and len(said) == 1 and "3" in said[0]


def test_youtube_search_opens(home, monkeypatch, said, never_run):
    t, rec, calls = go("open spider man trailer on youtube", home, monkeypatch=monkeypatch)
    assert calls == [] and said == ["Opened YouTube."]
    assert never_run == [["/usr/bin/open", "https://www.youtube.com/results?search_query=spider+man+trailer"]]


def test_no_match_offers_a_wider_search(home, monkeypatch, said, never_run):
    Cards(monkeypatch, answers=["cancel"])
    t, rec, calls = go("open zebra on desktop", home, monkeypatch=monkeypatch)
    assert calls == [] and never_run == []
    assert t.of("confirm")[0]["summary"].startswith("I couldn't find it there.")
