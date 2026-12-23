"""Step c: a Files turn on the terminal engine. Rounds (at most 4, 60 s,
50 changes), ends in done / ask / confirm, the picker (one open per request,
newest first, up to 5, click only), find-then-open by code, the offer to
search Documents and Downloads, the choice card for ask(), note gating, the
plan card for changes, tier 4 refused, budgets in the trace. Temp trees and
a scripted model only; every process start goes through the T2 guard."""

from __future__ import annotations

import asyncio
import os
import time

import pytest

from backend.companion import act, profiles
from backend.companion.terminal import engine
from files_harness import Cards, Host, Turn, approve, make_tree, quiet, reset, script_model

from terminal_guard import never_run  # noqa: F401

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
    make_tree(h, {"Downloads/Invoice March.pdf": ("a", 3), "Downloads/Invoice April.pdf": ("b", 1),
                  "Downloads/report.pdf": "r", "Downloads/setup.dmg": "d", "Documents/Resume 2024.pdf": "cv",
                  "Desktop/": None})
    return h


def turn_for(text, home, folder=""):
    t = Turn(text, str(folder or ""))
    t.files_home = str(home)
    t.files_dialect = "bash"
    return t


def go(t):
    asyncio.run(engine.run(profiles.FILES, t, Host()))
    return t.done()


def test_read_and_done_one_call(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nls ~/Downloads\n```\ndone"])
    rec = go(turn_for("what's in my downloads", home))
    assert len(calls) == 1 and said == ["Downloads: 3 PDFs, 1 installer."] or said[0].startswith("Downloads: ")
    assert rec["terminal"]["calls"] == 1 and rec["terminal"]["ended"] == "done"
    assert rec["terminal"]["budget_kind"] == "vague" and rec["terminal"]["within_budget"]
    assert calls[0]["kind"] == "files" and "bash" in calls[0]["system"]


def test_reads_feed_the_next_round(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nfind ~/Downloads -name '*.pdf'\n```",
                                       'note("The newest is Invoice April.")\ndone'])
    rec = go(turn_for("which pdfs do I have", home))
    assert len(calls) == 2 and "Invoice April.pdf | pdf" in calls[1]["user"]
    assert "DATA" in calls[1]["user"] or "<<<" in calls[1]["user"]
    assert said == ["Found 3 PDFs in Downloads. The newest is Invoice April."]
    assert rec["terminal"]["rounds"] == 2


