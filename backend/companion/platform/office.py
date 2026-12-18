"""Excel and Word as the user has them: what is open, changing it where it is,
and showing it. Files edits an open document in its own app (so unsaved sheets
are seen and nothing is "open in another program"), and opens a closed one after
working on it, brought to the front and only called open once it can be seen.

office_win.py talks to Office through COM, office_mac.py through AppleScript.
Everything that decides anything is here, so both behave the same.

Saving: a document with no unsaved changes of the user's is saved after ours; one
with unsaved changes is left for them to save. A CSV can't hold a chart or a
second sheet, so it is saved as an .xlsx beside it and the CSV is never written."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .. import officefiles as O
from .files import FilesError

KINDS = {".xlsx": "excel", ".xlsm": "excel", ".xlsb": "excel", ".xls": "excel", ".csv": "excel", ".tsv": "excel",
         ".docx": "word", ".doc": "word", ".pptx": "powerpoint", ".ppt": "powerpoint"}
APP_NAMES = {"excel": "Excel", "word": "Word", "powerpoint": "PowerPoint"}
TEXT_KINDS = (".csv", ".tsv")
LIVE_POINTS = 30_000       # more rows than this are charted from an even sample
SAMPLE_POINTS = 5_000
UNDO_CELLS = 100_000       # a sort bigger than this isn't kept for Undo
FILL_CELLS = 1_000_000


def kind_of(path: str) -> str:
    return KINDS.get(os.path.splitext(str(path))[1].lower(), "")


def same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


class NoOffice:
    """No Office to talk to (Linux, the tests, or neither app installed): files are worked on as files."""
    live_chart = False
    live_text = False

    def installed(self, kind: str) -> bool:
        return False

    def documents(self) -> list[str]:
        return []

    def front(self) -> str:
        return ""


_override = None


def use(driver) -> None:
    """Tests put a fake here; None goes back to the real one."""
    global _override
    _override = driver


_real = None


def driver():
    if _override is not None:
        return _override
    if "pytest" in sys.modules and not os.environ.get("OCULIZ_REAL_OFFICE"):
        return NoOffice()  # tests never touch the user's Excel or Word
    global _real
    if _real is None:
        try:
            if sys.platform == "win32":
                from .office_win import WinOffice

                _real = WinOffice()
            elif sys.platform == "darwin":
                from .office_mac import MacOffice

                _real = MacOffice()
            else:
                _real = NoOffice()
        except ImportError:
            _real = NoOffice()
    return _real


# -- what is open ----------------------------------------------------------------------------------------------------
def documents() -> list[str]:
    try:
        return driver().documents()
    except (FilesError, OSError):
        return []


def open_name(path: str) -> str:
    """The open document that is this file, as its app names it; "" when it isn't open."""
    if not kind_of(path):
        return ""
    return next((d for d in documents() if same(d, path)), "")


def front() -> str:
    """The document in the Office window the user is looking at, or ""."""
    try:
        return driver().front()
    except (FilesError, OSError):
        return ""


def installed(path: str) -> bool:
    k = kind_of(path)
    return bool(k) and driver().installed(k)


# -- what the model is told about it ---------------------------------------------------------------------------------
def _cell(v) -> str:
    s = "" if v is None else str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
    return re.sub(r"[\r\n\t|]+", " ", s)[:28]


