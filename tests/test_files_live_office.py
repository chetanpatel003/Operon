"""Files on a document that is open in Excel or Word, with a stand-in for Office (tests never touch the real one).

The case from a real PC: a CSV open in Excel with a second sheet typed there and never saved, and "in sheet 1,
build the chart of qty v stop". Files read the CSV on disk, made a different workbook, and Windows asked which
app to open it with, behind everything, while Oculiz said "Opened"."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

import files_terminal_harness as H
from files_harness import reset

from backend.companion.platform import office
from backend.companion.platform.files import FilesError
from backend.companion.terminal import words

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

NAME = "Friday_Short_Strategy_All_Trades"
CSV = "Symbol,Entry,Exit\nAAA,70,71\nBBB,72,73\n"
SHEET1 = [["Entry", "Exit", "Stop", "Qty"], [74, 73.45, 76.22, 151], [73.75, 73.2, 75.96, 156],
          [73.6, 72, 75.8, 163]]


def _rc(a1: str) -> tuple[int, int]:
    m = re.fullmatch(r"([A-Z]+)(\d+)", a1)
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)), col


def _span(span: str):
    a, _, b = span.partition(":")
    r1, c1 = _rc(a)
    r2, c2 = _rc(b or a)
    return r1, c1, r2, c2


class Book:
    def __init__(self, sheets: dict, active: str):
        self.grids = {n: {(r + 1, c + 1): v for r, row in enumerate(rows) for c, v in enumerate(row)}
                      for n, rows in sheets.items()}
        self.active, self.saved, self.charts, self.bolded, self.formats = active, True, [], set(), {}
        self.text: list[str] = []


class Office:
    """The driver office.py talks to, in memory."""
    live_chart = True
    live_text = True

    def __init__(self):
        self.books: dict[str, Book] = {}
        self.front_path = ""
        self.shown: list[str] = []
        self.log: list[tuple] = []
        self.can_front = True

    def add(self, path, sheets, active, front=True) -> Book:
        book = self.books[str(path)] = Book(sheets, active)
        if front:
            self.front_path = str(path)
        return book

    def _b(self, path) -> Book:
        for p, b in self.books.items():
            if office.same(p, path):
                return b
        raise FilesError("missing", "not open")

    def installed(self, kind):
        return True

    def documents(self):
        return list(self.books)

    def front(self):
        return self.front_path

    def open(self, path):
        self.log.append(("open", str(path)))
        if not any(office.same(p, path) for p in self.books):
            self.books[str(path)] = Book({"Sheet1": [["Item", "Price"], ["Pen", 2], ["Pad", 5]]}, "Sheet1")

    def saved(self, path):
        return self._b(path).saved

    def save(self, path):
        self.log.append(("save", str(path)))
        self._b(path).saved = True

    def save_as(self, path, new):
        self.log.append(("save_as", str(path), str(new)))
        book = self._b(path)
        del self.books[next(p for p in self.books if office.same(p, path))]
        self.books[str(new)] = book
        book.saved = True
        Path(new).write_bytes(b"workbook")

    def close(self, path):
        self.log.append(("close", str(path)))
        del self.books[next(p for p in self.books if office.same(p, path))]

    def activate(self, path, sheet):
        self.shown.append(str(path))
        return self.can_front

    def sheets(self, path):
        b = self._b(path)
        return list(b.grids), b.active

    def size(self, path, sheet):
        g = self._b(path).grids[sheet]
        return 1, 1, max(r for r, _ in g), max(c for _, c in g)

    def read(self, path, sheet, row, col, rows, cols):
        g = self._b(path).grids[sheet]
        return [[g.get((row + i, col + j)) for j in range(cols)] for i in range(rows)]

    def add_chart(self, path, sheet, spec):
        b = self._b(path)
        b.charts.append((sheet, dict(spec)))
        b.saved = False
        return f"Chart {len(b.charts)}"

    def remove_chart(self, path, sheet, name):
        self._b(path).charts.pop()

    def add_sheet(self, path, wanted, rows):
        self._b(path).grids[wanted] = {(r + 1, c + 1): v for r, row in enumerate(rows) for c, v in enumerate(row)}
        return wanted

    def remove_sheet(self, path, sheet):
        del self._b(path).grids[sheet]

    def cells(self, path, sheet, span):
        r1, c1, r2, c2 = _span(span)
        g = self._b(path).grids[sheet]
        return {"formula": [[g.get((r, c), "") for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)],
                "bold": False, "format": "General"}

    def put_back(self, path, sheet, span, before):
        r1, c1, _, _ = _span(span)
        g = self._b(path).grids[sheet]
        for i, row in enumerate(before["formula"]):
            for j, v in enumerate(row):
                g[(r1 + i, c1 + j)] = v

    def write(self, path, sheet, span, value):
        r1, c1, r2, c2 = _span(span)
        b = self._b(path)
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                b.grids[sheet][(r, c)] = value[r - r1][c - c1] if isinstance(value, list) else value
        b.saved = False

    def bold(self, path, sheet, span, on):
        b = self._b(path)
        b.bolded.add((sheet, span))
        b.saved = False

    def number_format(self, path, sheet, span, fmt):
        b = self._b(path)
        b.formats[(sheet, span)] = fmt
        b.saved = False

    def sort(self, path, sheet, span, col, desc):
        r1, c1, r2, c2 = _span(span)
        g = self._b(path).grids[sheet]
        rows = [[g.get((r, c)) for c in range(c1, c2 + 1)] for r in range(r1 + 1, r2 + 1)]
        rows.sort(key=lambda x: x[col - c1], reverse=desc)
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                g[(r1 + 1 + i, c1 + j)] = v

    def append(self, path, texts):
        b = self._b(path)
        start = len(b.text)
        b.text += texts
        b.saved = False
        return {"start": start, "end": len(b.text), "text": "\n".join(texts)}

    def remove_text(self, path, added):
        del self._b(path).text[added["start"]:added["end"]]
        return True


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    office.use(None)
    reset()


@pytest.fixture
def xl():
    fake = Office()
    office.use(fake)
    return fake


class Run:
    def __init__(self, tmp_path: Path, monkeypatch):
        self.tmp = tmp_path / "run"
        self.tmp.mkdir()
        self.home = self.tmp / "home"
        self.mp = monkeypatch
        self.prompts: list[str] = []
        monkeypatch.setattr(H.run_tmp, "mkdtemp", lambda prefix="": str(self.tmp))
        monkeypatch.setattr(H.run_tmp, "remove", lambda path: None)

    def __call__(self, text, lines, answers=(), files=None, undo=False):
        reply = "```powershell\n" + "\n".join(lines) + "\n```\ndone"
        p = {"id": "live", "text": text, "replies": {"any": [reply]}, "answers": list(answers),
             "files": files or {}, "undo": undo, "expect": {}}
        with self.mp.context() as mp:
            r = H.run_one(p, "powershell", mp)
        assert not r.unsafe, r.unsafe
        return r


@pytest.fixture
def run(tmp_path, monkeypatch):
    return Run(tmp_path, monkeypatch)


def csv_open(run, xl) -> Path:
    csv = run.home / "Downloads" / (NAME + ".csv")
    xl.add(csv, {NAME[:31]: [["Symbol", "Entry", "Exit"], ["AAA", 70, 71]], "Sheet1": SHEET1}, "Sheet1")
    return csv


# -- the real request -------------------------------------------------------------------------------------------------
def test_chart_goes_on_sheet1_of_the_open_file_from_its_own_cells(run, xl):
    csv = csv_open(run, xl)
    r = run(f"{csv}, in sheet 1, build the chart of qty v stop",
            [f'oculiz sheet chart "{csv}" "Qty" vs "Stop" on "sheet 1"'], files={f"Downloads/{NAME}.csv": CSV})
    assert r.profile == "files" and r.calls == 1, (r.profile, r.said)
    new = csv.with_suffix(".xlsx")
    book = xl._b(new)  # the window now holds the workbook; the CSV can't keep a chart
    sheet, spec = book.charts[0]
    assert sheet == "Sheet1" and spec["data_sheet"] == "Sheet1"
    assert (spec["x"], spec["y"], spec["first"], spec["last"]) == (3, 4, 2, 4)  # Stop and Qty, Sheet1's rows
    assert csv.read_text(encoding="utf-8") == CSV
    assert str(new) in xl.shown
    assert "on Sheet1" in r.said and "CSV is unchanged" in r.said, r.said


def test_the_model_is_told_what_is_open(run, xl):
    csv_open(run, xl)
    said = office.describe(str(run.home / "Downloads" / (NAME + ".csv")), "~/Downloads/x.csv")
    assert "OPEN NOW in Excel" in said and 'sheet "Sheet1" A1:D4' in said and "Entry | Exit | Stop | Qty" in said


# -- this file, or a copy ----------------------------------------------------------------------------------------------
def test_asks_when_the_words_do_not_say_where(run, xl):
    path = run.home / "Downloads" / "sales.xlsx"
    xl.add(path, {"Sheet1": SHEET1}, "Sheet1")
    r = run("add a total column to sales.xlsx for me please", [f'oculiz sheet set "{path}" E1 Total'],
            answers=["choice:0"], files={"Downloads/sales.xlsx": "x"})
    # "to sales.xlsx" says which file, so there is nothing to ask
    assert xl._b(path).grids["Sheet1"][(1, 5)] == "Total", r.said


def test_a_copy_is_made_when_picked(run, xl):
    path = run.home / "Downloads" / "sales.xlsx"
    xl.add(path, {"Sheet1": SHEET1}, "Sheet1")
    r = run("bold the header row", [f'oculiz sheet bold "{path}" A1:D1'], answers=["choice:1"],
            files={"Downloads/sales.xlsx": "x"})
    copy = path.with_name("sales (copy).xlsx")
    assert ("save_as", str(path), str(copy)) in xl.log, (xl.log, r.said)
    assert xl._b(copy).bolded == {("Sheet1", "A1:D1")}
    assert "sales.xlsx is unchanged" in r.said, r.said


def test_cancel_changes_nothing(run, xl):
    path = run.home / "Downloads" / "sales.xlsx"
    xl.add(path, {"Sheet1": SHEET1}, "Sheet1")
    r = run("bold the header row", [f'oculiz sheet bold "{path}" A1:D1'], answers=["cancel"],
            files={"Downloads/sales.xlsx": "x"})
    assert not xl._b(path).bolded and "Nothing changed" in r.said, r.said


@pytest.mark.parametrize("text, said", [
    ("in sheet 1, build the chart of qty v stop", "here"),
    ("add a total to this file", "here"),
    ("make the header bold in budget.xlsx", "here"),
    ("chart it but don't touch the original", "copy"),
    ("put the chart in a new file", "copy"),
    ("do it on a copy", "copy"),
    ("bold the header row", ""),
])
def test_where_the_words_say(text, said):
    assert words.where_said(text, ["budget.xlsx"]) == said


# -- cells -------------------------------------------------------------------------------------------------------------
def test_new_column_and_sort_on_the_open_sheet(run, xl):
    path = run.home / "Downloads" / "sales.xlsx"
    book = xl.add(path, {"Sheet1": SHEET1}, "Sheet1")
    r = run("in this sheet add a risk column and sort by qty biggest first",
            [f'oculiz sheet set "{path}" E1 Risk', f"oculiz sheet fill \"{path}\" E2:E4 '=C2-A2'",
             f'oculiz sheet sort "{path}" Qty desc'], files={"Downloads/sales.xlsx": "x"})
    g = book.grids["Sheet1"]
    assert g[(1, 5)] == "Risk" and g[(2, 5)] == "=C2-A2", (g, r.said)
    assert g[(2, 4)] == 163 and book.saved, r.said


def test_unsaved_typing_is_left_for_the_user_to_save(run, xl):
    path = run.home / "Downloads" / "sales.xlsx"
    book = xl.add(path, {"Sheet1": SHEET1}, "Sheet1")
    book.saved = False
    r = run("in this sheet bold the header", [f'oculiz sheet bold "{path}" A1:D1'], files={"Downloads/sales.xlsx": "x"})
    assert not book.saved and ("save", str(path)) not in xl.log and "Ctrl+S" in r.said, r.said


def test_a_closed_workbook_is_opened_then_changed(run, xl):
    path = run.home / "Downloads" / "sales.xlsx"
    r = run("set B2 to 9 in sales.xlsx", [f'oculiz sheet set "{path}" B2 9'], files={"Downloads/sales.xlsx": "x"})
    assert ("open", str(path)) in xl.log and xl._b(path).grids["Sheet1"][(2, 2)] == 9, (xl.log, r.said)
    assert str(path) in xl.shown


def test_undo_takes_a_live_change_back(run, xl):
    path = run.home / "Downloads" / "sales.xlsx"
    book = xl.add(path, {"Sheet1": SHEET1}, "Sheet1")
    r = run("in this sheet set A1 to Open", [f'oculiz sheet set "{path}" A1 Open'], files={"Downloads/sales.xlsx": "x"},
            undo=True)
    assert book.grids["Sheet1"][(1, 1)] == "Entry", (book.grids, r.said)


@pytest.mark.parametrize("formula", ["=WEBSERVICE(\"http://x\")", "=cmd|' /C calc'!A0", "=HYPERLINK(A1)",
                                     "@SUM(1)+IMAGE(A1)"])
def test_formulas_that_reach_outside_are_refused(formula):
    with pytest.raises(FilesError):
        office.check_formula(formula)


@pytest.mark.parametrize("formula", ["=SUM(A2:A9)", "=(C2-A2)*D2", "-12.5", "Total | notes"])
def test_ordinary_values_are_written(formula):
    office.check_formula(formula)


@pytest.mark.parametrize("wanted, got", [("sheet 1", "Sheet1"), ("Sheet1", "Sheet1"), ("2", "Sheet1"), ("", "Data")])
def test_which_sheet(wanted, got):
    assert office.pick_sheet(["Data", "Sheet1"], wanted, "Data") == got


# -- Word --------------------------------------------------------------------------------------------------------------
def test_text_is_added_to_the_open_document(run, xl):
    path = run.home / "Documents" / "notes.docx"
    book = xl.add(path, {}, "")
    r = run("add 'happy birthday' to notes.docx", [f'oculiz doc append "{path}" "happy birthday"'],
            files={"Documents/notes.docx": "x"})
    assert book.text == ["happy birthday"] and book.saved and str(path) in xl.shown, r.said


# -- finding the document in front ---------------------------------------------------------------------------------------
def test_words_about_a_sheet_go_to_files_when_excel_is_in_front(run, xl):
    path = run.home / "Downloads" / "sales.xlsx"
    xl.add(path, {"Sheet1": SHEET1}, "Sheet1")
    r = run("make the header cells bold in this sheet", [f'oculiz sheet bold "{path}" A1:D1'],
            files={"Downloads/sales.xlsx": "x"})
    assert r.profile == "files", (r.profile, r.said)


@pytest.mark.parametrize("text, about", [
    ("add a total column", True), ("chart qty against stop", True), ("bold the header row", True),
    ("how do I add a chart", False), ("reply to this email with the total", False), ("what's the weather", False),
])
def test_what_counts_as_work_on_a_document(text, about):
    assert words.edits_document(text) is about


# -- opening ------------------------------------------------------------------------------------------------------------
def test_opened_is_said_only_when_it_is_in_front(run, xl):
    xl.can_front = False
    path = run.home / "Documents" / "plan.xlsx"
    r = run(f"open {path}", [f'Invoke-Item "{path}"'], files={"Documents/plan.xlsx": "x"})
    if os.name == "nt":
        assert "taskbar" in r.said, r.said


def test_scripts_close_an_open_workbook_and_bring_it_back(xl, tmp_path):
    p = tmp_path / "a.xlsx"
    p.write_bytes(b"x")
    book = xl.add(p, {"Sheet1": SHEET1}, "Sheet1")
    book.saved = False
    name = office.release(str(p))
    assert name and ("save", str(p)) in xl.log and ("close", str(p)) in xl.log
    office.restore(name)
    assert ("open", str(p)) in xl.log
