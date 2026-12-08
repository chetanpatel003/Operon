"""Word documents and spreadsheet charts, written directly (no Office, no
automation of another app, the same on macOS and Windows). Pure functions
over bytes and rows: no guards here (platform/docs.py checks where a file
may go; script_child.py's audit hook does for scripts).

- read_table(): a CSV/TSV or the first sheet of an .xlsx, as rows.
- xlsx_with_chart(): a new workbook holding those rows, and a chart.
- chart_into_xlsx(): adds a chart to a workbook that exists. Only the chart's
  own parts are added; every other part of the file is copied byte for byte,
  so formulas, styles, images and other sheets stay as they were.
- docx_bytes() / docx_append(): a new document, or paragraphs added to one.
- office_text(): the words in a .docx, .xlsx or .pptx.
"""

from __future__ import annotations

import codecs
import csv
import io
import itertools
import os
import posixpath
import re
import zipfile
from xml.sax.saxutils import escape

MAX_BYTES = 25_000_000          # a source file
MAX_UNZIPPED = 250_000_000      # everything inside an Office file (a zip bomb stops here)
MAX_ROWS = 100_000
# A CSV past any of these is charted from a sample: copying every row into a workbook takes minutes, and a chart of
# hundreds of thousands of points freezes Excel.
FULL_BYTES = 6_000_000
FULL_ROWS = 60_000
FULL_CELLS = 1_000_000
BIG_BYTES = 800_000_000
SAMPLE_POINTS = 5_000

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
CHART_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
CHART_KINDS = ("scatter", "column", "bar", "line", "pie")


class OfficeError(Exception):
    """One plain line saying why."""


def _xml(data: bytes):
    from lxml import etree

    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False))


def _dump(el) -> bytes:
    from lxml import etree

    return etree.tostring(el, xml_declaration=True, encoding="UTF-8", standalone=True)


def _open_zip(data: bytes) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
            raise OfficeError("That file is too big for me to open.")
        return z
    except zipfile.BadZipFile as e:
        raise OfficeError("That isn't a file I can read (it may be damaged or password protected).") from e


def _read(path) -> bytes:
    with open(path, "rb") as fh:
        data = fh.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise OfficeError("That file is too big to hold at once (a script can read a CSV line by line with "
                          "csv.reader).")
    return data


# -- reading rows ---------------------------------------------------------------------------------------------------
def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _csv_rows(data: bytes, ext: str) -> list[list]:
    text = _decode(data)
    delim = "\t" if ext == "tsv" else ","
    if ext != "tsv":
        first = text[:4000].split("\n", 1)[0]
        delim = max((",", ";", "\t", "|"), key=first.count) if any(c in first for c in ",;\t|") else ","
    rows = []
    for row in csv.reader(io.StringIO(text, newline=""), delimiter=delim):
        rows.append(row)
        if len(rows) > MAX_ROWS:
            raise OfficeError(f"That has more than {MAX_ROWS:,} rows, which is too many to hold at once "
                              "(a script can read it line by line with csv.reader).")
    return rows


def _col_index(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + (ord(ch.upper()) - 64)
    return n - 1


def _sheet_parts(z: zipfile.ZipFile) -> list[tuple[str, str]]:
    """(sheet name, part path) for each worksheet, in the workbook's order."""
    wb = _xml(z.read("xl/workbook.xml"))
    rels = _xml(z.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels}
    out = []
    for s in wb.iter(f"{{{S}}}sheet"):
        t = target.get(s.get(f"{{{R}}}id"), "")
        part = t.lstrip("/") if t.startswith("/") else posixpath.normpath("xl/" + t)
        if "worksheets/" in part and part in z.namelist():
            out.append((s.get("name"), part))
    return out


def _shared(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    return ["".join(t.text or "" for t in si.iter(f"{{{S}}}t")) for si in _xml(z.read("xl/sharedStrings.xml"))]


def _sheet_rows(z: zipfile.ZipFile, part: str, shared: list[str]) -> list[tuple[int, list]]:
    """(1-based row number, values) for the rows that have cells."""
    out = []
    for row in _xml(z.read(part)).iter(f"{{{S}}}row"):
        vals: list = []
        for c in row.findall(f"{{{S}}}c"):
            i = _col_index(c.get("r") or "") if c.get("r") else len(vals)
            if i < 0 or i > 2000:
                continue
            t = c.get("t")
            v = c.find(f"{{{S}}}v")
            raw = v.text if v is not None else None
            if t == "s" and raw is not None:
                val = shared[int(raw)] if int(raw) < len(shared) else ""
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{S}}}t"))
            elif t in ("str", "e"):
                val = raw or ""
            elif t == "b":
                val = "TRUE" if raw == "1" else "FALSE"
            else:
                val = number(raw) if raw is not None else ""
            vals += [""] * (i - len(vals))
            vals.append("" if val is None else val)
        if any(x != "" for x in vals):
            out.append((int(row.get("r") or (out[-1][0] + 1 if out else 1)), vals))
        if len(out) > MAX_ROWS:
            raise OfficeError(f"That has more than {MAX_ROWS:,} rows, which is too many for me.")
    return out


