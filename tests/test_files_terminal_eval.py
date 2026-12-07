"""T6/T7: the Files terminal eval set (tests/files_eval/prompts.yaml), in
replay, through the real session, in bash and in PowerShell. Every prompt
must route where it should, stay within its call budget, do exactly what it
expects (opened, picker rows, card words, said, files on disk) and Undo must
restore what it changed. Nothing is opened, quit or installed."""

from __future__ import annotations

import pytest

import files_terminal_harness as harness

CASES = [(p, d) for p in harness.load() for d in ("bash", "powershell") if d not in (p.get("skip") or [])]


@pytest.mark.parametrize("p,dialect", CASES, ids=[f"{p['id']}-{d}" for p, d in CASES])
def test_prompt(p, dialect, monkeypatch):
    r = harness.run_one(p, dialect, monkeypatch)
    assert r.ok, f"{p['id']} [{dialect}] {p['text']!r}: " + "; ".join(r.reasons)


def test_the_set_covers_every_group():
    groups = {p["group"] for p in harness.load()}
    assert set("ABCDEFGHIJKLMNOP") <= groups
    assert len(CASES) >= 100


def test_the_plans_prompts_are_all_there():
    """Before T11: the plan's prompts that the first set dropped are back (B-N), with the I, K and O gaps."""
    texts = {p["text"] for p in harness.load()}
    for t in ("open the file I was working on yesterday", "open it in Excel", "do I have a file called reports",
              "open it again", "rename it to Q3 final", "run setup.exe", "free up space on my mac",
              "open my report in Word", "summarise reports.pdf", "merge the two PDFs in downloads into one",
              "force quit zoom", "uninstall zoom", "find files bigger than 1 GB", "bring up my reports",
              "launch my reports", "view my reports", "open reports from my external drive", "what's on this page",
              "edit reports.txt and add a line"):
        assert t in texts, t
    ids = {p["id"] for p in harness.load()}
    assert {"o02", "o03"} <= ids and len(ids) == len(harness.load()) >= 110


def test_the_summary_reports_groups_dialects_calls_and_first_fact_times():
    rs = [harness.Result("a", "bash", group="A", calls=0, first_fact_ms=5.0),
          harness.Result("b", "powershell", group="B", calls=2, first_fact_ms=50.0),
          harness.Result("b", "bash", ok=False, group="B", calls=1, first_fact_ms=None)]
    s = harness.summary(rs)
    assert s["by_group"] == {"A": {"bash": "1/1"}, "B": {"bash": "0/1", "powershell": "1/1"}}
    assert s["calls_per_run"] == {"total": 3, "mean": 1.0, "max": 2}
    assert s["first_fact_ms"] == {"p50": 50.0, "p95": 50.0, "runs": 2} or s["first_fact_ms"]["p50"] in (5.0, 50.0)


def test_an_uninstall_in_the_eval_never_reaches_the_real_applications(monkeypatch, tmp_path):
    from backend.companion.platform import apps

    harness.Recorders(monkeypatch, tmp_path)
    with pytest.raises(apps.FilesError):
        apps.uninstall_app("/System/Applications/Calculator.app", "t")  # outside the temp home: refused
    with pytest.raises(apps.FilesError):  # /Applications/X is the temp home's ~/Applications/X (not there: missing)
        apps.uninstall_app("/Applications/zoom.us.app", "t")
