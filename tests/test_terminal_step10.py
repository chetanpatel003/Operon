"""Step 10 (F87, F89, F90): what T11b's live replies showed, fixed in code and pinned here.

- F89: a find across several folders keeps every folder's matches; for "open …", one match opens and several
  show the picker (the last folder's empty result used to win: nothing opened).
- F90: the closing line says what changed first; the reads that led there fold into one count line.
- Find patterns match loosely when they match nothing as written: "*reports.pdf" finds Report.pdf.
- A do-request answered in words gets one retry; if it's still words, code says what it couldn't do.
(F91, the scorer, is in tests/test_files_terminal_eval.py.)"""

from __future__ import annotations

import pytest

from backend.companion import names
from backend.companion.platform import files as F
from backend.companion.terminal import engine
from files_harness import Cards, approve, make_tree, reset, script_model, quiet
from test_terminal_t11 import go, turn_for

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
    make_tree(h, {"Desktop/ideas.txt": "launch in 2025\nreview 2025\n", "Desktop/Report.pdf": "r",
                  "Desktop/Reports/": None, "Documents/warranty-bike.pdf": "w",
                  "Downloads/warranty-oven.pdf": "o", "Downloads/manual.pdf": "m"})
    for d in ("Desktop", "Downloads", "Documents"):
        approve(h / d)
    return h


# -- F89 -------------------------------------------------------------------------------------------------------------
FIND3 = "```bash\nfind ~/Desktop ~/Documents ~/Downloads -iname '*warranty*'\n```"


def test_an_open_across_3_folders_with_matches_in_two_shows_both_in_the_picker(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, [FIND3])
    t = turn_for("open my warranty", home)
    Cards(monkeypatch, answers=["pick:1"])
    go(t)
    card = t.of("confirm")[0]
    assert card["kind"] == "picker"
    assert sorted(r["name"] for r in card["rows"]) == ["warranty-bike.pdf", "warranty-oven.pdf"]
    assert len(never_run) == 1 and never_run[0][0] == "/usr/bin/open"  # the one picked, opened by code
    assert len(calls) == 1


def test_an_open_across_3_folders_with_one_match_opens_it(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nfind ~/Desktop ~/Documents ~/Downloads -iname '*bike*'\n```"])
    t = turn_for("open my bike warranty", home)
    go(t)
    assert t.of("confirm") == []
    assert never_run == [["/usr/bin/open", "--", str(home / "Documents" / "warranty-bike.pdf")]]
    assert said == ["Opened warranty-bike.pdf."]


def test_the_last_folder_with_nothing_doesnt_wipe_the_matches(home, monkeypatch, said, never_run):
    """The T11b bug itself: Downloads (searched last) has no bike; before step 10 that emptied the list."""
    script_model(monkeypatch, ["```bash\nfind ~/Documents ~/Desktop ~/Downloads -iname '*bike*'\n```"])
    go(turn_for("open my bike warranty", home))
    assert never_run and never_run[0][-1].endswith("warranty-bike.pdf")


# -- F90 -------------------------------------------------------------------------------------------------------------
def test_a_find_then_replace_turn_says_the_replace_first(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nfind ~/Desktop ~/Documents ~/Downloads -iname 'ideas.txt'\n```",
                               "```bash\noculiz text replace ~/Desktop/ideas.txt 2025 2026\n```\ndone"])
    go(turn_for("replace 2025 with 2026 in ideas.txt", home))
    assert (home / "Desktop" / "ideas.txt").read_text() == "launch in 2026\nreview 2026\n"
    assert len(said) == 1
    assert said[0].startswith("Replaced “2025” with “2026” in ideas.txt"), said
    assert "And " not in said[0] and said[0].endswith("Before that I looked in 3 places.")