def _wanted(sheets: list[tuple[str, str]], sheet: str) -> tuple[str, str]:
    """The sheet named ("sheet 1", "Sheet1", "2"); the first when none is."""
    if not sheet:
        return sheets[0]
    key = re.sub(r"[\s_]+", "", sheet).lower()
    for name, part in sheets:
        if re.sub(r"[\s_]+", "", name).lower() == key:
            return name, part
    m = re.fullmatch(r"(?:sheet)?(\d{1,3})", key)
    if m and 1 <= int(m.group(1)) <= len(sheets):
        return sheets[int(m.group(1)) - 1]
    raise OfficeError(f"There's no sheet called “{sheet}”. The sheets are: {', '.join(n for n, _ in sheets)[:200]}.")


def _header_at(rows: list[list]) -> int:
    """The header: the first row with two or more words in it (a title line above a table is skipped)."""
    for i, r in enumerate(rows[:20]):
        words = [x for x in r if str(x).strip() and number(x) is None]
        if len(words) >= 2:
            return i
    return 0


def read_table(path, sheet: str = "") -> dict:
    """{"sheet", "header", "rows", "header_row" (0-based row of the header in the sheet)}."""
    ext = str(path).rsplit(".", 1)[-1].lower()
    data = _read(path)
    if ext in ("csv", "tsv", "txt"):
        rows = [r for r in _csv_rows(data, ext)]
        while rows and not any(str(x).strip() for x in rows[-1]):
            rows.pop()
        if not rows:
            raise OfficeError("That file is empty.")
        h = _header_at(rows)
        return {"sheet": "Sheet1", "header": [str(x).strip() for x in rows[h]], "rows": rows[h + 1:], "header_row": h,
                "above": rows[:h]}
    if ext in ("xlsx", "xlsm"):
        z = _open_zip(data)
        sheets = _sheet_parts(z)
        if not sheets:
            raise OfficeError("That workbook has no sheet I can read.")
        name, part = _wanted(sheets, sheet)
        numbered = _sheet_rows(z, part, _shared(z))
        if not numbered:
            raise OfficeError(f"The sheet {name} is empty.")
        h = _header_at([v for _, v in numbered])
        header_row = numbered[h][0] - 1
        rows, at = [], numbered[h][0]
        for n, vals in numbered[h + 1:]:
            rows += [[]] * (n - at - 1)  # keep row positions, so the chart's ranges point at the right cells
            rows.append(vals)
            at = n
        return {"sheet": name, "header": [str(x).strip() for x in numbered[h][1]], "rows": rows,
                "header_row": header_row, "above": []}
    raise OfficeError("I read CSV and .xlsx spreadsheets; that is neither.")


_NUM = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


