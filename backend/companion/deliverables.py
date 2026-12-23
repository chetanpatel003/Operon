"""Finished files from one simple content format: Word, PDF, Excel, PowerPoint, CSV, Markdown, text and web pages.

Whoever writes the content (the Files terminal's AI with `oculiz make`, a background job with `make_file`) writes it
once, as lines, and the file's extension picks the format:

    # Title                      the document's title (a deck's title slide)
    ## Heading / ### Subheading  a section (a deck: a new slide; a workbook: the next table's sheet name)
    A plain line                 a paragraph (a deck: a point on the slide). **bold** works inside any line.
    - point / * point            a bullet          1. step     a numbered item
    > note                       a quote (a deck: the slide's speaker notes)
    | Month | Sales |            a table row (the first row is the header; a |---| row is skipped). In a workbook a
    | Jan | 1200 |               cell starting with = is a formula (=SUM(B2:B4)); 1,200 / $1,200 / 12% are numbers
    chart: column Sales vs Month a chart of the table above (column|bar|line|pie|scatter; Excel and PowerPoint);
                                 several value columns: "chart: column Product A, Product B vs Month", or every
                                 number column: "chart: column all vs Month"
    pivot: sum Sales by Region   a pivot of the table above (sum|count|average|max|min VALUES by ROWS [and COLUMNS];
                                 Excel: a summary sheet of live formulas, a real PivotTable when Excel is here)
    ---                          a page break (a deck: a new slide)

render(path, lines) -> bytes. Nothing here touches the disk or the network; callers save through their own rules.
"""

from __future__ import annotations

import csv
import html as html_mod
import io
import re
import zipfile
from xml.sax.saxutils import escape

FORMATS = ("docx", "pdf", "xlsx", "pptx", "csv", "md", "txt", "html")
MAX_LINES = 5000
CHARTS = ("column", "bar", "line", "pie", "scatter")


class MakeError(ValueError):
    pass


# -- the content ---------------------------------------------------------------------------------------------------

def lines_of(texts) -> list[str]:
    """Each argument, split on line breaks (also the "\\n" a model types inside a quoted argument)."""
    texts = [texts] if isinstance(texts, str) else list(texts or [])
    out: list[str] = []
    for t in texts:
        out += re.split(r"\r\n|\r|\n|\\n", str(t))
    return out[:MAX_LINES]


_ROW = re.compile(r"^\s*\|(.*)\|\s*$")
_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_PIVOT = re.compile(r"^\s*pivot(?:\s*table)?\s*:\s*(?:(sum|total|count|average|avg|mean|max|min)\s+(?:of\s+)?)?"
                    r"(?:(.+?)\s+)?by\s+(.+?)(?:\s+(?:and|across|then)\s+(.+?))?\s*$", re.I)
_FUNCS = {"sum": "sum", "total": "sum", "count": "count", "average": "average", "avg": "average", "mean": "average",
          "max": "max", "min": "min"}
_TOTAL_ROW = re.compile(r"^\s*(grand\s+)?(total|sum|net|balance)\b", re.I)
_CHART = re.compile(r"^\s*chart\s*:\s*(column|bar|line|pie|scatter)\s+(.+?)\s+(?:vs\.?|against|by)\s+(.+?)\s*$", re.I)


# A deck's effects, for every slide: "transition: fade" (fade, push, wipe, split, cover, dissolve, zoom, cut) and
# "animate: fade" (each slide's title comes in: fade, wipe, dissolve, appear). Live, 18 Dec: "a fade transition on
# every slide and an entrance animation on each title" made a deck with neither.
_EFFECT = re.compile(r"^(transitions?|animat(?:e|ion|ions))\s*:\s*(fade|push|wipe|split|cover|dissolve|zoom|cut|"
                     r"appear)\b", re.I)
_TRANSITIONS = {"fade": "<p:fade/>", "push": '<p:push dir="u"/>', "wipe": '<p:wipe dir="r"/>',
                "split": '<p:split orient="horz" dir="out"/>', "cover": '<p:cover dir="l"/>',
                "dissolve": "<p:dissolve/>", "zoom": '<p:zoom dir="in"/>', "cut": "<p:cut/>"}
_ENTRANCES = {"fade": (10, "fade"), "wipe": (22, "wipe(down)"), "dissolve": (9, "dissolve"), "appear": (1, ""),
              "zoom": (10, "fade"), "push": (10, "fade"), "split": (10, "fade"), "cover": (10, "fade"),
              "cut": (1, "")}
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"


def _slide_effects(slide, transition: str, animate: str) -> None:
    """A transition into the slide and its title's entrance (after the slide comes in, no click), in the slide's
    own XML: <p:transition> and <p:timing> after <p:clrMapOvr>, as PowerPoint writes them."""
    from lxml import etree

    root = slide._element
    for tag in ("transition", "timing"):
        for old in root.findall(f"{{{_P}}}{tag}"):
            root.remove(old)
    after = root.find(f"{{{_P}}}clrMapOvr")
    at = list(root).index(after) + 1 if after is not None else len(root)
    if transition in _TRANSITIONS:
        root.insert(at, etree.fromstring(f'<p:transition xmlns:p="{_P}" spd="med">{_TRANSITIONS[transition]}'
                                         "</p:transition>"))
        at += 1
    title = slide.shapes.title
    if animate in _ENTRANCES and title is not None:
        preset, flt = _ENTRANCES[animate]
        sid = title.shape_id
        tgt = f'<p:tgtEl><p:spTgt spid="{sid}"/></p:tgtEl>'
        show = (f'<p:set><p:cBhvr><p:cTn id="6" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
                f"</p:cTn>{tgt}<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr>"
                '<p:to><p:strVal val="visible"/></p:to></p:set>')
        eff = (f'<p:animEffect transition="in" filter="{flt}"><p:cBhvr><p:cTn id="7" dur="600"/>{tgt}</p:cBhvr>'
               "</p:animEffect>") if flt else ""
        xml = (f'<p:timing xmlns:p="{_P}"><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" '
               'nodeType="tmRoot"><p:childTnLst><p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" '
               'nodeType="mainSeq"><p:childTnLst><p:par><p:cTn id="3" fill="hold"><p:stCondLst>'
               '<p:cond delay="indefinite"/><p:cond evt="onBegin" delay="0"><p:tn val="2"/></p:cond></p:stCondLst>'
               '<p:childTnLst><p:par><p:cTn id="4" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
               f'<p:childTnLst><p:par><p:cTn id="5" presetID="{preset}" presetClass="entr" presetSubtype="0" '
               'fill="hold" grpId="0" nodeType="afterEffect"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
               f"<p:childTnLst>{show}{eff}</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>"
               "</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn>"
               '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
               '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
               "</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst>"
               f'<p:bldLst><p:bldP spid="{sid}" grpId="0"/></p:bldLst></p:timing>')
        root.insert(at, etree.fromstring(xml))


