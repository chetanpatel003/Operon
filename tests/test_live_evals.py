"""The live checks (architecture item 6): cases judged by code, every card answered No, a report per run."""

from __future__ import annotations

import io
import json
import zipfile

from backend.companion.engine import evals


def _events(script):
    async def gen(words):
        for ev in script:
            yield ev
    return gen


async def test_a_case_passes_on_what_was_said_and_fails_on_a_card():
    declined = []
    case = {"id": "B1", "words": "18% GST on 45000", "settle_s": 0,
            "checks": [{"said": "8,?100"}, {"not_said": "couldn't"}, {"cards_at_most": 0}]}
    r = await evals.run_case(case, _events([{"type": "line", "text": "GST is ₹8,100; total ₹53,100."}]),
                             declined.append, front=lambda: "")
    assert r.passed and r.said == ["GST is ₹8,100; total ₹53,100."]
    r = await evals.run_case(case, _events([{"type": "confirm", "id": "c1", "summary": "Open Excel?"},
                                            {"type": "line", "text": "8100"}]), declined.append, front=lambda: "")
    assert not r.passed and declined == ["c1"] and r.cards == ["Open Excel?"]  # answered No, and counted


async def test_a_made_file_is_checked_for_its_parts(tmp_path):
    f = tmp_path / "sales.xlsx"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("xl/pivotTables/pivotTable1.xml", "<x/>")
    case = {"id": "A7", "words": "x", "settle_s": 0,
            "checks": [{"file": str(tmp_path / "*.xlsx"), "zip_has": "xl/pivotTables/"},
                       {"file": str(tmp_path / "*.xlsx"), "zip_has": "xl/charts/"}]}
    r = await evals.run_case(case, _events([]), lambda cid: None, front=lambda: "")
    assert [c["ok"] for c in r.checks] == [True, False] and "has no xl/charts/" in r.checks[1]["why"]


async def test_a_case_that_hangs_is_reported_and_the_run_goes_on():
    async def slow(words):
        import asyncio

        await asyncio.sleep(5)
        yield {"type": "line", "text": "late"}

    report = await evals.run_all([{"id": "H", "words": "x", "wait_s": 0.2, "settle_s": 0, "checks": []},
                                  {"id": "OK", "words": "y", "settle_s": 0, "checks": []}],
                                 events=lambda w: slow(w) if w == "x" else _events([])(w),
                                 answer_card=lambda c: None, front=lambda: "")
    assert report["total"] == 2 and report["passed"] == 1
    assert "still running" in report["cases"][0]["error"]


def test_the_shipped_cases_parse_and_use_only_known_checks():
    from pathlib import Path

    cases = json.loads((Path(__file__).parents[1] / "tools" / "live-cases.json").read_text(encoding="utf-8"))["cases"]
    known = {"said", "not_said", "cards_at_most", "file", "front"}
    assert cases and all(c["words"] and all(known & set(ch) for ch in c["checks"]) for c in cases)