def number(v):
    """The number a cell holds ("1,234.50", "₹ 250", "(12)", "4.5%"), or None. A leading zero keeps it text."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v if v is not None else "").strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1].strip()
    s = re.sub(r"^([+-]?)\s*(?:[$€£₹¥]|Rs\.?|INR|USD)\s*", r"\1", s)
    pct = s.endswith("%")
    if pct:
        s = s[:-1].strip()
    if re.match(r"^[+-]?\d{1,3}(?:,\d{2,3})+(?:\.\d+)?$", s):
        s = s.replace(",", "")
    if not _NUM.match(s) or re.match(r"^[+-]?0\d", s):
        return None
    n = float(s)
    if pct:
        n /= 100
    if neg:
        n = -n
    return int(n) if n.is_integer() and "." not in s and "e" not in s.lower() and not pct else n


# -- which column the words mean ------------------------------------------------------------------------------------
_SAME = (("qty", "quantity", "qnty"), ("amt", "amount"), ("px", "price"), ("sl", "stoploss", "stop"),
         ("pnl", "pl", "profitandloss", "profitloss"), ("no", "num", "number"), ("dt", "date"),
         ("pct", "percent", "percentage"), ("vol", "volume"), ("avg", "average"), ("sym", "symbol", "ticker"))


def _key(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower().replace("&", "and").replace("%", "percent"))


def _words(s) -> list[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(s))
    return [w for w in re.split(r"[^a-z0-9]+", spaced.lower()) if w]


def match_column(header: list[str], wanted: str) -> int | None:
    """The column "stop", "qty" or "Entry Price" means, or None. Best match first: the name itself, its words,
    the start of it, then a common short form."""
    want = _key(wanted)
    if not want:
        return None
    if re.fullmatch(r"[a-z]", want) and not any(_key(h) == want for h in header):
        i = ord(want) - 97  # "column B"
        return i if i < len(header) else None
    names = {want}
    for group in _SAME:
        if want in group:
            names |= set(group)
    best, score = None, 0
    for i, h in enumerate(header):
        k, ws = _key(h), _words(h)
        if not k:
            continue
        s = 0
        if k == want:
            s = 100
        elif k in names:
            s = 90
        elif want in ws:
            s = 80
        elif names & set(ws):
            s = 70
        elif len(want) >= 3 and k.startswith(want):
            s = 60
        elif len(want) >= 4 and want in k:
            s = 50
        elif all(any(w == x or (len(x) >= 3 and w.startswith(x)) for w in ws) for x in _words(wanted)):
            s = 40
        if s:
            s = s * 100 - len(k)
        if s > score:
            best, score = i, s
    return best


_DATE = re.compile(r"^\s*(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[-/ ](?:\d{1,2}|[A-Za-z]{3,9})[-/ ]\d{2,4})")


def pick_kind(xs: list, asked: str = "") -> str:
    asked = (asked or "").lower().strip()
    asked = {"xy": "scatter", "columns": "column", "bars": "bar", "histogram": "column"}.get(asked, asked)
    if asked in CHART_KINDS:
        return asked
    filled = [x for x in xs if str(x).strip()]
    if filled and sum(number(x) is not None for x in filled) >= 0.9 * len(filled):
        return "scatter"
    if filled and sum(bool(_DATE.match(str(x))) for x in filled) >= 0.9 * len(filled):
        return "line"
    return "column"


def plan_chart(table: dict, y: str, x: str, kind: str = "") -> dict:
    """Which columns, which rows and what sort of chart. Raises OfficeError naming the columns there are."""
    header, rows = table["header"], table["rows"]
    cols = ", ".join(h for h in header if h)[:200]
    yi = match_column(header, y)
    if yi is None:
        raise OfficeError(f"There's no column like “{y}”. The columns are: {cols}.")
    xi = match_column(header, x) if x else None
    if x and xi is None:
        raise OfficeError(f"There's no column like “{x}”. The columns are: {cols}.")
    if xi == yi:
        raise OfficeError(f"“{y}” and “{x}” are the same column. The columns are: {cols}.")
    ys = [r[yi] if yi < len(r) else "" for r in rows]
    used = [i for i, v in enumerate(ys) if number(v) is not None]
    if not used:
        raise OfficeError(f"“{header[yi]}” has no numbers to chart.")
    last = used[-1]
    xs = [(r[xi] if xi < len(r) else "") for r in rows[:last + 1]] if xi is not None else []
    k = pick_kind(xs, kind) if xi is not None else (kind if kind in ("line", "column", "bar", "pie") else "column")
    return {"y": yi, "x": xi, "kind": k, "count": last + 1, "y_name": header[yi],
            "x_name": header[xi] if xi is not None else "row", "title": f"{header[yi]} vs {header[xi]}"
            if xi is not None else header[yi]}


# -- big CSVs -------------------------------------------------------------------------------------------------------
def too_big_to_copy(path) -> bool:
    return os.path.getsize(path) > FULL_BYTES


def _encoding(path) -> str:
    with open(path, "rb") as fh:
        head = fh.read(1_000_000)
    if head[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        return "utf-16"
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head)  # a letter cut at the end of the sample is fine
        return "utf-8-sig"
    except UnicodeDecodeError:
        return "cp1252"


def _quick(v):
    """number(), fast: most cells in a big file are already plain numbers."""
    try:
        n = float(v)
    except (TypeError, ValueError):
        return number(v)
    return n if -1e308 < n < 1e308 else None


def sample_csv(path, y: str, x: str, kind: str = "") -> tuple[dict, dict]:
    """(table, plan) for a big CSV, read once, line by line: only the two charted columns, up to about
    SAMPLE_POINTS rows spread evenly from first to last, plus the rows holding the lowest and highest values."""
    if os.path.getsize(path) > BIG_BYTES:
        raise OfficeError("That file is too big for me to open.")
    with open(path, encoding=_encoding(path), errors="replace", newline="") as fh:
        first = fh.readline()
        delim = "\t" if str(path).lower().endswith(".tsv") else \
            (max((",", ";", "\t", "|"), key=first.count) if any(c in first for c in ",;\t|") else ",")
        fh.seek(0)
        reader = csv.reader(fh, delimiter=delim)
        start = list(itertools.islice(reader, 20))
        if not start:
            raise OfficeError("That file is empty.")
        h = _header_at(start)
        header = [str(c).strip() for c in start[h]]
        cols = ", ".join(c for c in header if c)[:200]
        yi = match_column(header, y)
        if yi is None:
            raise OfficeError(f"There's no column like “{y}”. The columns are: {cols}.")
        xi = match_column(header, x) if x else None
        if x and xi is None:
            raise OfficeError(f"There's no column like “{x}”. The columns are: {cols}.")
        if xi == yi:
            raise OfficeError(f"“{y}” and “{x}” are the same column. The columns are: {cols}.")
        kept: list[tuple[int, object, object]] = []
        step, total = 1, 0
        low: dict[str, tuple] = {}
        high: dict[str, tuple] = {}
        low_y = low_x = float("inf")
        high_y = high_x = float("-inf")
        for row in itertools.chain(start[h + 1:], reader):
            if len(row) <= yi:
                continue
            n = _quick(row[yi])
            if n is None:
                continue
            xv = row[xi] if xi is not None and xi < len(row) else total + 1
            point = (total, xv, row[yi])
            if n < low_y:
                low_y, low["y"] = n, point
            if n > high_y:
                high_y, high["y"] = n, point
            if xi is not None:
                m = _quick(xv)
                if m is not None:
                    if m < low_x:
                        low_x, low["x"] = m, point
                    if m > high_x:
                        high_x, high["x"] = m, point
            if total % step == 0:
                kept.append(point)
                if len(kept) >= 2 * SAMPLE_POINTS:
                    kept, step = kept[::2], step * 2
            total += 1
    if not total:
        raise OfficeError(f"“{header[yi]}” has no numbers to chart.")
    points = {p[0]: p for p in kept}
    points.update({p[0]: p for p in list(low.values()) + list(high.values())})
    x_name = header[xi] if xi is not None else "Row"
    table = {"sheet": "Sheet1", "header": [x_name, header[yi]], "header_row": 0, "above": [],
             "rows": [[p[1], p[2]] for _, p in sorted(points.items())], "total": total}
    if x_name == header[yi]:
        table["header"][0] = "Row number"
    plan = plan_chart(table, table["header"][1], table["header"][0], kind)
    plan["title"] += " (sample)"
    table["above"] = [[f"{len(table['rows']):,} of {total:,} rows from {os.path.basename(path)}, spread evenly; "
                       "the lowest and highest values are included. The CSV has everything."]]
    return table, plan


# -- spreadsheets ---------------------------------------------------------------------------------------------------
def _put(ws, row: int, col: int, value) -> None:
    n = number(value)
    if n is not None and not (isinstance(value, str) and len(re.sub(r"\D", "", value)) > 15):
        ws.write_number(row, col, n)
    elif str(value) != "":
        ws.write_string(row, col, str(value)[:32000])  # always as text: a cell starting "=" is never a formula


def _add_chart(wb, ws, sheet: str, table: dict, plan: dict, first_data_row: int) -> None:
    kind = plan["kind"]
    chart = wb.add_chart({"type": kind})
    r1, r2 = first_data_row, first_data_row + plan["count"] - 1
    series = {"name": [sheet, first_data_row - 1, plan["y"]], "values": [sheet, r1, plan["y"], r2, plan["y"]]}
    if plan["x"] is not None:
        series["categories"] = [sheet, r1, plan["x"], r2, plan["x"]]
    if kind == "scatter":
        series["marker"] = {"type": "circle", "size": 5}
        series["line"] = {"none": True}
    chart.add_series(series)
    chart.set_title({"name": plan["title"][:100], "name_font": {"size": 13}})
    if kind != "pie":
        x_axis, y_axis = ("y_axis", "x_axis") if kind == "bar" else ("x_axis", "y_axis")
        getattr(chart, "set_" + x_axis)({"name": plan["x_name"][:60]})
        getattr(chart, "set_" + y_axis)({"name": plan["y_name"][:60], "major_gridlines": {"visible": True}})
        chart.set_legend({"none": True})
    chart.set_size({"width": 720, "height": 420})
    ws.insert_chart(max(0, first_data_row - 1), len(table["header"]) + 1, chart)


def xlsx_bytes(table: dict, plan: dict | None = None, sheet: str = "Sheet1") -> bytes:
    """A new workbook: the rows on one sheet, with the chart beside them."""
    import xlsxwriter

    out = io.BytesIO()
    wb = xlsxwriter.Workbook(out, {"in_memory": True})
    ws = wb.add_worksheet(sheet[:31])
    bold = wb.add_format({"bold": True})
    above = table.get("above") or []
    for r, row in enumerate(above):
        for c, v in enumerate(row):
            _put(ws, r, c, v)
    h = len(above)
    for c, name in enumerate(table["header"]):
        ws.write_string(h, c, str(name), bold)
        widest = max([len(str(name))] + [len(str(row[c])) for row in table["rows"][:200] if c < len(row)] + [8])
        ws.set_column(c, c, min(widest + 2, 40))
    for r, row in enumerate(table["rows"]):
        for c, v in enumerate(row):
            _put(ws, h + 1 + r, c, v)
    ws.freeze_panes(h + 1, 0)
    if plan:
        _add_chart(wb, ws, sheet[:31], table, plan, h + 1)
    wb.close()
    return out.getvalue()


def _next_number(names: list[str], pattern: str) -> int:
    found = [int(m.group(1)) for n in names for m in [re.match(pattern, n)] if m]
    return max(found, default=0) + 1


def _rels_path(part: str) -> str:
    d, n = posixpath.split(part)
    return f"{d}/_rels/{n}.rels"


def _rels(z: zipfile.ZipFile, part: str):
    from lxml import etree

    p = _rels_path(part)
    if p in z.namelist():
        return _xml(z.read(p))
    return etree.Element(f"{{{PR}}}Relationships", nsmap={None: PR})


def _add_rel(rels, kind: str, target: str) -> str:
    from lxml import etree

    taken = {r.get("Id") for r in rels}
    n = 1
    while f"rId{n}" in taken:
        n += 1
    etree.SubElement(rels, f"{{{PR}}}Relationship", Id=f"rId{n}", Type=f"{R}/{kind}", Target=target)
    return f"rId{n}"


_AFTER_DRAWING = ("legacyDrawing", "legacyDrawingHF", "drawingHF", "picture", "oleObjects", "controls",
                  "webPublishItems", "tableParts", "extLst")


def chart_into_xlsx(data: bytes, table: dict, plan: dict) -> bytes:
    """The same workbook with a chart on the table's sheet. XlsxWriter draws the chart in a scratch workbook that
    mirrors the sheet; only the chart, its drawing and the three lines that link them are added to the real one."""
    from lxml import etree

    z = _open_zip(data)
    sheet, part = _wanted(_sheet_parts(z), table.get("sheet", ""))
    mirror = {"header": table["header"], "rows": table["rows"], "above": [[]] * table["header_row"]}
    scratch = _open_zip(xlsx_bytes(mirror, dict(plan), sheet))
    names = z.namelist()
    chart_n = _next_number(names, r"xl/charts/chart(\d+)\.xml$")
    chart_part = f"xl/charts/chart{chart_n}.xml"
    new: dict[str, bytes] = {chart_part: scratch.read("xl/charts/chart1.xml")}
    types = _xml(z.read("[Content_Types].xml"))
    have = {o.get("PartName") for o in types.findall(f"{{{CT}}}Override")}

    def override(p: str, kind: str) -> None:
        if "/" + p not in have:
            etree.SubElement(types, f"{{{CT}}}Override", PartName="/" + p,
                             ContentType=f"application/vnd.openxmlformats-officedocument.{kind}+xml")

    override(chart_part, "drawingml.chart")
    sheet_xml = _xml(z.read(part))
    sheet_rels = _rels(z, part)
    anchor = _xml(scratch.read("xl/drawings/drawing1.xml"))[0]
    drawing = sheet_xml.find(f"{{{S}}}drawing")
    if drawing is not None:  # the sheet already has pictures or charts: this one joins them
        rid = drawing.get(f"{{{R}}}id")
        target = next(r.get("Target") for r in sheet_rels if r.get("Id") == rid)
        drawing_part = target.lstrip("/") if target.startswith("/") else \
            posixpath.normpath(posixpath.join(posixpath.dirname(part), target))
        root = _xml(z.read(drawing_part))
    else:
        drawing_part = f"xl/drawings/drawing{_next_number(names, r'xl/drawings/drawing(\d+)\.xml$')}.xml"
        root = etree.Element(f"{{{XDR}}}wsDr", nsmap={"xdr": XDR, "a": A})
        rid = _add_rel(sheet_rels, "drawing", "/" + drawing_part)
        el = etree.Element(f"{{{S}}}drawing")
        el.set(f"{{{R}}}id", rid)
        after = next((c for c in sheet_xml if etree.QName(c).localname in _AFTER_DRAWING), None)
        if after is not None:
            after.addprevious(el)
        else:
            sheet_xml.append(el)
        override(drawing_part, "drawing")
        new[part] = _dump(sheet_xml)
        new[_rels_path(part)] = _dump(sheet_rels)
    drawing_rels = _rels(z, drawing_part)
    chart_rid = _add_rel(drawing_rels, "chart", "/" + chart_part)
    anchor.find(f".//{{{CHART_NS}}}chart").set(f"{{{R}}}id", chart_rid)
    ids = [int(p.get("id", "0")) for p in root.iter(f"{{{XDR}}}cNvPr")]
    for p in anchor.iter(f"{{{XDR}}}cNvPr"):
        p.set("id", str(max(ids, default=1) + 1))
        p.set("name", f"Chart {chart_n}")
    root.append(anchor)
    new[drawing_part] = _dump(root)
    new[_rels_path(drawing_part)] = _dump(drawing_rels)
    new["[Content_Types].xml"] = _dump(types)
    return _rewrite(z, new)


def _rewrite(z: zipfile.ZipFile, new: dict[str, bytes]) -> bytes:
    """The package with `new` parts replaced or added; every other part as it was."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as w:
        done = set()
        for info in z.infolist():
            w.writestr(info, new.get(info.filename, z.read(info.filename)), compress_type=zipfile.ZIP_DEFLATED)
            done.add(info.filename)
        for name, body in new.items():
            if name not in done:
                w.writestr(name, body)
    return out.getvalue()


