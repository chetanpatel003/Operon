"""Slides: a deck described as JSON -> a designed, editable PowerPoint.

Every slide has a layout ("l"):

  cover    {title, sub}
  agenda   {title, items: [..]}
  section  {n, title, sub}
  bullets  {title, items: [..]}
  stats    {title, stats: [[value, label], ..]}             2-4 big numbers
  chart    {title, chart: {type, cats: [..], series: [{name, values: [..]}]}, note}
           type: column | bar | line | pie | doughnut   (native, editable charts)
  timeline {title, steps: [[when, what], ..]}              3-6 steps
  quote    {quote, by}
  cards    {title, cards: [[title, text], ..]}              2-4 cards
  table    {title, head: [..], rows: [[..], ..]}
  compare  {title, left: {title, items}, right: {title, items}}
  closing  {title, sub}

The theme (colours and fonts) comes from the chosen Slides template.
"""

from __future__ import annotations

from io import BytesIO

LAYOUTS = ("cover", "agenda", "section", "bullets", "stats", "chart", "timeline", "quote", "cards", "table",
           "compare", "closing")


def _mix(a: tuple, b: tuple, t: float) -> tuple:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _lum(c: tuple) -> float:
    return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255


def art_palette(th: dict) -> list:
    """The theme as an art palette: darkest, accent, second colour, lightest."""
    cols = [th["bg"], th["surface"], th["title"], th["text"]]
    dark, light = min(cols, key=_lum), max(cols, key=_lum)
    second = th["surface"] if th["surface"] != th["bg"] and th["surface"] not in (dark, light) else _mix(th["accent"], dark, 0.45)
    return ["#%02X%02X%02X" % tuple(c) for c in (dark, th["accent"], second, light)]


def _art_jpeg(th: dict, w: int, h: int, seed: int) -> bytes:
    from io import BytesIO

    from . import art

    buf = BytesIO()
    art.make(th.get("art") or "mesh", art_palette(th), (w, h), seed).save(buf, "JPEG", quality=88, optimize=True)
    buf.seek(0)
    return buf