def _col_letter(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _row_line(row) -> str:
    return " | ".join(_cell(v) for v in row[:20])


def describe(path: str, shown: str) -> str:
    """A few lines on a document: whether it is open, its sheets, their headers and a sample row. `shown` is the
    path as the model should write it."""
    k = kind_of(path)
    if not k:
        return ""
    name = open_name(path)
    d = driver()
    try:
        if name and k == "excel":
            sheets, active = d.sheets(name)
            lines = [f"OPEN NOW in Excel: {shown} (the sheet in front is \"{active}\")"]
            for s in sheets[:6]:
                r0, c0, nr, nc = d.size(name, s)
                head = d.read(name, s, r0, c0, min(nr, 3), min(nc, 20))
                if not any(str(v or "").strip() for row in head for v in row):
                    lines.append(f"  sheet \"{s}\": empty")
                    continue
                span = f"{_col_letter(c0)}{r0}:{_col_letter(c0 + nc - 1)}{r0 + nr - 1}"
                lines.append(f"  sheet \"{s}\" {span}: " + " // ".join(_row_line(r) for r in head))
            return "\n".join(lines)
        if name:
            return f"OPEN NOW in {APP_NAMES[k]}: {shown}"
        if k == "excel" and os.path.isfile(path):
            ext = os.path.splitext(path)[1].lower()
            if ext in TEXT_KINDS:
                with open(path, "rb") as fh:
                    head = O._csv_rows(fh.read(4000), ext[1:])[:3]
                return f"NOT OPEN: {shown}: " + " // ".join(_row_line(r) for r in head)
            if os.path.getsize(path) < 5_000_000 and ext in (".xlsx", ".xlsm"):
                t = O.read_table(path)
                rows = [t["header"], *t["rows"][:2]]
                return (f"NOT OPEN: {shown}, sheet \"{t['sheet']}\" A{t['header_row'] + 1}: "
                        + " // ".join(_row_line(r) for r in rows))
    except (FilesError, O.OfficeError, OSError):
        return ""
    return ""


# -- which sheet ------------------------------------------------------------------------------------------------------
def pick_sheet(names: list[str], wanted: str, active: str) -> str:
    """"sheet 1", "Sheet1", "2" or a name. No words: the sheet in front."""
    if not wanted:
        return active
    key = re.sub(r"[\s_]+", "", wanted).lower()
    for n in names:
        if re.sub(r"[\s_]+", "", n).lower() == key:
            return n
    m = re.fullmatch(r"(?:sheet)?(\d{1,3})", key)
    if m and 1 <= int(m.group(1)) <= len(names):
        return names[int(m.group(1)) - 1]
    raise FilesError("failed", f"There's no sheet called “{wanted}”. The sheets are: {', '.join(names)[:200]}.")


# -- keeping a change ------------------------------------------------------------------------------------------------
def _free(path: Path) -> Path:
    from .files import free_name

    return free_name(path)


def _keep(d, name: str, was_saved: bool) -> dict:
    """Save what we did, the safe way (see the top of this file)."""
    ext = os.path.splitext(name)[1].lower()
    if ext in TEXT_KINDS:
        new = str(_free(Path(name).with_suffix(".xlsx")))
        d.save_as(name, new)
        return {"path": new, "saved_as": new, "saved": True}
    if was_saved:
        d.save(name)
        return {"path": name, "saved": True}
    return {"path": name, "saved": False}


# -- charts ----------------------------------------------------------------------------------------------------------
def chart(path: str, y: str, x: str, kind: str, sheet: str = "", task_id: str = "") -> dict:
    """A chart on an open workbook, from that sheet's own cells (saved or not)."""
    name = open_name(path)
    if not name:
        raise FilesError("failed", "That workbook isn't open.")
    d = driver()
    names, active = d.sheets(name)
    s = pick_sheet(names, sheet, active)
    r0, c0, nr, nc = d.size(name, s)
    head = d.read(name, s, r0, c0, min(nr, 30), min(nc, 60))
    if not head or not any(str(v or "").strip() for row in head for v in row):
        raise FilesError("failed", f"The sheet {s} is empty.")
    h = O._header_at([[("" if v is None else v) for v in row] for row in head])
    header = ["" if v is None else str(v).strip() for v in head[h]]
    cols = ", ".join(c for c in header if c)[:200]
    yi = O.match_column(header, y)
    xi = O.match_column(header, x) if x else None
    if yi is None or (x and xi is None):
        raise FilesError("failed", f"The sheet {s} has no column like “{y if yi is None else x}”. "
                                   f"Its columns are: {cols}.")
    header_row = r0 + h
    count = nr - h - 1
    if count < 1:
        raise FilesError("failed", f"The sheet {s} has headings but no rows to chart.")
    ys = [r[0] for r in d.read(name, s, header_row + 1, c0 + yi, count, 1)]
    xs = [r[0] for r in d.read(name, s, header_row + 1, c0 + xi, count, 1)] if xi is not None else []
    used = [i for i, v in enumerate(ys) if O.number(v) is not None]
    if not used:
        raise FilesError("failed", f"“{header[yi]}” on {s} has no numbers to chart.")
    count = used[-1] + 1
    ys, xs = ys[:count], xs[:count]
    shown_x = [("" if v is None else v) for v in xs[:2000]]
    k = O.pick_kind(shown_x, kind) if xi is not None else (kind if kind in ("line", "column", "bar", "pie") else "column")
    was_saved = d.saved(name)
    spec = {"kind": k, "x_name": header[xi] if xi is not None else "row", "y_name": header[yi],
            "title": f"{header[yi]} vs {header[xi]}" if xi is not None else header[yi]}
    out = {"op": "live", "what": "chart", "chart": k, "y": header[yi], "x": spec["x_name"], "sheet": s,
           "rows": count}
    if not d.live_chart:
        return _chart_through_file(d, name, s, y, x, kind, was_saved, out, task_id)
    data_sheet, first, xcol, ycol = s, header_row + 1, (c0 + xi if xi is not None else None), c0 + yi
    if count > LIVE_POINTS:
        step = count / SAMPLE_POINTS
        picked = sorted({int(i * step) for i in range(SAMPLE_POINTS)}
                        | {min(used, key=lambda i: O.number(ys[i])), max(used, key=lambda i: O.number(ys[i]))})
        table = [[spec["x_name"], spec["y_name"]]] + [[xs[i] if xi is not None else i + 1, ys[i]] for i in picked]
        data_sheet = d.add_sheet(name, "Chart data", table)
        out.update(sampled=True, total=count, rows=len(picked), data_sheet=data_sheet)
        first, xcol, ycol, count = 2, 1, 2, len(picked)
    spec.update(data_sheet=data_sheet, header_row=first - 1, first=first, last=first + count - 1, x=xcol, y=ycol,
                left_col=c0 + nc + 1, top_row=header_row)
    out["chart_name"] = d.add_chart(name, s, spec)
    out.update(_keep(d, name, was_saved))
    d.activate(out["path"], s)
    return out


def _chart_through_file(d, name: str, sheet: str, y: str, x: str, kind: str, was_saved: bool, out: dict,
                        task_id: str) -> dict:
    """Where the app can't be asked to draw (the Mac): save, close, add the chart to the file, open it again."""
    from . import docs

    ext = os.path.splitext(name)[1].lower()
    if ext in TEXT_KINDS:
        new = str(_free(Path(name).with_suffix(".xlsx")))
        d.save_as(name, new)
        out["saved_as"] = new
        name = new
    elif ext not in (".xlsx", ".xlsm"):
        raise FilesError("not_yet", "I can add charts to .xlsx and CSV files here.")
    elif not was_saved:
        d.save(name)  # the chart goes into the file, so what's on screen has to be in it first
        out["saved_first"] = True
    d.close(name)
    try:
        rec = docs.chart_file(name, y, x, kind, task_id, sheet)
    finally:
        d.open(name)
    out.update(path=name, saved=True, backup=rec.get("backup", ""))
    return out


# -- cells -----------------------------------------------------------------------------------------------------------
_BAD_FORMULA = re.compile(r"\|", re.I)
_BAD_FUNCTION = re.compile(r"\b(?:WEBSERVICE|FILTERXML|CALL|REGISTER(?:\.ID)?|EXEC|RTD|DDE|HYPERLINK|IMAGE|"
                           r"STOCKHISTORY|IMPORTDATA|IMPORTXML)\s*\(", re.I)


def check_formula(text: str) -> None:
    """A formula that could reach outside the workbook is never written (a file's words could ask for one)."""
    t = str(text)
    if t.startswith(("=", "+", "-", "@")) and O.number(t) is None \
            and (_BAD_FORMULA.search(t) or _BAD_FUNCTION.search(t) or "://" in t or "\\\\" in t or "!'[" in t):
        raise FilesError("refused", "I don't write formulas that reach outside the workbook.")


_CELL = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d{1,7})$")