def parse(texts) -> list[dict]:
    """The blocks the lines mean, in order."""
    blocks: list[dict] = []
    table: list[list[str]] | None = None

    def close_table() -> None:
        nonlocal table
        if table:
            width = max(len(r) for r in table)
            rows = [r + [""] * (width - len(r)) for r in table]
            blocks.append({"kind": "table", "header": rows[0], "rows": rows[1:]})
        table = None

    for raw in lines_of(texts):
        s = raw.strip()
        row = _ROW.match(s)
        if row and not _SEP.match(s):
            cells = [c.strip() for c in row.group(1).split("|")]
            table = (table or []) + [cells]
            continue
        if row or (_SEP.match(s) and table is not None and "|" in s):
            continue  # the |---| line under a header
        close_table()
        if not s:
            continue
        fx = _EFFECT.match(s)
        if fx:
            blocks.append({"kind": "transition" if fx.group(1).lower().startswith("trans") else "animate",
                           "type": fx.group(2).lower()})
            continue
        pv = _PIVOT.match(s)
        if pv:
            blocks.append({"kind": "pivot", "func": _FUNCS[(pv.group(1) or "sum").lower()],
                           "y": (pv.group(2) or "").strip(" \"'"), "rows": pv.group(3).strip(" \"'"),
                           "cols": (pv.group(4) or "").strip(" \"'")})
            continue
        m = _CHART.match(s)
        if m:
            blocks.append({"kind": "chart", "type": m.group(1).lower(), "y": m.group(2).strip(" \"'"),
                           "x": m.group(3).strip(" \"'")})
        elif re.fullmatch(r"-{3,}|\*{3,}|_{3,}", s):
            blocks.append({"kind": "break"})
        elif s.startswith("# "):
            blocks.append({"kind": "title", "text": s[2:].strip()})
        elif re.match(r"^#{2,6}\s", s):
            level = len(s) - len(s.lstrip("#"))
            blocks.append({"kind": "heading", "level": min(level, 3), "text": s.lstrip("#").strip()})
        elif re.match(r"^[-*•]\s+", s):
            blocks.append({"kind": "bullet", "text": re.sub(r"^[-*•]\s+", "", s)})
        elif re.match(r"^\d{1,3}[.)]\s+", s):
            n, text = re.match(r"^(\d{1,3})[.)]\s+(.*)$", s).groups()
            blocks.append({"kind": "number", "n": int(n), "text": text})
        elif s.startswith(">"):
            blocks.append({"kind": "quote", "text": s.lstrip("> ").strip()})
        else:
            blocks.append({"kind": "para", "text": s})
    close_table()
    return blocks


def plain(text: str) -> str:
    """A line without its **bold** markers."""
    return re.sub(r"\*\*(.+?)\*\*", r"\1", str(text or ""))