# -- documents ------------------------------------------------------------------------------------------------------
_BAD_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def paragraphs(texts) -> list[str]:
    """The paragraphs the words mean: each argument, split on line breaks (also the "\\n" and "`n" a model types)."""
    texts = [texts] if isinstance(texts, str) else list(texts or [])
    out: list[str] = []
    for t in texts:
        out += re.split(r"\r\n|\r|\n|\\n|`n", str(t))
    return out


def _para(text: str) -> str:
    text = _BAD_XML.sub("", text)
    heading = re.match(r"^(#{1,3})\s+(.*)$", text)
    bullet = re.match(r"^\s*[-*•]\s+(.*)$", text)
    run = ""
    if heading:
        size = {1: 32, 2: 28, 3: 24}[len(heading.group(1))]
        run = f"<w:rPr><w:b/><w:sz w:val=\"{size}\"/></w:rPr>"
        text = heading.group(2)
    elif bullet:
        text = "• " + bullet.group(1)
    parts = []
    for i, piece in enumerate(text.split("\t")):
        if i:
            parts.append(f"<w:r>{run}<w:tab/></w:r>")
        parts.append(f"<w:r>{run}<w:t xml:space=\"preserve\">{escape(piece)}</w:t></w:r>")
    return "<w:p>" + "".join(parts) + "</w:p>"