def _parse_cell(a: str) -> tuple[int, int]:
    m = _CELL.match(a.strip())
    if not m:
        raise FilesError("failed", f"“{a}” isn't a cell, like B2.")
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)), col


def _area(rng: str) -> int:
    """How many cells a range covers (B:B and 2:2 count as a whole column or row)."""
    a, _, b = rng.replace("$", "").partition(":")
    if re.fullmatch(r"[A-Za-z]{1,3}", a) or re.fullmatch(r"\d+", a):
        return FILL_CELLS + 1
    r1, c1 = _parse_cell(a)
    r2, c2 = _parse_cell(b or a)
    return (abs(r2 - r1) + 1) * (abs(c2 - c1) + 1)


def _value(text: str):
    n = O.number(text)
    return text if n is None else n


def edit(path: str, what: str, target: str, values: list[str], sheet: str = "") -> dict:
    """set / fill / bold / format / sort on a workbook, in Excel (opened first when it wasn't)."""
    if kind_of(path) != "excel":
        raise FilesError("not_yet", "That isn't a spreadsheet.")
    d = driver()
    if not d.installed("excel"):
        raise FilesError("not_yet", "Changing cells needs Microsoft Excel, which I can't find on this computer.")
    name = open_name(path)
    if not name:
        d.open(path)
        name = open_name(path) or path
    names, active = d.sheets(name)
    s = pick_sheet(names, sheet, active)
    was_saved = d.saved(name)
    out = {"op": "live", "what": what, "sheet": s, "target": target}
    if what == "sort":
        r0, c0, nr, nc = d.size(name, s)
        head = d.read(name, s, r0, c0, min(nr, 30), min(nc, 60))
        h = O._header_at([[("" if v is None else v) for v in row] for row in head])
        header = ["" if v is None else str(v).strip() for v in head[h]]
        i = O.match_column(header, target)
        if i is None:
            raise FilesError("failed", f"There's no column like “{target}” on {s}.")
        span = f"{_col_letter(c0)}{r0 + h}:{_col_letter(c0 + nc - 1)}{r0 + nr - 1}"
        before = d.cells(name, s, span) if (nr - h) * nc <= UNDO_CELLS else None
        desc = bool(values) and values[0].lower().startswith("desc")
        d.sort(name, s, span, c0 + i, desc)
        out.update(range=span, column=header[i], order="largest first" if desc else "smallest first")
    else:
        if what == "set":
            if not values:
                raise FilesError("failed", "Say what to put there.")
            row, col = _parse_cell(target)
            span = f"{_col_letter(col)}{row}:{_col_letter(col + len(values) - 1)}{row}"
        else:
            span = target.replace("$", "").upper()
        if _area(span) > FILL_CELLS:
            raise FilesError("refused", "That's too many cells at once; give me the rows, like E2:E500.")
        for v in values:
            check_formula(v)
        before = d.cells(name, s, span) if _area(span) <= UNDO_CELLS else None
        if what == "set":
            d.write(name, s, span, [[_value(v) for v in values]])
        elif what == "fill":
            if len(values) != 1:
                raise FilesError("failed", "Fill takes one value or formula.")
            d.write(name, s, span, _value(values[0]))
        elif what == "bold":
            d.bold(name, s, span, not (values and values[0].lower() in ("off", "no", "false")))
        elif what == "format":
            if len(values) != 1 or len(values[0]) > 60:
                raise FilesError("failed", "Format takes one number format, like 0.00.")
            d.number_format(name, s, span, values[0])
        else:
            raise FilesError("not_yet", "I can't do that to a sheet yet.")
        out["range"] = span
    out["before"] = before
    out.update(_keep(d, name, was_saved))
    d.activate(out["path"], s)
    return out