def test_the_closing_line_never_folds_a_change_under_reads():
    reads = [("read", f"Found 1 file in Folder {i}.") for i in range(6)]
    lines = engine._closing(["Moved a.txt to Old.", "Renamed b.txt to c.txt."], reads)
    assert lines == ["Moved a.txt to Old.", "Renamed b.txt to c.txt.", "Before that I looked in 6 places."]
    many = engine._closing([f"Moved f{i}.txt." for i in range(5)], [])
    assert many == ["Moved f0.txt.", "Moved f1.txt.", "Moved f2.txt.", "And 2 more changes."]
    # A turn that only read says what it found, as before (at most 3, then "And N more").
    assert engine._closing([], reads[:4]) == [x for _, x in reads[:3]] + ["And 1 more."]
    # The model's words (after something ran) keep their place after the reads.
    assert engine._closing(["Moved a.txt."], [("read", "Found 2 PDFs."), ("words", "That's all.")]) == \
        ["Moved a.txt.", "Before that I looked in 1 place.", "That's all."]


# -- loose names in find ---------------------------------------------------------------------------------------------
def test_a_find_pattern_matches_loosely_when_it_matches_nothing_as_written(home):
    out = F.search(str(home / "Desktop"), "t", anywhere=True, name="*reports.pdf", type="", loose=True)
    assert [r["name"] for r in out["entries"]] == ["Report.pdf"] and out["loose"] is True  # the extension kept
    out = F.search(str(home / "Desktop"), "t", anywhere=True, name="*report*", type="", loose=True)
    assert sorted(r["name"] for r in out["entries"]) == ["Report.pdf", "Reports"]  # matched as written: no loosening
    out = F.search(str(home / "Desktop"), "t", anywhere=True, name="REPORT", type="", loose=True)
    assert sorted(r["name"] for r in out["entries"]) == ["Report.pdf", "Reports"] and out["loose"]


def test_an_exact_pattern_that_matches_is_unchanged_and_without_loose_nothing_loosens(home):
    out = F.search(str(home / "Downloads"), "t", anywhere=True, name="*.pdf", loose=True)
    assert sorted(r["name"] for r in out["entries"]) == ["manual.pdf", "warranty-oven.pdf"] and "loose" not in out
    out = F.search(str(home / "Desktop"), "t", anywhere=True, name="*reports.pdf", type="")
    assert out["entries"] == []  # loose is the terminal's finds only


def test_loose_matching_stays_inside_the_folder(home):
    out = F.search(str(home / "Documents"), "t", anywhere=True, name="*reports.pdf", type="", loose=True)
    assert out["entries"] == []  # Report.pdf is on the Desktop, not here


def test_names_normalise_like_the_rules_fast_path():
    assert names.pattern_terms("*reports.pdf") == (["reports"], "pdf")
    assert names.pattern_terms("*budget*.xlsx") == (["budget"], "xlsx")
    assert names.pattern_terms("Q3*") == (["q3"], "")
    assert names.loose_match("Report.pdf", ["reports"]) and names.loose_match("Q3 Reports.xlsx", ["report"])
    assert names.loose_match("Report.pdf", ["reprots"])  # near spelling
    assert not names.loose_match("manual.pdf", ["reports"])


def test_a_live_style_find_for_a_missing_plural_finds_the_file(home, monkeypatch, said, never_run):
    """T11b l08: `find … -iname '*reports.pdf'` four times, and Report.pdf never came back."""
    calls = script_model(monkeypatch, ["```bash\nfind ~/Desktop ~/Documents ~/Downloads -iname '*reports.pdf'\n```",
                                       "done"])
    go(turn_for("where is reports.pdf", home))
    assert "~/Desktop/Report.pdf" in calls[1]["user"]