def docx_bytes(texts) -> bytes:
    body = "".join(_para(p) for p in paragraphs(texts)) or "<w:p/>"
    head = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
    files = {
        "[Content_Types].xml": f"{head}<Types xmlns=\"{CT}\">"
        "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>"
        "<Default Extension=\"xml\" ContentType=\"application/xml\"/>"
        "<Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument."
        "wordprocessingml.document.main+xml\"/>"
        "<Override PartName=\"/word/styles.xml\" ContentType=\"application/vnd.openxmlformats-officedocument."
        "wordprocessingml.styles+xml\"/></Types>",
        "_rels/.rels": f"{head}<Relationships xmlns=\"{PR}\"><Relationship Id=\"rId1\" "
        f"Type=\"{R}/officeDocument\" Target=\"word/document.xml\"/></Relationships>",
        "word/_rels/document.xml.rels": f"{head}<Relationships xmlns=\"{PR}\"><Relationship Id=\"rId1\" "
        f"Type=\"{R}/styles\" Target=\"styles.xml\"/></Relationships>",
        "word/styles.xml": f"{head}<w:styles xmlns:w=\"{W}\"><w:docDefaults><w:rPrDefault><w:rPr>"
        "<w:rFonts w:ascii=\"Calibri\" w:hAnsi=\"Calibri\" w:cs=\"Calibri\"/><w:sz w:val=\"22\"/></w:rPr>"
        "</w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after=\"120\"/></w:pPr></w:pPrDefault></w:docDefaults>"
        "</w:styles>",
        "word/document.xml": f"{head}<w:document xmlns:w=\"{W}\"><w:body>{body}<w:sectPr/></w:body></w:document>",
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text.encode("utf-8"))
    return out.getvalue()


