"""Live, 23 Dec: "an excel sheet of monthly sales for 6 products ... with a column chart of all 6 products and a pivot
table of total sales by product" made a chart of Product A only and no pivot (the chart line took one column, the
pivot needed a Product column the wide table doesn't have)."""

import io
import zipfile

from backend.companion import deliverables as d

LINES = ["# Monthly sales",
         "| Month | Product A | Product B | Product C |",
         "| Jan | 100 | 200 | 300 |",
         "| Feb | 110 | 210 | 310 |",
         "| Mar | 120 | 220 | 320 |",
         "chart: column all vs Month",
         "pivot: sum Sales by Product"]


def _xlsx(lines):
    data, specs = d.xlsx_build(d.parse(lines))
    return zipfile.ZipFile(io.BytesIO(data)), specs


def test_chart_of_all_columns_has_a_series_each():
    z, _ = _xlsx(LINES)
    chart = next(z.read(n).decode() for n in z.namelist() if n.startswith("xl/charts/chart"))
    assert chart.count("<c:ser>") == 3


def test_named_columns_chart_and_one_column_still_work():
    header = ["Month", "Product A", "Product B", "Product C"]
    rows = [["Jan", "1", "2", "3"]]
    assert d.chart_columns("Product A, Product C", header, rows, 0) == [1, 3]
    assert d.chart_columns("Product B", header, rows, 0) == [2]
    assert d.chart_columns("all products", header, rows, 0) == [1, 2, 3]
    assert d.chart_columns("Nope", header, rows, 0) == []


def test_a_pivot_by_what_the_columns_are_is_made_from_a_long_table():
    z, specs = _xlsx(LINES)
    sheets = z.read("xl/workbook.xml").decode()
    assert "Data by Product" in sheets and "Pivot" in sheets
    assert specs, "Excel gets a real PivotTable from the long table"
    header, rows = d.melt(["Month", "A", "B"], [["Jan", "1", "2"], ["Total", "1", "2"]], "Product", "Sales")
    assert header == ["Month", "Product", "Sales"] and rows == [["Jan", "A", "1"], ["Jan", "B", "2"]]


def test_a_deck_chart_of_all_columns_has_every_series():
    from pptx import Presentation

    data = d.render("x.pptx", ["# Sales", "## By month", *LINES[1:5], "chart: column all vs Month"])
    prs = Presentation(io.BytesIO(data))
    charts = [sh.chart for sl in prs.slides for sh in sl.shapes if sh.has_chart]
    assert charts and len(list(charts[0].plots[0].series)) == 3