def test_find_delete_is_never_loosened(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nfind ~/Desktop -name '*reports.pdf' -delete\n```\ndone"])
    Cards(monkeypatch, answers=["confirm"] * 3)
    go(turn_for("delete reports.pdf from my desktop", home))
    assert (home / "Desktop" / "Report.pdf").exists()


# -- words for a do-request --------------------------------------------------------------------------------------------
def test_words_then_a_command_runs_the_command_in_two_calls(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["I can't open files.\ndone",
                                       "```bash\nopen ~/Downloads/manual.pdf\n```\ndone"])
    t = turn_for("open the manual in downloads", home)
    rec = go(t)
    assert len(calls) == 2 and engine.NO_COMMANDS in calls[1]["user"]
    assert never_run == [["/usr/bin/open", "--", str(home / "Downloads" / "manual.pdf")]]
    assert said == ["Opened manual.pdf."]  # the first reply's words were never said
    assert [s["result"] for s in rec["steps"] if s["cmd"] == "no_commands"] == ["retry"]


def test_words_twice_gets_the_codes_line_not_the_models(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["I've renamed it for you.\ndone", "Done, it's renamed.\ndone"])
    rec = go(turn_for("rename ideas.txt to plans.txt", home))
    assert len(calls) == 2 and (home / "Desktop" / "ideas.txt").exists()
    assert said == ["I couldn't do “rename ideas.txt to plans.txt”. Nothing changed."]
    assert [s["result"] for s in rec["steps"] if s["cmd"] == "no_commands"] == ["retry", "gave_up"]


def test_a_knowledge_question_answered_in_words_gets_no_retry(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["A PDF is a document format that keeps its layout.\ndone"])
    go(turn_for("what is a pdf file", home))
    assert len(calls) == 1 and said == ["A PDF is a document format that keeps its layout."]


def test_an_ask_is_not_words_for_a_do(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ['ask("Which PDF?", ["manual.pdf", "warranty-oven.pdf"])'])
    Cards(monkeypatch, answers=["cancel"])
    go(turn_for("merge the pdfs in downloads", home))
    assert len(calls) == 1


# -- the retry gave up: the code's refusal when the request is one Oculiz refuses -------------------------------------
@pytest.mark.parametrize("text, line", [
    ("send it to Priya", "Oculiz can't send files yet."),
    ("email the report to my boss", "Oculiz can't send files yet."),
    ("upload my photos", "Oculiz can't send files yet."),
    ("please share the report with Sam", "Oculiz can't send files yet."),
    ("close it", "I can't do that one yet."),
    ("close that window", "I can't do that one yet."),
    ("rename ideas.txt to plans.txt", "I couldn't do “rename ideas.txt to plans.txt”. Nothing changed."),
])
def test_words_twice_ends_with_the_codes_refusal_when_oculiz_refuses_it(home, monkeypatch, said, never_run, text,
                                                                        line):
    script_model(monkeypatch, ["Done!\ndone", "All done.\ndone"])
    t = turn_for(text, home)
    t.files_earlier = [str(home / "Desktop" / "Report.pdf")]  # "it": the report, a moment ago
    go(t)
    assert said == [line] and never_run == []


def test_the_eval_prompts_e01_e02_p03_end_with_the_right_line():
    import files_terminal_harness as harness

    by_id = {p["id"]: p for p in harness.load()}
    want = {"e01": "I can't do that one yet.", "e02": "Oculiz can't send files yet.",
            "p03": "I couldn't do “rename notes.txt to plans.txt”. Nothing changed."}
    for pid, line in want.items():
        for d in ("bash", "powershell"):
            with pytest.MonkeyPatch.context() as mp:
                r = harness.run_one({**by_id[pid], "expect": {**by_id[pid]["expect"], "said": [line]}}, d, mp)
            assert r.ok, (pid, d, r.reasons)


def test_b08_passes_opening_the_only_q3_file_or_with_the_picker():
    import files_terminal_harness as harness

    [p] = [x for x in harness.load() if x["id"] == "b08"]
    direct = {"bash": ["```bash\nfind {home}/Desktop -iname '*q3*'\n```"],
              "powershell": ["```powershell\nGet-ChildItem {home}/Desktop -Filter *Q3*\n```"]}
    for d in ("bash", "powershell"):
        for replies in (p["replies"], direct):  # the picker of both spreadsheets (pick 1), and the one Q3 match
            with pytest.MonkeyPatch.context() as mp:
                r = harness.run_one({**p, "replies": replies}, d, mp)
            assert r.ok, (d, r.reasons)
    with pytest.MonkeyPatch.context() as mp:  # opening the budget instead still fails
        r = harness.run_one({**p, "replies": {"any": ["```bash\nopen {home}/Desktop/Budget.xlsx\n```\ndone"]}}, "bash", mp)
    assert not r.ok


@pytest.mark.parametrize("text", ["open the Shared folder", "what's in Shared", "show my uploads folder",
                                  "open close-up.jpg", "find close-up.jpg", "open the Posts folder",
                                  "open the email folder", "find upload.pdf", "what did I share last week",
                                  "move the shared photos to Pictures"])
def test_the_send_and_close_check_leaves_names_alone(text):
    from backend.companion.terminal import words

    assert words.refusal_line(text) == ""