def _runs(text: str) -> list[tuple[str, bool]]:
    """(piece, bold) for a line with **bold** parts."""
    out, pos = [], 0
    for m in re.finditer(r"\*\*(.+?)\*\*", text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(1), True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    return out or [("", False)]


def title_of(blocks: list[dict], default: str = "") -> str:
    return next((plain(b["text"]) for b in blocks if b["kind"] in ("title", "heading")), default)


# -- the number a spreadsheet cell means ------------------------------------------------------------------------------

_NUM = re.compile(r"^\(?([-+]?)[\$€£¥₹]?\s?([-+]?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\)?\s?(%?)$")


def number(cell: str):
    """A float for "1,200", "$1,200.50", "12%" (0.12), "(300)" (-300); None for anything else."""
    s = str(cell or "").strip()
    m = _NUM.match(s)
    if not m:
        return None
    sign = -1 if ("-" in (m.group(1) + m.group(2)) or (s.startswith("(") and s.endswith(")"))) else 1
    v = float(m.group(3).replace(",", "") + (m.group(4) or "")) * sign
    return v / 100 if m.group(5) else v


# -- formulas, for the formats that can't calculate (Excel keeps the formula itself) ------------------------------------

_REF = re.compile(r"\$?([A-Z]{1,2})\$?(\d{1,5})")
_RANGE = re.compile(r"\$?([A-Z]{1,2})\$?(\d{1,5}):\$?([A-Z]{1,2})\$?(\d{1,5})")
_FUNC = re.compile(r"\b(SUM|AVERAGE|AVG|MIN|MAX|COUNT)\(([^()]*)\)", re.I)


def _col(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _arith(expr: str) -> float:
    """+ - * / ( ) and numbers only, through Python's own parser: no names, no calls."""
    import ast
    import operator

    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.USub: operator.neg, ast.UAdd: operator.pos}

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in ops:
            return ops[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in ops:
            return ops[type(n.op)](ev(n.operand))
        raise ValueError("not arithmetic")

    if len(expr) > 400:
        raise ValueError("too long")
    return ev(ast.parse(expr, mode="eval"))


def _show(v: float) -> str:
    return f"{v:,.0f}" if abs(v - round(v)) < 1e-9 else f"{v:,.2f}"


def computed(header: list[str], rows: list[list[str]]) -> list[list[str]]:
    """The rows with each simple formula (=SUM(B2:B4), =B2*C2, =AVERAGE(...)) shown as its value, as a reader of a
    PDF or Word file expects. A formula it can't work out stays as written. Row 1 is the header, as in Excel."""
    grid = [list(header)] + [list(r) for r in rows]

    def val(c: int, r: int, depth: int) -> float:
        if r < 1 or r >= len(grid) or c < 0 or c >= len(grid[r]):
            return 0.0
        cell = plain(grid[r][c])
        if cell.startswith("="):
            v = calc(cell, depth + 1)
            return v if v is not None else 0.0
        n = number(cell)
        return n if n is not None else 0.0

    def calc(f: str, depth: int = 0):
        if depth > 20:
            return None
        expr = f[1:].strip().upper()
        try:
            def fn(m):
                vals = []
                for part in m.group(2).split(","):
                    part = part.strip()
                    rg = _RANGE.fullmatch(part)
                    if rg:
                        c1, r1, c2, r2 = _col(rg.group(1)), int(rg.group(2)) - 1, _col(rg.group(3)), int(rg.group(4)) - 1
                        vals += [val(c, r, depth) for r in range(min(r1, r2), max(r1, r2) + 1)
                                 for c in range(min(c1, c2), max(c1, c2) + 1)]
                    elif part:
                        vals.append(_arith(_REF.sub(lambda x: repr(val(_col(x.group(1)), int(x.group(2)) - 1, depth)),
                                                    part)))
                name = m.group(1).upper()
                if name == "COUNT":
                    return repr(float(len(vals)))
                if not vals:
                    return "0"
                return repr({"SUM": sum(vals), "MIN": min(vals), "MAX": max(vals)}.get(name, sum(vals) / len(vals)))

            for _ in range(10):
                new = _FUNC.sub(fn, expr)
                if new == expr:
                    break
                expr = new
            expr = _REF.sub(lambda x: repr(val(_col(x.group(1)), int(x.group(2)) - 1, depth)), expr)
            return _arith(expr)
        except Exception:
            return None

    out = []
    for r, row in enumerate(grid[1:], 1):
        line = []
        for c, cell in enumerate(row):
            p = plain(cell)
            v = calc(p) if p.startswith("=") else None
            line.append(_show(v) if v is not None else cell)
        out.append(line)
    return out


def _settled(blocks: list[dict]) -> list[dict]:
    """The blocks with each table's formulas worked out (everything but Excel), and each pivot as the summary table
    it stands for."""
    out: list[dict] = []
    last = None
    for b in blocks:
        if b["kind"] == "table":
            b = last = dict(b, rows=computed(b["header"], b["rows"]))
        elif b["kind"] == "pivot":
            b = pivot_table(b, last) if last else None
        if b:
            out.append(b)
    return out


def pivot_table(b: dict, table: dict) -> dict | None:
    """A pivot line as a plain table of its values (Word, PDF, a deck): the same numbers Excel's pivot shows."""
    header, rows = table["header"], table["rows"]
    fields = _pivot_fields(b, header)
    if fields is None:
        return None
    rc, cc, yc = fields
    data = [r for r in rows if not _TOTAL_ROW.match(plain(r[0] if r else "")) and not _TOTAL_ROW.match(plain(r[rc]))]
    func = b["func"]
    keys = list(dict.fromkeys(plain(r[rc]) for r in data if plain(r[rc])))
    ckeys = list(dict.fromkeys(plain(r[cc]) for r in data if plain(r[cc]))) if cc is not None else []

    def agg(match) -> str:
        xs = [number(plain(r[yc])) for r in data if match(r)]
        xs = xs if func == "count" else [x for x in xs if x is not None]
        return _show(_aggregate(func, [x or 0.0 for x in xs]))
    label = {"sum": "Sum", "count": "Count", "average": "Average", "max": "Max", "min": "Min"}[func]
    if ckeys:
        head = [plain(header[rc])] + ckeys + ["Total"]
        body = [[k] + [agg(lambda r, k=k, c=c: plain(r[rc]) == k and plain(r[cc]) == c) for c in ckeys]
                + [agg(lambda r, k=k: plain(r[rc]) == k)] for k in keys]
        body.append(["Grand Total"] + [agg(lambda r, c=c: plain(r[cc]) == c) for c in ckeys] + [agg(lambda r: True)])
    else:
        head = [plain(header[rc]), f"{label} of {plain(header[yc])}"]
        body = [[k, agg(lambda r, k=k: plain(r[rc]) == k)] for k in keys] + [["Grand Total", agg(lambda r: True)]]
    return {"kind": "table", "header": head, "rows": body}


# -- Word ---------------------------------------------------------------------------------------------------------------

_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _wruns(text: str, size: int = 0, bold: bool = False, italic: bool = False, color: str = "") -> str:
    out = []
    for piece, b in _runs(_BAD_XML.sub("", text)):
        props = ("<w:b/>" if (bold or b) else "") + ("<w:i/>" if italic else "") \
            + (f'<w:color w:val="{color}"/>' if color else "") + (f'<w:sz w:val="{size}"/>' if size else "")
        out.append(f'<w:r>{"<w:rPr>" + props + "</w:rPr>" if props else ""}'
                   f'<w:t xml:space="preserve">{escape(piece)}</w:t></w:r>')
    return "".join(out)


def _wp(runs: str, style: str = "", ind: int = 0, hanging: int = 0, after: int = 120, before: int = 0) -> str:
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + f'<w:spacing w:before="{before}" w:after="{after}"/>' \
        + (f'<w:ind w:left="{ind}" w:hanging="{hanging}"/>' if ind else "")
    return f"<w:p><w:pPr>{ppr}</w:pPr>{runs}</w:p>"


def _wtable(header: list[str], rows: list[list[str]]) -> str:
    border = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
                     for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
    out = [f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>{border}</w:tblBorders></w:tblPr>']
    shade = '<w:shd w:val="clear" w:color="auto" w:fill="E8F7F1"/>'
    for i, r in enumerate([header] + rows):
        cells = "".join(
            f'<w:tc><w:tcPr>{shade if i == 0 else ""}</w:tcPr>{_wp(_wruns(c, bold=i == 0), after=40)}</w:tc>'
            for c in r)
        out.append(f"<w:tr>{cells}</w:tr>")
    out.append("</w:tbl>")
    return "".join(out) + _wp("", after=120)


def docx_bytes(blocks: list[dict]) -> bytes:
    body = []
    for b in blocks:
        k = b["kind"]
        if k == "title":
            body.append(_wp(_wruns(b["text"], size=44, bold=True, color="0B3D2E"), after=240))
        elif k == "heading":
            size = {2: 30, 3: 26}.get(b["level"], 26)
            body.append(_wp(_wruns(b["text"], size=size, bold=True, color="0B3D2E"), before=200, after=100))
        elif k == "bullet":
            body.append(_wp(_wruns("•\t" + b["text"]), ind=720, hanging=360, after=60))
        elif k == "number":
            body.append(_wp(_wruns(f'{b["n"]}.\t' + b["text"]), ind=720, hanging=360, after=60))
        elif k == "quote":
            body.append(_wp(_wruns(b["text"], italic=True, color="555555"), ind=720, after=120))
        elif k == "table":
            body.append(_wtable(b["header"], b["rows"]))
        elif k == "break":
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        elif k == "para":
            body.append(_wp(_wruns(b["text"]), after=160))
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    doc = (f'{head}<w:document xmlns:w="{_W}"><w:body>{"".join(body) or "<w:p/>"}'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1300" w:right="1300" w:bottom="1300" '
           'w:left="1300" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>')
    styles = (f'{head}<w:styles xmlns:w="{_W}"><w:docDefaults><w:rPrDefault><w:rPr>'
              '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault>'
              '<w:pPrDefault><w:pPr><w:spacing w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
              '</w:docDefaults></w:styles>')
    ct = "http://schemas.openxmlformats.org/package/2006/content-types"
    rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    odr = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    files = {
        "[Content_Types].xml": f'{head}<Types xmlns="{ct}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.styles+xml"/>'
        '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.settings+xml"/></Types>',
        "_rels/.rels": f'{head}<Relationships xmlns="{rel}"><Relationship Id="rId1" Type="{odr}/officeDocument" '
        'Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": f'{head}<Relationships xmlns="{rel}"><Relationship Id="rId1" '
        f'Type="{odr}/styles" Target="styles.xml"/><Relationship Id="rId2" Type="{odr}/settings" '
        'Target="settings.xml"/></Relationships>',
        "word/document.xml": doc,
        "word/styles.xml": styles,
        # live, 18 Dec: without this Word opened every document in "Compatibility Mode" (an old-format file)
        "word/settings.xml": f'{head}<w:settings xmlns:w="{_W}"><w:compat><w:compatSetting '
        'w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/>'
        '</w:compat></w:settings>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


# -- Excel --------------------------------------------------------------------------------------------------------------

def _sheet_name(name: str, used: set) -> str:
    base = re.sub(r"[\[\]:*?/\\]", " ", plain(name)).strip()[:28] or "Sheet"
    cand, n = base, 2
    while cand.lower() in used:
        cand, n = f"{base[:25]} {n}", n + 1
    used.add(cand.lower())
    return cand


def not_circular(formula: str, r: int, c: int) -> str:
    """A formula whose range covers its own cell (row r, column c, 0-based) sums the block above it instead. Live,
    18 Dec: "Total Expenses" in B12 was written as =SUM(B9:B18) and Excel stopped on a circular-reference warning."""
    from xlsxwriter.utility import xl_col_to_name

    col, row1 = xl_col_to_name(c), r + 1

    def fix(m):
        c1, a, c2, b = m.group(1).upper(), int(m.group(2)), m.group(3).upper(), int(m.group(4))
        if c1 == c2 == col and a <= row1 <= b and row1 > 2:
            return f"{col}2:{col}{row1 - 1}"
        return m.group(0)

    return re.sub(r"\$?([A-Za-z]{1,3})\$?(\d+):\$?([A-Za-z]{1,3})\$?(\d+)", fix, formula)


def total_above(formula: str, r: int, c: int) -> str:
    """A Total row's =SUM over its own column sums the rows above it (live: =SUM(B9:B18) in B5 summed nothing)."""
    from xlsxwriter.utility import xl_col_to_name

    col = xl_col_to_name(c)
    m = re.fullmatch(r"=\s*SUM\(\s*\$?([A-Za-z]{1,3})\$?\d+:\$?([A-Za-z]{1,3})\$?\d+\s*\)\s*", formula, re.I)
    if m and m.group(1).upper() == m.group(2).upper() == col and r >= 2:
        return f"=SUM({col}2:{col}{r})"
    return formula


def xlsx_bytes(blocks: list[dict]) -> bytes:
    return xlsx_build(blocks)[0]


def pivot_specs(path: str, texts) -> list[dict]:
    """What xlsx_build made as formula pivots, for Excel to turn into real PivotTables (docs.make)."""
    if ext_of(path) != "xlsx":
        return []
    blocks = parse(lines_of(texts))
    return xlsx_build(blocks)[1] if any(b["kind"] == "pivot" for b in blocks) else []


_ALL = re.compile(r"^(?:all|every|everything|\*|all\s+(?:the\s+)?\w+|each\s+\w+|every\s+\w+)$", re.I)


def chart_columns(y: str, header: list, rows: list, xc: int) -> list[int]:
    """The value columns of a chart line: one name, several ("Product A, Product B and Product C"), or "all" (every
    column of numbers but the categories). Live, 23 Dec: "a column chart of all 6 products" showed only Product A."""
    names = [plain(h).strip().lower() for h in header]
    y = (y or "").strip().lower()
    if y in names:
        return [names.index(y)]

    def numeric(c):
        vals = [plain(r[c]) for r in rows if c < len(r) and plain(r[c])]
        return bool(vals) and sum(number(v) is not None for v in vals) >= 0.8 * len(vals)
    if _ALL.match(y):
        return [c for c in range(len(header)) if c != xc and numeric(c)]
    parts = [p.strip(" \"'") for p in re.split(r"\s*,\s*|\s+(?:and|&)\s+", y) if p.strip(" \"'")]
    got = [names.index(p) for p in parts if p in names and names.index(p) != xc]
    return list(dict.fromkeys(got)) if len(got) == len(parts) else []


def melt(header: list, rows: list, rows_name: str, value_name: str):
    """A wide table (Month | Product A | Product B ...) as a long one (Month | Product | Sales), for a pivot by a
    name the table spreads over its columns ("pivot: sum Sales by Product"). None when it isn't such a table."""
    names = [plain(h).strip() for h in header]

    def numeric(c):
        vals = [plain(r[c]) for r in rows if c < len(r) and plain(r[c])]
        return bool(vals) and sum(number(v) is not None for v in vals) >= 0.8 * len(vals)
    nums = [c for c in range(len(header)) if numeric(c)]
    labels = [c for c in range(len(header)) if c not in nums]
    if len(nums) < 2 or not labels:
        return None
    lab = labels[0]
    body = [r for r in rows if not _TOTAL_ROW.match(plain(r[lab] if lab < len(r) else ""))]
    long_header = [names[lab], rows_name.strip().title() or "Item", value_name.strip().title() or "Value"]
    long_rows = [[plain(r[lab]), names[c], plain(r[c])] for r in body for c in nums if c < len(r)]
    return long_header, long_rows


def _put_cell(ws, r: int, c: int, v: str, fmt) -> None:
    n = number(plain(v))
    if n is None:
        ws.write_string(r, c, plain(v), fmt)
    else:
        ws.write_number(r, c, n, fmt)


def _pivot_fields(b: dict, header: list[str]):
    """(rows, cols, values) column indexes for a pivot line, or None. "by Region and Month" is one column when the
    table has a column named that; "count by Region" counts the rows."""
    names = [plain(h).strip().lower() for h in header]

    def at(n):
        n = (n or "").strip().lower()
        return names.index(n) if n in names else None
    rows, cols = b["rows"], b["cols"]
    if cols and at(f"{rows} and {cols}") is not None:
        rows, cols = f"{rows} and {cols}", ""
    rc, cc, yc = at(rows), (at(cols) if cols else None), at(b["y"])
    if yc is None and b["func"] == "count":
        yc = rc
    if rc is None or yc is None or (cols and cc is None):
        return None
    return rc, cc, yc


def _aggregate(func: str, xs: list[float]) -> float:
    if func == "count":
        return float(len(xs))
    if not xs:
        return 0.0
    return {"sum": sum, "max": max, "min": min}.get(func, lambda v: sum(v) / len(v))(xs)


def _pivot_sheet(wb, ws, header, rows, b, fields, name: str, fmt) -> dict:
    """A pivot of ws as live formulas (SUMIFS and friends), each with its value cached so any reader shows it."""
    from xlsxwriter.utility import xl_col_to_name

    rc, cc, yc = fields
    calc = computed(header, rows)
    data = [r for r in calc if not _TOTAL_ROW.match(plain(r[0] if r else "")) and not _TOTAL_ROW.match(plain(r[rc]))]
    last = len(data) + 1  # the data rows are the first ones: totals come after them
    src = ws.get_name().replace("'", "''")
    rng = lambda c: f"'{src}'!${xl_col_to_name(c)}$2:${xl_col_to_name(c)}${last}"
    func = b["func"]
    label = {"sum": "Sum", "count": "Count", "average": "Average", "max": "Max", "min": "Min"}[func]
    keys = list(dict.fromkeys(plain(r[rc]) for r in data if plain(r[rc])))
    ckeys = list(dict.fromkeys(plain(r[cc]) for r in data if plain(r[cc]))) if cc is not None else []
    num = lambda r: number(plain(r[yc]))

    def formula(crit: list[tuple[int, str]]) -> str:
        cs = ", ".join(f"{rng(c)}, {ref}" for c, ref in crit)
        if func == "count":
            return f"=COUNTIFS({cs})"
        fn = {"sum": "SUMIFS", "average": "AVERAGEIFS", "max": "MAXIFS", "min": "MINIFS"}[func]
        f = f"{fn}({rng(yc)}, {cs})"
        return f"=IFERROR({f}, 0)" if func == "average" else f"={f}"

    def value(match) -> float:
        xs = [num(r) for r in data if match(r) and (func == "count" or num(r) is not None)]
        return _aggregate(func, [x or 0.0 for x in xs])

    out = wb.add_worksheet(name)
    head = fmt["head"]
    out.write_string(0, 0, plain(header[rc]), head)
    tops = ckeys or [f"{label} of {plain(header[yc])}"]
    for j, k in enumerate(tops, 1):
        out.write_string(0, j, k, head)
    if ckeys:
        out.write_string(0, len(tops) + 1, "Total", head)
    for i, k in enumerate(keys, 1):
        out.write_string(i, 0, k, fmt["cell"])
        if ckeys:
            for j, ck in enumerate(ckeys, 1):
                out.write_formula(i, j, formula([(rc, f"$A{i + 1}"), (cc, f"{xl_col_to_name(j)}$1")]), fmt["cell"],
                                  value(lambda r, k=k, ck=ck: plain(r[rc]) == k and plain(r[cc]) == ck))
        out.write_formula(i, len(tops) + (1 if ckeys else 0), formula([(rc, f"$A{i + 1}")]), fmt["cell"],
                          value(lambda r, k=k: plain(r[rc]) == k))
    g = len(keys) + 1
    out.write_string(g, 0, "Grand Total", head)
    for j in range(1, len(tops) + (2 if ckeys else 1)):
        col = xl_col_to_name(j)
        ck = ckeys[j - 1] if ckeys and j <= len(ckeys) else None
        if func in ("sum", "count"):
            f = f"=SUM({col}2:{col}{g})"
        elif ck is not None:
            f = formula([(cc, f"{col}$1")])
        else:
            f = "=" + {"average": "AVERAGE", "max": "MAX", "min": "MIN"}[func] + f"({rng(yc)})"
        out.write_formula(g, j, f, head, value(lambda r, ck=ck: ck is None or plain(r[cc]) == ck))
    out.set_column(0, 0, max(12, min(40, max([len(k) for k in keys] + [len(plain(header[rc]))]) + 2)))
    out.set_column(1, len(tops) + 1, 14)
    return {"source": ws.get_name(), "last_row": last, "ncols": len(header), "sheet": name,
            "rows": plain(header[rc]), "cols": plain(header[cc]) if cc is not None else "",
            "values": plain(header[yc]), "func": func}


def xlsx_build(blocks: list[dict]) -> tuple[bytes, list[dict]]:
    import xlsxwriter
    from xlsxwriter.utility import xl_rowcol_to_cell

    out = io.BytesIO()
    wb = xlsxwriter.Workbook(out, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    head = wb.add_format({"bold": True, "bg_color": "#E8F7F1", "border": 1, "border_color": "#BFBFBF"})
    cellf = wb.add_format({"border": 1, "border_color": "#D9D9D9"})
    pct = wb.add_format({"border": 1, "border_color": "#D9D9D9", "num_format": "0.0%"})
    money = wb.add_format({"border": 1, "border_color": "#D9D9D9", "num_format": "#,##0.00"})
    titlef = wb.add_format({"bold": True, "font_size": 16})
    used: set = set()
    last_heading = ""
    notes: list[str] = []
    sheets: list = []  # (worksheet, header, nrows)
    specs: list[dict] = []
    title = title_of(blocks, "")
    for b in blocks:
        k = b["kind"]
        if k in ("heading", "title"):
            last_heading = b["text"]
        elif k == "table":
            ws = wb.add_worksheet(_sheet_name(last_heading or f"Sheet{len(sheets) + 1}", used))
            last_heading = ""
            header, rows = b["header"], b["rows"]
            widths = [len(plain(h)) + 2 for h in header]
            for c, h in enumerate(header):
                ws.write_string(0, c, plain(h), head)
            for r, row in enumerate(rows, 1):
                for c, raw in enumerate(row):
                    v = plain(raw)
                    if v.startswith("="):
                        f = not_circular(v, r, c)
                        if c > 0 and re.match(r"^\s*(grand\s+)?total\b", plain(row[0]), re.I):
                            f = total_above(f, r, c)
                        ws.write_formula(r, c, f, cellf)
                    else:
                        n = number(v)
                        if n is None:
                            ws.write_string(r, c, v, cellf)
                        elif v.endswith("%"):
                            ws.write_number(r, c, n, pct)
                        elif "." in v or any(s in v for s in "$€£¥₹"):
                            ws.write_number(r, c, n, money)
                        else:
                            ws.write_number(r, c, n, cellf)
                    if c < len(widths):
                        widths[c] = max(widths[c], min(60, len(v) + 2))
            for c, w in enumerate(widths):
                ws.set_column(c, c, max(8, w))
            ws.freeze_panes(1, 0)
            ws._oculiz_rows = rows
            sheets.append((ws, header, len(rows)))
        elif k == "chart" and sheets:
            ws, header, nrows = sheets[-1]
            names = [plain(h).lower() for h in header]
            if b["x"].lower() not in names or nrows < 1:
                continue
            xc = names.index(b["x"].lower())
            rows_of = [r for r in (getattr(ws, "_oculiz_rows", None) or [])]
            ycs = chart_columns(b["y"], header, rows_of, xc)
            if not ycs:
                continue
            yc = ycs[0]
            while nrows > 1 and rows_of and re.match(r"^\s*(grand\s+)?(total|sum|net|balance)\b",
                                                      plain(rows_of[nrows - 1][xc] if xc < len(rows_of[nrows - 1])
                                                            else ""), re.I):
                nrows -= 1  # live: the pie had a "Total" slice
            ch = wb.add_chart({"type": b["type"]} if b["type"] != "scatter" else {"type": "scatter"})
            sheet = ws.get_name()
            for c in (ycs if b["type"] != "pie" else ycs[:1]):  # a pie shows one series
                ch.add_series({"name": plain(header[c]),
                               "categories": [sheet, 1, xc, nrows, xc], "values": [sheet, 1, c, nrows, c]})
            what = plain(header[yc]) if len(ycs) == 1 else ", ".join(plain(header[c]) for c in ycs[:3]) + (
                "…" if len(ycs) > 3 else "")
            ch.set_title({"name": f"{what} by {plain(header[xc])}"[:100]})
            if b["type"] != "pie" and len(ycs) == 1:
                ch.set_legend({"none": True})
            elif b["type"] != "pie":
                ch.set_legend({"position": "bottom"})
            ch.set_size({"width": 720, "height": 420})
            ws.insert_chart(xl_rowcol_to_cell(1, len(header) + 1), ch)
        elif k == "pivot" and sheets:
            ws, header, nrows = sheets[-1]
            fields = _pivot_fields(b, header)
            src_ws, src_header, src_rows = ws, header, getattr(ws, "_oculiz_rows", None) or []
            if fields is None and not b["cols"]:
                # "pivot: sum Sales by Product" over Month | Product A | Product B ...: the products are columns, so
                # the pivot is made from the same numbers as a long table (live, 23 Dec: no pivot was made at all)
                long = melt(header, src_rows, b["rows"], b["y"] or "Value")
                if long is not None:
                    src_header, src_rows = long
                    src_ws = wb.add_worksheet(_sheet_name("Data by " + src_header[1], used))
                    for c, h in enumerate(src_header):
                        src_ws.write_string(0, c, h, head)
                        src_ws.set_column(c, c, 16)
                    for r, row in enumerate(src_rows, start=1):
                        _put_cell(src_ws, r, 0, row[0], cellf)
                        _put_cell(src_ws, r, 1, row[1], cellf)
                        _put_cell(src_ws, r, 2, row[2], cellf)
                    b = dict(b, rows=src_header[1], y=src_header[2])
                    fields = _pivot_fields(b, src_header)
            if fields is None:
                notes.append(f"(No pivot: the table has no column called {b['y'] if b['y'] else b['rows']}.)")
                continue
            specs.append(_pivot_sheet(wb, src_ws, src_header, src_rows, b, fields,
                                      _sheet_name("Pivot", used), {"head": head, "cell": cellf}))
        elif k in ("para", "bullet", "number", "quote"):
            notes.append(("• " if k == "bullet" else f'{b.get("n")}. ' if k == "number" else "") + plain(b["text"]))
    if notes or not sheets:
        ws = wb.add_worksheet(_sheet_name("Notes" if sheets else (title or "Sheet1"), used))
        row = 0
        if title and not sheets:
            ws.write_string(0, 0, title, titlef)
            row = 2
        for line in notes:
            ws.write_string(row, 0, line)
            row += 1
        ws.set_column(0, 0, 100)
    wb.close()
    return out.getvalue(), specs


# -- PowerPoint -----------------------------------------------------------------------------------------------------------

def pptx_bytes(blocks: list[dict]) -> bytes:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Emu, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)  # 16:9
    accent = RGBColor(0x1F, 0xE3, 0xA1)
    ink = RGBColor(0x0B, 0x3D, 0x2E)

    def bar(slide) -> None:
        shape = slide.shapes.add_shape(1, 0, 0, prs.slide_width, Emu(120000))
        shape.fill.solid()
        shape.fill.fore_color.rgb = accent
        shape.line.fill.background()

    slides: list[dict] = []
    cur: dict | None = None
    title = None
    subtitle: list[str] = []
    fresh = False  # a --- was seen: the next content starts a new slide (unless a heading starts one first)
    for b in blocks:
        k = b["kind"]
        if k == "title" and title is None and not slides:
            title = plain(b["text"])
            continue
        if k == "heading":
            cur = {"title": plain(b["text"]), "items": [], "notes": [], "table": None, "chart": None}
            slides.append(cur)
            fresh = False
            continue
        if k == "break":
            fresh = cur is not None
            continue
        if fresh:
            cur = {"title": cur["title"], "items": [], "notes": [], "table": None, "chart": None}
            slides.append(cur)
            fresh = False
        if cur is None:
            if title is not None and k == "para" and len(subtitle) < 2:
                subtitle.append(plain(b["text"]))
                continue
            cur = {"title": title or "", "items": [], "notes": [], "table": None, "chart": None}
            slides.append(cur)
        if k == "quote":
            cur["notes"].append(plain(b["text"]))
        elif k == "table":
            cur["table"] = b
        elif k == "chart":
            cur["chart"] = b
        elif k in ("para", "bullet", "number", "title"):
            cur["items"].append(plain(b["text"]) if k != "number" else f'{b["n"]}. {plain(b["text"])}')

    if title is not None:
        s = prs.slides.add_slide(prs.slide_layouts[0])
        s.shapes.title.text = title
        s.shapes.title.text_frame.paragraphs[0].runs[0].font.color.rgb = ink
        if len(s.placeholders) > 1:
            s.placeholders[1].text = " · ".join(subtitle)
        bar(s)
    for sd in slides[:80]:
        items = sd["items"]
        chunks = [items[i:i + 7] for i in range(0, len(items), 7)] or [[]]
        for ci, chunk in enumerate(chunks):
            s = prs.slides.add_slide(prs.slide_layouts[1] if not (sd["table"] or sd["chart"]) or chunk
                                     else prs.slide_layouts[5])
            s.shapes.title.text = sd["title"] + (" (continued)" if ci else "")
            if s.shapes.title.text_frame.paragraphs[0].runs:
                s.shapes.title.text_frame.paragraphs[0].runs[0].font.color.rgb = ink
            bar(s)
            body = next((p for p in s.placeholders if p.placeholder_format.idx == 1), None)
            if body is not None:
                if chunk:
                    tf = body.text_frame
                    tf.text = chunk[0]
                    for item in chunk[1:]:
                        tf.add_paragraph().text = item
                    for p in tf.paragraphs:
                        for r in p.runs:
                            r.font.size = Pt(20 if len(chunk) <= 5 else 17)
                    if sd["table"] or sd["chart"]:
                        body.width = int(prs.slide_width * 0.42)
                else:
                    body.element.getparent().remove(body.element)
            left = int(prs.slide_width * (0.5 if chunk else 0.06))
            top, width, height = Emu(1500000), int(prs.slide_width * (0.44 if chunk else 0.88)), Emu(4600000)
            if ci == 0 and sd["table"] is not None and sd["chart"] is None:
                t = sd["table"]
                rows = [t["header"]] + t["rows"][:14]
                shape = s.shapes.add_table(len(rows), len(t["header"]), left, top, width, Emu(370000 * len(rows)))
                for r, row in enumerate(rows):
                    for c, v in enumerate(row):
                        cell = shape.table.cell(r, c)
                        cell.text = plain(v)
                        for p in cell.text_frame.paragraphs:
                            for run in p.runs:
                                run.font.size = Pt(13)
            elif ci == 0 and sd["chart"] is not None:
                tbl = next((b for b in reversed(blocks[:blocks.index(sd["chart"])]) if b["kind"] == "table"), None)
                if tbl is not None:
                    names = [plain(h).lower() for h in tbl["header"]]
                    ch = sd["chart"]
                    xc = names.index(ch["x"].lower()) if ch["x"].lower() in names else None
                    ycs = chart_columns(ch["y"], tbl["header"], tbl["rows"], xc) if xc is not None else []
                    if ycs:
                        data = CategoryChartData()
                        data.categories = [plain(r[xc]) for r in tbl["rows"]]
                        for yc in (ycs if ch["type"] != "pie" else ycs[:1]):
                            data.add_series(plain(tbl["header"][yc]), [number(plain(r[yc])) or 0 for r in tbl["rows"]])
                        kind = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
                                "line": XL_CHART_TYPE.LINE_MARKERS, "pie": XL_CHART_TYPE.PIE,
                                "scatter": XL_CHART_TYPE.LINE_MARKERS}[ch["type"]]
                        s.shapes.add_chart(kind, left, top, width, height, data)
            if sd["notes"] and ci == 0:
                s.notes_slide.notes_text_frame.text = "\n".join(sd["notes"])
    if not prs.slides:
        s = prs.slides.add_slide(prs.slide_layouts[0])
        s.shapes.title.text = title or "Untitled"
    out = io.BytesIO()
    transition = next((b["type"] for b in blocks if b["kind"] == "transition"), "")
    animate = next((b["type"] for b in blocks if b["kind"] == "animate"), "")
    if transition or animate:
        for sl in prs.slides:
            _slide_effects(sl, transition, animate)
    prs.save(out)
    return out.getvalue()


# -- PDF, CSV, text, Markdown, web page ---------------------------------------------------------------------------------

def csv_bytes(blocks: list[dict]) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    tables = [b for b in blocks if b["kind"] == "table"]
    if tables:
        w.writerow([plain(h) for h in tables[0]["header"]])
        for r in tables[0]["rows"]:
            w.writerow([plain(c) for c in r])
    else:
        for b in blocks:
            if "text" in b:
                w.writerow([plain(b["text"])])
    return ("﻿" + out.getvalue()).encode("utf-8")  # the BOM: Excel reads UTF-8 accents right


def txt_bytes(blocks: list[dict]) -> bytes:
    out: list[str] = []
    for b in blocks:
        k = b["kind"]
        if k == "title":
            t = plain(b["text"])
            out += [t, "=" * len(t), ""]
        elif k == "heading":
            t = plain(b["text"])
            out += ["", t, "-" * len(t)]
        elif k == "bullet":
            out.append("  • " + plain(b["text"]))
        elif k == "number":
            out.append(f'  {b["n"]}. ' + plain(b["text"]))
        elif k == "quote":
            out.append('    "' + plain(b["text"]) + '"')
        elif k == "table":
            rows = [b["header"]] + b["rows"]
            widths = [max(len(plain(r[c])) for r in rows) for c in range(len(b["header"]))]
            for i, r in enumerate(rows):
                out.append("  ".join(plain(v).ljust(widths[c]) for c, v in enumerate(r)).rstrip())
                if i == 0:
                    out.append("  ".join("-" * w for w in widths))
            out.append("")
        elif k == "break":
            out.append("\f")
        elif k == "para":
            out += [plain(b["text"]), ""]
    return ("\n".join(out).strip() + "\n").encode("utf-8")


def md_bytes(texts) -> bytes:
    return ("\n".join(lines_of(texts)).strip() + "\n").encode("utf-8")


def html_bytes(blocks: list[dict]) -> bytes:
    def inline(t: str) -> str:
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html_mod.escape(str(t)))

    parts, lst = [], ""
    for b in blocks:
        k = b["kind"]
        want = "ul" if k == "bullet" else "ol" if k == "number" else ""
        if lst and want != lst:
            parts.append(f"</{lst}>")
            lst = ""
        if want and not lst:
            parts.append(f"<{want}>")
            lst = want
        if k == "title":
            parts.append(f"<h1>{inline(b['text'])}</h1>")
        elif k == "heading":
            parts.append(f"<h{b['level']}>{inline(b['text'])}</h{b['level']}>")
        elif k in ("bullet", "number"):
            parts.append(f"<li>{inline(b['text'])}</li>")
        elif k == "quote":
            parts.append(f"<blockquote>{inline(b['text'])}</blockquote>")
        elif k == "table":
            head = "".join(f"<th>{inline(h)}</th>" for h in b["header"])
            body = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in b["rows"])
            parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
        elif k == "break":
            parts.append("<hr>")
        elif k == "para":
            parts.append(f"<p>{inline(b['text'])}</p>")
    if lst:
        parts.append(f"</{lst}>")
    title = html_mod.escape(title_of(blocks, "Document"))
    css = ("body{font:16px/1.6 system-ui,Segoe UI,sans-serif;max-width:780px;margin:48px auto;padding:0 20px;"
           "color:#1c2422}h1,h2,h3{color:#0b3d2e}table{border-collapse:collapse;margin:16px 0}th,td{border:1px solid "
           "#d0d7d4;padding:6px 10px}th{background:#e8f7f1}blockquote{color:#555;border-left:3px solid #1fe3a1;"
           "margin-left:0;padding-left:14px}")
    doc = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title><style>{css}</style>'
           f"</head><body>{''.join(parts)}</body></html>")
    return doc.encode("utf-8")


