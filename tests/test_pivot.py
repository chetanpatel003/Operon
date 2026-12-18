"""Pivots, app-native first (architecture item 1, 18 Dec): a `pivot:` line makes a summary of live formulas in the
workbook itself, which Excel then turns into a real PivotTable when it's installed; Word, PDF and decks get the same
numbers as a table. Live, 18 Dec: A7 asked for a pivot and got none."""

from __future__ import annotations

import io
import re
import zipfile

from backend.companion import deliverables as D
from backend.companion.platform import docs, office

LINES = ["# Sales", "| Region | Month | Sales |", "|---|---|---|", "| North | Jan | 1,200 |", "| South | Jan | 800 |",
         "| North | Feb | 1,500 |", "| South | Feb | 700 |", "| Total | | =SUM(C2:C5) |"]


def _cells(data: bytes, n: int) -> dict:
    x = zipfile.ZipFile(io.BytesIO(data)).read(f"xl/worksheets/sheet{n}.xml").decode()
    return {r: (f, v) for r, f, v in re.findall(r'<c r="(\w+)"[^>]*>(?:<f>([^<]*)</f>)?(?:<v>([^<]*)</v>)?', x)}


def test_a_pivot_line_parses_with_and_without_a_function():
    got = [b for b in D.parse(["pivot: sum Sales by Region and Month", "pivot table: Sales by Region",
                               "pivot: count by Month", "pivot: average of Sales by Region"]) if b["kind"] == "pivot"]
    assert [(b["func"], b["y"], b["rows"], b["cols"]) for b in got] == [
        ("sum", "Sales", "Region", "Month"), ("sum", "Sales", "Region", ""), ("count", "", "Month", ""),
        ("average", "Sales", "Region", "")]


def test_the_workbook_pivot_is_live_formulas_with_their_values_and_skips_the_total_row():
    data = D.render("x.xlsx", LINES + ["pivot: sum Sales by Region and Month"])
    c = _cells(data, 2)
    assert c["B2"] == ("SUMIFS('Sales'!$C$2:$C$5, 'Sales'!$A$2:$A$5, $A2, 'Sales'!$B$2:$B$5, B$1)", "1200.0")
    assert c["D2"][1] == "2700.0" and c["D4"] == ("SUM(D2:D3)", "4200.0")  # 4,200, not 8,400 with the Total row
    [spec] = D.pivot_specs("x.xlsx", LINES + ["pivot: sum Sales by Region and Month"])
    assert spec == {"source": "Sales", "last_row": 5, "ncols": 3, "sheet": "Pivot", "rows": "Region",
                    "cols": "Month", "values": "Sales", "func": "sum"}


def test_word_pdf_and_decks_get_the_same_numbers_as_a_table():
    blocks = D._settled(D.parse(LINES + ["pivot: average Sales by Region"]))
    assert blocks[-1] == {"kind": "table", "header": ["Region", "Average of Sales"],
                          "rows": [["North", "1,350"], ["South", "750"], ["Grand Total", "1,050"]]}


def test_a_pivot_on_a_missing_column_is_said_not_guessed():
    data = D.render("x.xlsx", LINES + ["pivot: sum Profit by Region"])
    assert D.pivot_specs("x.xlsx", LINES + ["pivot: sum Profit by Region"]) == []
    assert b"No pivot" in zipfile.ZipFile(io.BytesIO(data)).read("xl/sharedStrings.xml")


def test_make_asks_excel_for_real_pivottables_and_keeps_the_formulas_without_it(tmp_path, monkeypatch):
    from files_harness import approve, reset

    reset()
    approve(str(tmp_path))
    asked = []
    monkeypatch.setattr(office, "pivots", lambda path, specs: asked.append((path, specs)) or [False] * len(specs))
    out = docs.make(str(tmp_path / "sales.xlsx"), LINES + ["pivot: sum Sales by Region"], "t1")
    assert asked and asked[0][0] == out["path"] and asked[0][1][0]["rows"] == "Region"
    assert "live formulas" in out["note"]
    monkeypatch.setattr(office, "pivots", lambda path, specs: [True] * len(specs))
    out = docs.make(str(tmp_path / "sales.xlsx"), LINES + ["pivot: sum Sales by Region"], "t1")
    assert "note" not in out and out["path"].endswith("sales (2).xlsx")


def test_no_office_means_no_pivottable_and_no_error():
    office.use(office.NoOffice())
    try:
        assert office.pivots("x.xlsx", [{"sheet": "Pivot"}]) == [False]
    finally:
        office.use(None)
