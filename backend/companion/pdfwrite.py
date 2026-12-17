"""A PDF from content blocks (deliverables.parse), in pure Python with no library to bundle: A4 pages, Helvetica,
word wrap, page breaks, lists, quotes and tables with grid lines.

Text is Windows-1252 (WinAnsi): curly quotes, dashes and accents work; a character outside it becomes "?".
deliverables.render(".pdf", lines) is the way in.
"""

from __future__ import annotations

import re
import zlib

PAGE_W, PAGE_H = 595.0, 842.0  # A4 in points
MARGIN = 64.0
BODY, H2, H1 = 11.0, 14.0, 20.0
MAX_PAGES = 400

# Helvetica's advance widths (1/1000 em) for ASCII 32-126, from its standard metrics.
_W = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
      556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
      1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
      667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
      333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
      556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]


def _width(text: str, size: float, bold: bool) -> float:
    w = sum(_W[ord(c) - 32] if 32 <= ord(c) <= 126 else 556 for c in text)
    return w * size / 1000.0 * (1.06 if bold else 1.0)


def _wrap(text: str, size: float, bold: bool, width: float) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        while _width(word, size, bold) > width:  # a word longer than the line: break it
            cut = len(word)
            while cut > 1 and _width(word[:cut], size, bold) > width:
                cut -= 1
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:cut])
            word = word[cut:]
        trial = f"{cur} {word}" if cur else word
        if _width(trial, size, bold) <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def _esc(text: str) -> bytes:
    raw = text.encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def pdf_bytes(texts) -> bytes:
    """A PDF from content lines (deliverables.parse's format)."""
    from .deliverables import parse

    return pdf_from_blocks(parse(texts))


def pdf_from_blocks(blocks: list[dict]) -> bytes:
    from .deliverables import plain

    width = PAGE_W - 2 * MARGIN
    pages: list[list[bytes]] = [[]]
    y = PAGE_H - MARGIN

    def room(lead: float) -> bool:
        nonlocal y
        if y - lead < MARGIN:
            if len(pages) >= MAX_PAGES:
                return False
            pages.append([])
            y = PAGE_H - MARGIN
        return True

    def text_at(text: str, x: float, size: float, font: bytes) -> None:
        pages[-1].append(b"BT " + font + b" %.1f Tf %.2f %.2f Td (" % (size, x, y) + _esc(text) + b") Tj ET")

    def line(text: str, x: float, size: float, bold: bool = False, italic: bool = False) -> None:
        nonlocal y
        lead = size * 1.4
        if not room(lead):
            return
        y -= lead
        text_at(text, x, size, b"/F2" if bold else b"/F3" if italic else b"/F1")

    def table(header: list[str], rows: list[list[str]]) -> None:
        nonlocal y
        n = max(1, len(header))
        colw = width / n
        size = BODY - 1 if n <= 4 else BODY - 2.5
        for i, r in enumerate([header] + rows):
            cells = [_wrap(plain(c), size, i == 0, colw - 8) for c in (list(r) + [""] * n)[:n]]
            h = max(len(c) for c in cells) * size * 1.35 + 6
            if not room(h):
                return
            top = y
            if i == 0:
                pages[-1].append(b"0.91 0.97 0.95 rg %.2f %.2f %.2f %.2f re f 0 0 0 rg" % (MARGIN, top - h, width, h))
            for c, wrapped in enumerate(cells):
                yy = top - 3
                for ln in wrapped:
                    yy -= size * 1.35
                    pages[-1].append(b"BT " + (b"/F2" if i == 0 else b"/F1") + b" %.1f Tf %.2f %.2f Td (" % (
                        size, MARGIN + c * colw + 4, yy + 2) + _esc(ln) + b") Tj ET")
            pages[-1].append(b"0.75 G 0.5 w %.2f %.2f %.2f %.2f re S" % (MARGIN, top - h, width, h))
            for c in range(1, n):
                pages[-1].append(b"%.2f %.2f m %.2f %.2f l S" % (MARGIN + c * colw, top, MARGIN + c * colw, top - h))
            y = top - h
        y -= 10

    for b in blocks:
        kind = b["kind"]
        text = plain(b.get("text", ""))
        if kind == "title":
            for ln in _wrap(text, H1, True, width):
                line(ln, MARGIN, H1, True)
            y -= 10
        elif kind == "heading":
            size = H2 if b.get("level", 2) <= 2 else BODY + 1.5
            y -= 6
            for ln in _wrap(text, size, True, width):
                line(ln, MARGIN, size, True)
            y -= 2
        elif kind in ("bullet", "number"):
            mark = "\u2022" if kind == "bullet" else f'{b.get("n", 1)}.'
            for i, ln in enumerate(_wrap(text, BODY, False, width - 22)):
                if i == 0:
                    line(mark, MARGIN + 4, BODY)
                    y += BODY * 1.4  # the item's text on the same line as its mark
                line(ln, MARGIN + 20, BODY)
            y -= 2
        elif kind == "quote":
            for ln in _wrap(text, BODY, False, width - 30):
                line(ln, MARGIN + 24, BODY, italic=True)
            y -= 6
        elif kind == "table":
            table(b["header"], b["rows"])
        elif kind == "break":
            if pages[-1]:
                pages.append([])
                y = PAGE_H - MARGIN
        elif kind == "para":
            for ln in _wrap(text, BODY, False, width):
                line(ln, MARGIN, BODY)
            y -= 7

    objs: list[bytes] = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    add(b"")  # 1: catalog (filled below)
    add(b"")  # 2: pages (filled below)
    f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    f3 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Oblique /Encoding /WinAnsiEncoding >>")
    kids = []
    for ops in pages:
        data = zlib.compress(b"\n".join(ops) or b" ")
        c = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R "
                        b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R /F3 %d 0 R >> >> >>" % (PAGE_W, PAGE_H, c, f1, f2, f3)))
    objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)