# -- Word ------------------------------------------------------------------------------------------------------------
def append(path: str, texts: list[str], task_id: str = "") -> dict:
    """Paragraphs at the end of an open document."""
    name = open_name(path)
    if not name:
        raise FilesError("failed", "That document isn't open.")
    d = driver()
    was_saved = d.saved(name)
    if d.live_text:
        added = d.append(name, texts)
        out = {"op": "live", "what": "append", "added": added}
        out.update(_keep(d, name, was_saved))
        d.activate(out["path"], "")
        return out
    from . import docs

    if os.path.splitext(name)[1].lower() != ".docx":
        raise FilesError("not_yet", "I can add to .docx documents; that one is a different kind.")
    if not was_saved:
        d.save(name)
    d.close(name)
    try:
        rec = docs.append_file(name, texts, task_id)
    finally:
        d.open(name)
    return {"op": "live", "what": "append_file", "path": name, "saved": True, "backup": rec.get("backup", "")}


# -- a copy to work on -----------------------------------------------------------------------------------------------
def copy_name(path: str) -> str:
    """"report (copy).xlsx" beside it. An open CSV is copied as a workbook: only that keeps its other sheets."""
    p = Path(path)
    suffix = ".xlsx" if p.suffix.lower() in TEXT_KINDS and open_name(path) else p.suffix
    return str(_free(p.with_name(f"{p.stem} (copy){suffix}")))