def docx_append(data: bytes, texts) -> bytes:
    z = _open_zip(data)
    try:
        doc = _xml(z.read("word/document.xml"))
        body = doc.find(f"{{{W}}}body")
        added = _xml(f"<w:body xmlns:w=\"{W}\">{''.join(_para(p) for p in paragraphs(texts))}</w:body>".encode())
    except (KeyError, ValueError) as e:
        raise OfficeError("That isn't a Word document I can add to.") from e
    if body is None:
        raise OfficeError("That isn't a Word document I can add to.")
    end = body.find(f"{{{W}}}sectPr")
    for p in list(added):
        if end is not None:
            end.addprevious(p)
        else:
            body.append(p)
    return _rewrite(z, {"word/document.xml": _dump(doc)})


# -- the words inside -----------------------------------------------------------------------------------------------
def office_text(path, limit: int = 200_000) -> str:
    ext = str(path).rsplit(".", 1)[-1].lower()
    z = _open_zip(_read(path))
    lines: list[str] = []
    if ext == "docx":
        for p in _xml(z.read("word/document.xml")).iter(f"{{{W}}}p"):
            lines.append("".join((t.text or "") if t.tag == f"{{{W}}}t" else "\t"
                                 for t in p.iter(f"{{{W}}}t", f"{{{W}}}tab")))
    elif ext in ("xlsx", "xlsm"):
        shared = _shared(z)
        for name, part in _sheet_parts(z):
            lines.append(f"[sheet {name}]")
            for _n, vals in _sheet_rows(z, part, shared):
                lines.append(", ".join(str(v) for v in vals))
                if sum(map(len, lines[-200:])) > limit:
                    break
    elif ext == "pptx":
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
        for i, n in enumerate(slides, 1):
            lines.append(f"[slide {i}]")
            for p in _xml(z.read(n)).iter(f"{{{A}}}p"):
                text = "".join(t.text or "" for t in p.iter(f"{{{A}}}t"))
                if text:
                    lines.append(text)
    else:
        raise OfficeError("I can't read inside that kind of file yet.")
    return "\n".join(lines)[:limit]
