"""Word documents and spreadsheet charts for Files, on the same rules as every
other change: the folder is checked right before writing, an existing file is
backed up first, a new one never overwrites (it becomes "name (2)"), and each
returns the journal record Undo needs. A document open in Excel or Word is
changed there instead (office.py). officefiles.py does the format work."""

from __future__ import annotations

import os
from pathlib import Path

from .. import officefiles as O
from . import files as F
from . import office
from .files import FilesError


def _new_file(p: Path, data: bytes, task_id: str) -> dict:
    """data as a new file at p, or beside it when the name is taken; the record that undoes it."""
    made = F._make_parents(p.parent, task_id) if not p.parent.exists() else []
    if not p.parent.exists():
        os.mkdir(F._guard(p.parent, task_id))
        made.append(str(p.parent))
    out = F.free_name(p)
    F.write_bytes(str(out), data, task_id)
    return {"op": "create", "to": str(out), "path": str(out), "requested": str(p), "after": F.sig(out), "made": made}


def _source(path: str, task_id: str) -> Path:
    p = F._guard(path, task_id, anywhere=True)
    if not os.path.isfile(p):
        raise FilesError("missing", f"There's no file called {p.name}.")
    return p


def _target(path: str, task_id: str, copy_to: str) -> Path:
    """The file to change: itself, or the copy the user asked for (made once, however many changes follow)."""
    src = _source(path, task_id)
    if not copy_to:
        return F._guard(str(src), task_id)
    out = F._guard(copy_to, task_id)
    if not out.exists():
        office.working_copy(str(src), str(out))
    return out


def doc_create(path: str, texts: list[str], task_id: str) -> dict:
    if os.path.splitext(path)[1].lower() != ".docx":
        path = os.path.splitext(path)[0] + ".docx" if os.path.splitext(path)[1].lower() == ".doc" else path + ".docx"
    return _new_file(F._guard(path, task_id), O.docx_bytes(texts), task_id)


def make(path: str, texts: list[str], task_id: str) -> dict:
    """Jarvis: a finished file in the format its name asks for (deliverables.render), as a new file (never an
    overwrite: "name (2)" when it's taken), with the record that undoes it."""
    from .. import deliverables

    try:
        data = deliverables.render(path, texts)
        pivots = deliverables.pivot_specs(path, texts)
    except deliverables.MakeError as e:
        raise FilesError("invalid", str(e)) from e
    out = _new_file(F._guard(path, task_id), data, task_id)
    made = office.pivots(out["path"], pivots)  # app-native first: Excel's own PivotTables
    if any(made):
        out["after"] = F.sig(Path(out["path"]))  # Excel rewrote it; undo still knows it as ours
    if pivots and not all(made):
        out["note"] = "The pivot is a summary sheet of live formulas (Excel wasn't available to build a PivotTable)."
    return out


def append_file(path: str, texts: list[str], task_id: str) -> dict:
    try:
        data = O.docx_append(O._read(path), texts)
    except O.OfficeError as e:
        raise FilesError("failed", str(e)) from e
    return F.write_bytes(path, data, task_id)


def doc_append(path: str, texts: list[str], task_id: str, copy_to: str = "") -> dict:
    p = F._guard(path, task_id)
    if not p.exists():
        return doc_create(path, texts, task_id)  # "write X in notes.docx" when there is none yet
    p = _target(str(p), task_id, copy_to)
    if office.open_name(str(p)):
        out = office.append(str(p), texts, task_id)
    elif p.suffix.lower() != ".docx":
        raise FilesError("not_yet", "I can add to .docx documents; that one is a different kind.")
    else:
        out = append_file(str(p), texts, task_id)
    if copy_to:
        out["copy_of"] = path
        out["requested"] = path
    return out


def chart_file(path: str, y: str, x: str, kind: str, task_id: str, sheet: str = "") -> dict:
    """A chart in the file itself. A CSV can't hold one, so it becomes an .xlsx beside it (the CSV untouched)."""
    src = _source(path, task_id)
    ext = src.suffix.lower()
    if ext not in (".csv", ".tsv", ".xlsx", ".xlsm"):
        raise FilesError("not_yet", "I make charts in CSV and .xlsx files; that one is neither.")
    try:
        table = None
        if ext in (".csv", ".tsv"):
            if not O.too_big_to_copy(src):
                try:
                    table = O.read_table(src)
                except O.OfficeError:
                    table = None  # too many rows: the sample below
                if table and (len(table["rows"]) > O.FULL_ROWS
                              or len(table["rows"]) * len(table["header"]) > O.FULL_CELLS):
                    table = None
            if table is None:
                table, plan = O.sample_csv(src, y, x, kind)
            else:
                plan = O.plan_chart(table, y, x, kind)
            out = _new_file(F._guard(str(src.with_suffix(".xlsx")), task_id), O.xlsx_bytes(table, plan), task_id)
            out["requested"] = str(src)  # "open it" after charting a CSV means the workbook
        else:
            table = O.read_table(src, sheet)
            plan = O.plan_chart(table, y, x, kind)
            out = F.write_bytes(str(src), O.chart_into_xlsx(O._read(src), table, plan), task_id)
    except O.OfficeError as e:
        raise FilesError("failed", str(e)) from e
    except PermissionError as e:
        raise FilesError("failed", f"{src.name} is open in another program. Close it and ask me again.") from e
    out.update(chart=plan["kind"], y=plan["y_name"], x=plan["x_name"], sheet=table["sheet"], rows=plan["count"],
               source=str(src))
    if table.get("total"):
        out.update(total=table["total"], sampled=True)
    return out


def sheet_chart(path: str, y: str, x: str, kind: str, task_id: str, sheet: str = "", copy_to: str = "") -> dict:
    """On the open workbook when it is open (from the sheet's own cells), else in the file."""
    p = _target(path, task_id, copy_to)
    if office.open_name(str(p)):
        out = office.chart(str(p), y, x, kind, sheet, task_id)
        out["requested"] = str(p)
    else:
        out = chart_file(str(p), y, x, kind, task_id, sheet)
    if copy_to:
        out["copy_of"] = path
        out["requested"] = path
    return out


def sheet_edit(path: str, what: str, target: str, values: list[str], task_id: str, sheet: str = "",
               copy_to: str = "") -> dict:
    p = _target(path, task_id, copy_to)
    out = office.edit(str(p), what, target, values, sheet)
    out["requested"] = path if copy_to else str(p)
    if copy_to:
        out["copy_of"] = path
    return out