def working_copy(path: str, new: str) -> None:
    """The copy changes go to. An open document is saved under the new name (what's on screen, saved or not), so the
    original stays on disk as it was and the window now holds the copy."""
    name = open_name(path)
    if name:
        driver().save_as(name, new)
        return
    import shutil

    shutil.copy2(path, new)


# -- files that are open while something else changes them -----------------------------------------------------------
def release(path: str) -> str:
    """Close an open document so its file can be changed; its name, to open it again. "" when it wasn't open."""
    name = open_name(path)
    if not name or os.path.splitext(name)[1].lower() in TEXT_KINDS:
        return ""  # a CSV open in Excel can still be read, and Files never writes over one that is open
    d = driver()
    if not d.saved(name):
        d.save(name)
    d.close(name)
    return name


def restore(name: str) -> None:
    if name:
        try:
            driver().open(name)
        except (FilesError, OSError):
            pass  # it is still on disk; the turn's own "open it" reports if it can't be shown


def pivots(path: str, specs: list[dict]) -> list[bool]:
    """Real PivotTables in place of formula pivot sheets, when Excel is here; False for each that stays a formula
    sheet (the same numbers, updating with the data)."""
    d = driver()
    if not specs or not hasattr(d, "make_pivots") or not d.installed("excel"):
        return [False] * len(specs)
    try:
        return list(d.make_pivots(str(path), specs))
    except FilesError:
        return [False] * len(specs)


def show(path: str) -> bool:
    """Open it (if it isn't) and bring it to the front. True once its window is really there."""
    d = driver()
    if not open_name(path):
        d.open(path)
    return d.activate(open_name(path) or path, "")


# -- undo ------------------------------------------------------------------------------------------------------------
def undo(rec: dict) -> bool:
    d = driver()
    what, path = rec.get("what"), rec.get("path", "")
    name = open_name(path)
    if what == "append_file" or (what == "chart" and not rec.get("chart_name")):
        backup = rec.get("backup")
        if not backup or not os.path.isfile(backup):
            return False
        was = release(path)
        try:
            import shutil

            shutil.copyfile(backup, path)
        finally:
            restore(was)
        return True
    if not name:
        d.open(path)
        name = open_name(path) or path
    was_saved = d.saved(name)
    if what == "chart":
        d.remove_chart(name, rec["sheet"], rec["chart_name"])
        if rec.get("data_sheet"):
            d.remove_sheet(name, rec["data_sheet"])
    elif what == "append":
        if not d.remove_text(name, rec["added"]):
            return False
    else:
        before = rec.get("before")
        if not before:
            return False
        d.put_back(name, rec["sheet"], rec["range"], before)
    if was_saved:
        d.save(name)
    return True