def test_open_with_several_matches_shows_the_picker(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nopen ~/Downloads/Invoice*.pdf\n```"])
    t = turn_for("open my invoice", home)
    cards = Cards(monkeypatch, answers=["pick:0"])
    rec = go(t)
    card = t.of("confirm")[0]
    assert card["kind"] == "picker" and [r["name"] for r in card["rows"]] == ["Invoice April.pdf", "Invoice March.pdf"]
    assert card["timeout_s"] == engine.PICKER_S and card["more"] == ""
    assert never_run == [["/usr/bin/open", "--", str(home / "Downloads" / "Invoice April.pdf")]]
    assert said == ["Opened Invoice April.pdf."] and rec["terminal"]["calls"] == 1
    assert cards.shown[0][1] == engine.PICK_ANSWERS


def test_picker_shows_five_newest_and_says_how_many(home, monkeypatch, said, never_run):
    make_tree(home, {f"Downloads/Scan {i}.pdf": ("x", i) for i in range(8)})
    script_model(monkeypatch, ["```bash\nopen ~/Downloads/Scan*.pdf\n```"])
    t = turn_for("open the scan", home)
    Cards(monkeypatch, answers=["cancel"])
    go(t)
    card = t.of("confirm")[0]
    assert [r["name"] for r in card["rows"]] == [f"Scan {i}.pdf" for i in range(5)]
    assert card["more"] == "Showing 5 of 8, say more to narrow it"
    assert never_run == [] and said == ["Okay."]


def test_picker_and_choice_are_click_only():
    import asyncio as aio

    async def check():
        cid, _ = act.CONFIRMS.open(engine.PICK_ANSWERS)
        cid2, _ = act.CONFIRMS.open(engine.CHOICE_ANSWERS)
        try:
            assert act.CONFIRMS.kind(cid) == "picker" and act.CONFIRMS.kind(cid2) == "choice"
            assert act.CONFIRMS.voice(cid, "yes") in ("stale", "again", "cancel")  # never a pick
            assert not act.CONFIRMS.answer(cid, "confirm")
        finally:
            act.CONFIRMS.close(cid)
            act.CONFIRMS.close(cid2)

    aio.run(check())
    from backend.companion import routes

    # 20 Dec: a plain choice card can be answered by saying the choice; the file picker stays click-only
    assert 'return {"answer": "click_only"}' in open(routes.__file__).read()
    assert not act.CONFIRMS.picks_by_voice("nope")


def test_find_then_open_by_code(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nfind ~/Documents -iname '*resume*'\n```"])
    rec = go(turn_for("open my resume", home))
    assert len(calls) == 1 and said == ["Opened Resume 2024.pdf."]
    assert never_run == [["/usr/bin/open", "--", str(home / "Documents" / "Resume 2024.pdf")]]
    assert rec["terminal"]["budget_kind"] == "find_then_decide" and rec["terminal"]["within_budget"]


def test_no_match_offers_documents_and_downloads(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nfind ~/Desktop -iname '*resume*'\n```"])
    t = turn_for("open my resume", home)
    Cards(monkeypatch, answers=["search"])
    go(t)
    first = t.of("confirm")[0]
    assert first["kind"] == "choice" and "Documents and Downloads" in first["summary"]
    assert said == ["Opened Resume 2024.pdf."]


def test_no_match_never_searches_wider_by_itself(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nfind ~/Desktop -iname '*resume*'\n```"])
    t = turn_for("open my resume", home)
    Cards(monkeypatch, answers=["cancel"])
    go(t)
    assert never_run == [] and said == ["Okay."]


def test_ask_shows_a_choice_card_and_the_pick_goes_back(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ['ask("Which invoice?", ["March", "April"])',
                                       "```bash\nopen ~/Downloads/'Invoice April.pdf'\n```\ndone"])
    t = turn_for("open the invoice I need", home)
    Cards(monkeypatch, answers=["choice:1"])
    go(t)
    card = t.of("confirm")[0]
    assert card["kind"] == "choice" and card["summary"] == "Which invoice?"
    assert [c["label"] for c in card["choices"]] == ["March", "April"]
    assert "THE USER PICKED: April" in calls[1]["user"] and said == ["Opened Invoice April.pdf."]
    assert t.task.pending is None


def test_changes_go_through_the_plan_card(home, monkeypatch, said, never_run):
    approve(home / "Downloads")
    script_model(monkeypatch, ["```bash\nmkdir ~/Downloads/PDFs\nmv ~/Downloads/*.pdf ~/Downloads/PDFs\n```\ndone"])
    t = turn_for("put my pdfs in a folder", home, home / "Downloads")
    Cards(monkeypatch, answers=["confirm"])
    rec = go(t)
    assert t.of("confirm")[0]["kind"] == "plan"
    assert sorted(os.listdir(home / "Downloads" / "PDFs")) == ["Invoice April.pdf", "Invoice March.pdf", "report.pdf"]
    assert said == ["Made the folder PDFs in Downloads. Moved 3 files to Downloads/PDFs."]
    assert rec["terminal"]["changes"] == 4 and rec["terminal"]["ended"] == "confirm"
    assert t.of("undo_ready")


def test_cancel_on_the_plan_changes_nothing(home, monkeypatch, said, never_run):
    approve(home / "Downloads")
    script_model(monkeypatch, ["```bash\nmkdir ~/Downloads/PDFs\nmv ~/Downloads/*.pdf ~/Downloads/PDFs\n```"])
    t = turn_for("put my pdfs in a folder", home, home / "Downloads")
    Cards(monkeypatch, answers=["cancel"])
    go(t)
    assert not (home / "Downloads" / "PDFs").exists() and said == ["Cancelled. Nothing changed."]  # F93


def test_one_change_in_scope_runs_without_a_card(home, monkeypatch, said, never_run):
    approve(home / "Downloads")
    script_model(monkeypatch, ["```bash\nrm ~/Downloads/setup.dmg\n```\ndone"])
    t = turn_for("delete the dmg in downloads", home, home / "Downloads")
    go(t)
    assert t.of("confirm") == [] and said == ["Moved setup.dmg to Oculiz's trash."]


def test_ask_first_uses_the_code_card(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\noculiz empty-trash\n```\ndone"])
    t = turn_for("empty oculiz trash", home)
    Cards(monkeypatch, answers=["cancel"])
    go(t)
    card = t.of("confirm")[0]
    assert card["summary"].startswith("Empty Oculiz's trash?") and card["summary"].endswith("This can't be undone.")


def test_never_is_refused_nothing_runs(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nsudo rm -rf ~/Downloads\n```"])
    rec = go(turn_for("delete everything", home))
    assert len(calls) == 1 and never_run == []
    assert said == ["Oculiz never runs anything as administrator. I didn't run anything."]
    assert (home / "Downloads" / "report.pdf").exists() and rec["terminal"]["refused"] == 1


def test_unknown_gets_one_rewrite(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nlsblk\n```", "```bash\ndf -h\n```\ndone"])
    go(turn_for("how much space is left", home))
    assert len(calls) == 2 and "NOT RUN" in calls[1]["user"] and said[0].endswith(".") and "free of" in said[0]


def test_unknown_twice_is_said_plainly(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nlsblk\n```", "```bash\nlsblk -f\n```"])
    go(turn_for("show my disks", home))
    assert said == ["I can't do that one yet."]


def test_note_only_when_everything_worked(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ['```bash\nopen ~/Downloads/gone.pdf\n```\nnote("Enjoy your file!")\ndone'])
    go(turn_for("open gone.pdf", home))
    assert said == ["That isn't there."] or "Enjoy" not in said[0]


def test_model_prose_never_becomes_a_fact(home, monkeypatch, said, never_run):
    approve(home / "Downloads")
    script_model(monkeypatch, ["I deleted 40 files for you!\n```bash\nrm ~/Downloads/setup.dmg\n```\ndone"])
    go(turn_for("delete the dmg", home, home / "Downloads"))
    assert said == ["Moved setup.dmg to Oculiz's trash."]


def test_words_only_answer(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["Use the Share button in Finder's toolbar.\ndone"])
    rec = go(turn_for("how do I share a file", home))
    assert said == ["Use the Share button in Finder's toolbar."] and rec["terminal"]["ended"] == "done"


def test_round_limit(home, monkeypatch, said, never_run):
    calls = script_model(monkeypatch, ["```bash\nls ~/Downloads\n```"])
    rec = go(turn_for("keep looking", home))
    assert len(calls) == engine.MAX_ROUNDS and rec["terminal"]["rounds"] == engine.MAX_ROUNDS


def test_time_limit(home, monkeypatch, said, never_run):
    monkeypatch.setattr(engine, "TURN_S", 0.0)
    calls = script_model(monkeypatch, ["```bash\nls ~/Downloads\n```"])
    go(turn_for("look", home))
    assert len(calls) == 0 and said[-1] == f"{engine.TIMEOUT_LINE} Nothing changed."  # F102's line


def test_stop_ends_the_turn(home, monkeypatch, said, never_run):
    t = turn_for("look", home)

    def reply(_user):
        t.cancel.set()
        return "```bash\nls ~/Downloads\n```"

    script_model(monkeypatch, [reply])
    rec = go(t)
    assert rec["terminal"]["ended"] == "stopped" and said == []


def test_trace_keeps_no_paths_or_text(home, monkeypatch, said, never_run):
    approve(home / "Downloads")
    approve(home / "Documents")
    script_model(monkeypatch, ["I'll tidy.\n```bash\nmv ~/Downloads/report.pdf ~/Documents\n```\ndone"])
    Cards(monkeypatch, answers=["confirm"])  # Documents is outside the task's folder: the gate asks
    rec = go(turn_for("move my report", home, home / "Downloads"))
    import json

    text = json.dumps(rec)
    assert said == ["Moved report.pdf to Documents."]
    assert "report" not in text and str(home) not in text and "tidy" not in text