def render(deck: dict, th: dict) -> bytes:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION, XL_TICK_LABEL_POSITION
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.util import Emu, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)  # 16:9
    W, H = prs.slide_width, prs.slide_height
    blank = prs.slide_layouts[6]
    bg, surface, accent, tcol, text = th["bg"], th["surface"], th["accent"], th["title"], th["text"]
    font, tfont = th["font"], th["titleFont"]
    dark_surface = _lum(surface) < 0.5
    on_surface = (255, 255, 255) if dark_surface else (20, 20, 20)
    soft = _mix(bg, text, 0.10)  # a quiet panel colour on the page
    # Chart colours: every one must stand out against the page.
    palette = []
    for c in (accent, surface, tcol, _mix(accent, bg, 0.45), _mix(accent, tcol, 0.5), text, _mix(surface, tcol, 0.5)):
        if abs(_lum(c) - _lum(bg)) > 0.16 and all(sum(abs(c[i] - q[i]) for i in range(3)) > 70 for q in palette):
            palette.append(c)
    palette = palette or [accent, tcol]
    banded = abs(_lum(surface) - _lum(bg)) > 0.04 or sum(abs(surface[i] - bg[i]) for i in range(3)) > 40
    head_fill = surface if abs(_lum(surface) - _lum(bg)) > 0.2 else accent
    head_text = (255, 255, 255) if _lum(head_fill) < 0.55 else (20, 20, 20)

    def pick(on, *cands):
        """The first colour that reads clearly on `on`."""
        for c in cands:
            if abs(_lum(c) - _lum(on)) > 0.3:
                return c
        return (255, 255, 255) if _lum(on) < 0.5 else (20, 20, 20)

    X = lambda f: Emu(int(W * f))
    Y = lambda f: Emu(int(H * f))

    def rgb(c):
        return RGBColor(*c)

    def page(color=None):
        s = prs.slides.add_slide(blank)
        f = s.background.fill
        f.solid()
        f.fore_color.rgb = rgb(color or bg)
        return s

    def rect(s, x, y, w, h, color, shape=MSO_SHAPE.RECTANGLE):
        r = s.shapes.add_shape(shape, x, y, w, h)
        r.fill.solid()
        r.fill.fore_color.rgb = rgb(color)
        r.line.fill.background()
        r.shadow.inherit = False
        return r

    def tx(s, x, y, w, h, value, size, color, bold=False, f=None, align=None, anchor=None):
        box = s.shapes.add_textbox(x, y, w, h)
        tf = box.text_frame
        tf.word_wrap = True
        if anchor:
            tf.vertical_anchor = anchor
        p = tf.paragraphs[0]
        p.text = str(value or "")
        p.font.size, p.font.bold, p.font.name = Pt(size), bold, f or font
        p.font.color.rgb = rgb(color)
        if align:
            p.alignment = align
        return tf

    def head(s, title, n=None):
        rect(s, X(0.06), Y(0.105), Emu(60000), Y(0.10), accent)
        tx(s, X(0.075), Y(0.075), X(0.85), Y(0.15), title, 30, tcol, True, tfont, anchor=MSO_ANCHOR.MIDDLE)
        if n is not None:
            tx(s, X(0.90), Y(0.92), X(0.06), Y(0.05), str(n), 11, _mix(text, bg, 0.3), align=PP_ALIGN.RIGHT)

    def bullets(s, items, x, y, w, h, size=20, color=None, on=None):
        dot = pick(on or bg, accent, color or text)
        tf = tx(s, x, y, w, h, "", size, color or text)
        for j, b in enumerate([str(i) for i in items][:7]):
            p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
            r1 = p.add_run()
            r1.text = "●  "
            r1.font.size, r1.font.color.rgb, r1.font.name = Pt(size * 0.6), rgb(dot), font
            r2 = p.add_run()
            r2.text = b
            r2.font.size, r2.font.color.rgb, r2.font.name = Pt(size), rgb(color or text), font
            p.space_after = Pt(size * 0.55)
        return tf

    def notes(s, sl):
        if sl.get("notes"):
            s.notes_slide.notes_text_frame.text = str(sl["notes"])

    slides = [sl for sl in (deck.get("slides") or []) if isinstance(sl, dict)]
    if not slides or slides[0].get("l") != "cover":
        slides.insert(0, {"l": "cover", "title": deck.get("title") or "Untitled", "sub": deck.get("subtitle") or ""})

    for n, sl in enumerate(slides, 1):
        lay = sl.get("l") if sl.get("l") in LAYOUTS else ("bullets" if sl.get("items") else "bullets")
        title = str(sl.get("title") or "")
        if lay == "cover":
            s = page()
            s.shapes.add_picture(_art_jpeg(th, 900, 1210, 1), X(0.58), 0, X(0.42), H)
            rect(s, X(0.07), Y(0.26), X(0.07), Emu(70000), accent)
            tx(s, X(0.07), Y(0.30), X(0.47), Y(0.3), title, 44, tcol, True, tfont)
            tx(s, X(0.07), Y(0.62), X(0.46), Y(0.16), sl.get("sub"), 18, text)
        elif lay == "section":
            s = page(surface if surface != bg else bg)
            col = on_surface if surface != bg else tcol
            s.shapes.add_picture(_art_jpeg(th, 640, 1210, 2 + n), X(0.70), 0, X(0.30), H)
            tx(s, X(0.08), Y(0.26), X(0.3), Y(0.2), sl.get("n") or f"{n:02d}", 60, pick(surface if surface != bg else bg, accent, col), True, tfont)
            tx(s, X(0.08), Y(0.46), X(0.58), Y(0.2), title, 40, col, True, tfont)
            tx(s, X(0.08), Y(0.66), X(0.56), Y(0.12), sl.get("sub"), 18, _mix(col, surface if surface != bg else bg, 0.25))
        elif lay == "agenda":
            s = page()
            head(s, title or "Agenda", n)
            items = [str(i) for i in (sl.get("items") or [])][:6]
            for i, it in enumerate(items):
                y = Y(0.27 + i * 0.105)
                tx(s, X(0.08), y, X(0.08), Y(0.09), f"{i + 1:02d}", 22, accent, True, tfont)
                tx(s, X(0.17), y, X(0.75), Y(0.09), it, 20, text, anchor=MSO_ANCHOR.MIDDLE)
                rect(s, X(0.17), Emu(int(y + H * 0.088)), X(0.74), Emu(9000), _mix(bg, text, 0.15))
        elif lay == "stats":
            s = page()
            head(s, title, n)
            stats = [x for x in (sl.get("stats") or []) if isinstance(x, (list, tuple)) and len(x) >= 2][:4] or [["—", ""]]
            k = len(stats)
            gw = 0.84 / k
            panel = surface if surface != bg else soft
            pcol = on_surface if surface != bg else tcol
            for i, (v, lab) in enumerate(stats):
                x = X(0.08 + i * gw)
                rect(s, x, Y(0.32), X(gw - 0.02), Y(0.42), panel, MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.06
                tx(s, x, Y(0.38), X(gw - 0.02), Y(0.18), v, 44, pick(panel, accent, bg, pcol), True, tfont, PP_ALIGN.CENTER)
                tx(s, x, Y(0.57), X(gw - 0.02), Y(0.12), lab, 16, pcol, align=PP_ALIGN.CENTER)
            if sl.get("note"):
                tx(s, X(0.08), Y(0.80), X(0.84), Y(0.08), sl["note"], 14, _mix(text, bg, 0.2))
        elif lay == "chart":
            s = page()
            head(s, title, n)
            ch = sl.get("chart") or {}
            cats = [str(c) for c in (ch.get("cats") or [])][:12]
            series = [x for x in (ch.get("series") or []) if isinstance(x, dict)][:4]
            kind = str(ch.get("type") or "column").lower()
            if kind == "bar":  # PowerPoint draws bar charts bottom-up; keep the first item on top
                cats = cats[::-1]
                series = [dict(se, values=list(se.get("values") or [])[:len(cats)][::-1]) for se in series]
            if cats and series:
                data = CategoryChartData()
                data.categories = cats
                for se in series:
                    vals = []
                    for v in (se.get("values") or [])[:len(cats)]:
                        try:
                            vals.append(float(v))
                        except (TypeError, ValueError):
                            vals.append(0.0)
                    vals += [0.0] * (len(cats) - len(vals))
                    data.add_series(str(se.get("name") or ""), vals)
                xl = {"bar": XL_CHART_TYPE.BAR_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS, "pie": XL_CHART_TYPE.PIE,
                      "doughnut": XL_CHART_TYPE.DOUGHNUT}.get(kind, XL_CHART_TYPE.COLUMN_CLUSTERED)
                wide = not sl.get("note")
                gf = s.shapes.add_chart(xl, X(0.07), Y(0.24), X(0.86 if wide else 0.58), Y(0.66), data)
                chart = gf.chart
                chart.has_title = False
                chart.font.size, chart.font.name = Pt(12), font
                chart.font.color.rgb = rgb(text)
                pie = kind in ("pie", "doughnut")
                chart.has_legend = pie or len(series) > 1
                if chart.has_legend:
                    chart.legend.position = XL_LEGEND_POSITION.BOTTOM
                    chart.legend.include_in_layout = False
                    chart.legend.font.color.rgb = rgb(text)
                plot = chart.plots[0]
                if kind == "doughnut":
                    from pptx.oxml.ns import qn

                    hole = plot._element.find(qn("c:holeSize"))
                    if hole is None:
                        from lxml import etree
                        hole = etree.SubElement(plot._element, qn("c:holeSize"))
                    hole.set("val", "62")
                if pie:
                    for i, pt in enumerate(plot.series[0].points):
                        pt.format.fill.solid()
                        pt.format.fill.fore_color.rgb = rgb(palette[i % len(palette)])
                    plot.has_data_labels = kind == "pie"
                    if kind == "pie":
                      plot.data_labels.number_format = '0"%"' if ch.get("percent") else "General"
                      plot.data_labels.number_format_is_linked = False
                      plot.data_labels.font.color.rgb = rgb(on_surface if _lum(accent) < 0.6 else (20, 20, 20))
                else:
                    for i, se in enumerate(plot.series):
                        c = palette[i % len(palette)]
                        if kind == "line":
                            se.format.line.color.rgb = rgb(c)
                            se.format.line.width = Pt(3)
                            se.smooth = True
                            se.marker.format.fill.solid()
                            se.marker.format.fill.fore_color.rgb = rgb(c)
                            se.marker.format.line.color.rgb = rgb(c)
                        else:
                            se.invert_if_negative = False
                            fill = se.format.fill
                            fill.gradient()
                            fill.gradient_angle = 0 if kind == "bar" else 90
                            stops = fill.gradient_stops
                            stops[0].color.rgb = rgb(_mix(c, (255, 255, 255), 0.28) if kind != "bar" else c)
                            stops[0].position = 0
                            stops[1].color.rgb = rgb(c if kind != "bar" else _mix(c, (255, 255, 255), 0.28))
                            stops[1].position = 1.0
                    try:
                        plot.gap_width = 70
                    except AttributeError:
                        pass
                    if len(series) == 1 and kind != "line":
                        plot.has_data_labels = True
                        plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
                        plot.data_labels.font.color.rgb = rgb(text)
                    for ax in (chart.category_axis, chart.value_axis):
                        ax.tick_labels.font.color.rgb = rgb(text)
                        ax.format.line.color.rgb = rgb(_mix(bg, text, 0.25))
                    chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
                    chart.value_axis.has_major_gridlines = True
                    chart.value_axis.major_gridlines.format.line.color.rgb = rgb(_mix(bg, text, 0.12))
                if not wide:
                    panel = surface if surface != bg else soft
                    rect(s, X(0.68), Y(0.36), X(0.25), Y(0.36), panel, MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.06
                    rect(s, X(0.70), Y(0.41), X(0.035), Emu(50000), pick(panel, accent, bg))
                    tx(s, X(0.70), Y(0.44), X(0.21), Y(0.26), sl["note"], 17, on_surface if surface != bg else tcol,
                       anchor=MSO_ANCHOR.TOP)
        elif lay == "timeline":
            s = page()
            head(s, title, n)
            steps = [x for x in (sl.get("steps") or []) if isinstance(x, (list, tuple)) and len(x) >= 2][:6]
            k = max(1, len(steps))
            rect(s, X(0.08), Y(0.50), X(0.84), Emu(24000), _mix(bg, text, 0.25))
            for i, (when, what) in enumerate(steps):
                cx = 0.08 + (0.84 / k) * (i + 0.5)
                rect(s, Emu(int(W * cx) - 110000), Emu(int(H * 0.50) - 98000), Emu(220000), Emu(220000), accent, MSO_SHAPE.OVAL)
                tx(s, X(cx - 0.42 / k), Y(0.34), X(0.84 / k), Y(0.1), when, 18, accent, True, tfont, PP_ALIGN.CENTER)
                tx(s, X(cx - 0.42 / k), Y(0.56), X(0.84 / k), Y(0.3), what, 15, text, align=PP_ALIGN.CENTER)
        elif lay == "quote":
            s = page(surface if surface != bg else bg)
            col = on_surface if surface != bg else tcol
            tx(s, X(0.08), Y(0.14), X(0.2), Y(0.25), "“", 120, accent, True, "Georgia")
            tx(s, X(0.12), Y(0.32), X(0.78), Y(0.36), sl.get("quote"), 30, col, False, tfont)
            tx(s, X(0.12), Y(0.72), X(0.7), Y(0.08), ("— " + str(sl.get("by"))) if sl.get("by") else "", 16, accent, True)
        elif lay == "cards":
            s = page()
            head(s, title, n)
            cards = [x for x in (sl.get("cards") or []) if isinstance(x, (list, tuple)) and len(x) >= 2][:4] or [["", ""]]
            k = len(cards)
            gw = 0.84 / k
            for i, (ct, cb) in enumerate(cards):
                x = X(0.08 + i * gw)
                rect(s, x, Y(0.28), X(gw - 0.02), Y(0.48), soft, MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.05
                rect(s, Emu(int(x + W * 0.02)), Y(0.32), X(0.035), Emu(50000), accent)
                tx(s, Emu(int(x + W * 0.02)), Y(0.36), X(gw - 0.06), Y(0.14), ct, 19, tcol, True, tfont)
                tx(s, Emu(int(x + W * 0.02)), Y(0.50), X(gw - 0.06), Y(0.24), cb, 15, text)
        elif lay == "table":
            s = page()
            head(s, title, n)
            hd = [str(h) for h in (sl.get("head") or [])][:6]
            rows = [[str(c) for c in r][:len(hd) or 6] for r in (sl.get("rows") or []) if isinstance(r, (list, tuple))][:8]
            if hd and rows:
                gt = s.shapes.add_table(len(rows) + 1, len(hd), X(0.08), Y(0.27), X(0.84), Y(0.08 * (len(rows) + 1))).table
                for j, h in enumerate(hd):
                    c = gt.cell(0, j)
                    c.text = h
                    c.fill.solid()
                    c.fill.fore_color.rgb = rgb(head_fill)
                    p = c.text_frame.paragraphs[0]
                    p.font.bold, p.font.size, p.font.name = True, Pt(15), font
                    p.font.color.rgb = rgb(head_text)
                for i, r in enumerate(rows, 1):
                    for j in range(len(hd)):
                        c = gt.cell(i, j)
                        c.text = r[j] if j < len(r) else ""
                        c.fill.solid()
                        c.fill.fore_color.rgb = rgb(soft if i % 2 else bg)
                        p = c.text_frame.paragraphs[0]
                        p.font.size, p.font.name = Pt(15), font
                        p.font.color.rgb = rgb(text)
        elif lay == "compare":
            s = page()
            head(s, title, n)
            for side, x0 in (("left", 0.08), ("right", 0.51)):
                blk = sl.get(side) or {}
                hl = side == "right"
                rect(s, X(x0), Y(0.27), X(0.41), Y(0.52), (surface if banded else accent) if hl else soft,
                     MSO_SHAPE.ROUNDED_RECTANGLE).adjustments[0] = 0.04
                fill = (surface if banded else accent) if hl else soft
                col = (on_surface if banded else head_text) if hl else tcol
                tx(s, X(x0 + 0.025), Y(0.31), X(0.36), Y(0.1), blk.get("title"), 22, col, True, tfont)
                bullets(s, blk.get("items") or [], X(x0 + 0.025), Y(0.42), X(0.36), Y(0.36), 17, col, fill)
        elif lay == "closing":
            s = page(surface if surface != bg else bg)
            col = on_surface if surface != bg else tcol
            rect(s, X(0.46), Y(0.30), X(0.08), Emu(70000), accent)
            tx(s, X(0.08), Y(0.36), X(0.84), Y(0.2), title or "Thank you", 46, col, True, tfont, PP_ALIGN.CENTER)
            tx(s, X(0.12), Y(0.56), X(0.76), Y(0.14), sl.get("sub"), 18, _mix(col, surface if surface != bg else bg, 0.2),
               align=PP_ALIGN.CENTER)
        else:  # bullets
            s = page()
            head(s, title, n)
            bullets(s, sl.get("items") or sl.get("bullets") or [], X(0.08), Y(0.28), X(0.84), Y(0.62))
        notes(s, sl)

    buf = BytesIO()
    prs.save(buf)
    return buf.getvalue()