def ext_of(path: str) -> str:
    m = re.search(r"\.([A-Za-z0-9]{1,5})$", str(path or "").strip())
    e = (m.group(1).lower() if m else "")
    return {"doc": "docx", "markdown": "md", "htm": "html", "text": "txt", "ppt": "pptx", "xls": "xlsx"}.get(e, e)


def render(path: str, texts) -> bytes:
    """The file's bytes for these content lines, in the format its extension names."""
    fmt = ext_of(path)
    if fmt not in FORMATS:
        raise MakeError(f"I can make {', '.join('.' + f for f in FORMATS)} files, not .{fmt or '?'}.")
    lines = lines_of(texts)
    if not any(x.strip() for x in lines):
        raise MakeError("There's nothing to put in it yet.")
    if fmt == "md":
        return md_bytes(lines)
    blocks = parse(lines)
    if fmt == "xlsx":
        return xlsx_bytes(blocks)
    blocks = _settled(blocks)  # a PDF or a Word table shows =SUM(B2:B4)'s value, not the formula
    if fmt == "docx":
        return docx_bytes(blocks)
    if fmt == "pdf":
        from .pdfwrite import pdf_from_blocks

        return pdf_from_blocks(blocks)
    if fmt == "pptx":
        return pptx_bytes(blocks)
    if fmt == "csv":
        return csv_bytes(blocks)
    if fmt == "html":
        return html_bytes(blocks)
    return txt_bytes(blocks)
