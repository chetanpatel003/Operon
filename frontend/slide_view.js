/* Draws a deck slide (the same JSON the PowerPoint is built from) as HTML,
 * so previews and results look like the real .pptx. Sizes are in container
 * units, so one slide scales cleanly from a tiny thumbnail to full screen. */
(function () {
  "use strict";

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const hex = (h) => { const m = /^#?([0-9a-f]{6})$/i.exec(String(h || "").trim()); const n = m ? parseInt(m[1], 16) : 0; return [n >> 16, (n >> 8) & 255, n & 255]; };
  const css = (c) => `rgb(${c.join(",")})`;
  const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
  const lum = (c) => (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255;
  const pick = (on, ...cands) => cands.find((c) => Math.abs(lum(c) - lum(on)) > 0.3) || (lum(on) < 0.5 ? [255, 255, 255] : [20, 20, 20]);
  const pt = (n) => `${(n / 9.6).toFixed(3)}cqw`; // 960pt-wide slide
  const font = (f) => `'${f}', 'Segoe UI', sans-serif`;
  const fmt = (v) => { const n = +v; return Math.abs(n) >= 1000 ? n.toLocaleString() : String(Math.round(n * 10) / 10); };

  const DEFAULT = { bg: "#0B1216", surface: "#0B1216", accent: "#1FE3A1", title: "#F0F6F4", text: "#BECCC8", font: "Segoe UI", titleFont: "Segoe UI Semibold", art: "mesh" };
  const hx = (c) => c.map((v) => v.toString(16).padStart(2, "0")).join("").toUpperCase();
  /** The theme's art (made by Oculiz, same as in the PowerPoint): darkest, accent, second, lightest. */
  function artUrl(T, w, h, seed) {
    const cols = [T.bg, T.surface, T.title, T.text];
    const dark = cols.reduce((a, b) => (lum(b) < lum(a) ? b : a)), light = cols.reduce((a, b) => (lum(b) > lum(a) ? b : a));
    const same = (a, b) => a.every((v, i) => v === b[i]);
    const second = !same(T.surface, T.bg) && !same(T.surface, dark) && !same(T.surface, light) ? T.surface : mix(T.accent, dark, 0.45);
    return oculizUrl(`/api/studio/art?style=${T.art}&p=${[dark, T.accent, second, light].map(hx).join("-")}&w=${w}&h=${h}&seed=${seed}`);
  }

  function theme(t) {
    t = t || DEFAULT;
    const T = { bg: hex(t.bg), surface: hex(t.surface || t.bg), accent: hex(t.accent), title: hex(t.title), text: hex(t.text), font: t.font || "Segoe UI", titleFont: t.titleFont || "Segoe UI Semibold", art: t.art || "mesh" };
    T.banded = Math.abs(lum(T.surface) - lum(T.bg)) > 0.04 || T.surface.reduce((s, v, i) => s + Math.abs(v - T.bg[i]), 0) > 40;
    T.onSurface = lum(T.surface) < 0.5 ? [255, 255, 255] : [20, 20, 20];
    T.soft = mix(T.bg, T.text, 0.1);
    T.headFill = Math.abs(lum(T.surface) - lum(T.bg)) > 0.2 ? T.surface : T.accent;
    T.headText = lum(T.headFill) < 0.55 ? [255, 255, 255] : [20, 20, 20];
    const pal = [];
    [T.accent, T.surface, T.title, mix(T.accent, T.bg, 0.45), mix(T.accent, T.title, 0.5), T.text, mix(T.surface, T.title, 0.5)].forEach((c) => {
      if (Math.abs(lum(c) - lum(T.bg)) > 0.16 && pal.every((q) => q.reduce((s, v, i) => s + Math.abs(v - c[i]), 0) > 70)) pal.push(c);
    });
    T.pal = pal.length ? pal : [T.accent, T.title];
    return T;
  }

  // ---- charts (SVG, 600 x 340)
  function chart(ch, T) {
    const cats = (ch.cats || []).slice(0, 12).map(String);
    const series = (ch.series || []).filter((s) => s && Array.isArray(s.values)).slice(0, 4)
      .map((s) => ({ name: s.name || "", values: cats.map((_, i) => +s.values[i] || 0) }));
    if (!cats.length || !series.length) return "";
    const kind = String(ch.type || "column").toLowerCase();
    const W = 600, H = 340, tc = css(T.text), grid = css(mix(T.bg, T.text, 0.1));
    const uid = "g" + Math.random().toString(36).slice(2, 8);
    const defs = `<defs>${T.pal.map((c, i) => `<linearGradient id="${uid}v${i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${css(mix(c, [255, 255, 255], 0.28))}"/><stop offset="1" stop-color="${css(c)}"/></linearGradient>
      <linearGradient id="${uid}h${i}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${css(c)}"/><stop offset="1" stop-color="${css(mix(c, [255, 255, 255], 0.28))}"/></linearGradient>
      <linearGradient id="${uid}a${i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${css(c)}" stop-opacity="0.32"/><stop offset="1" stop-color="${css(c)}" stop-opacity="0"/></linearGradient>`).join("")}</defs>`;
    const legend = (names) => names.length > 1 ? `<g font-size="13" fill="${tc}">${names.map((n, i) => `<g transform="translate(${W / 2 - names.length * 55 + i * 110},${H - 6})"><rect width="10" height="10" y="-9" rx="2" fill="${css(T.pal[i % T.pal.length])}"/><text x="15">${esc(n.slice(0, 14))}</text></g>`).join("")}</g>` : "";
    if (kind === "pie" || kind === "doughnut") {
      const vals = series[0].values.map((v) => Math.max(0, v));
      const sum = vals.reduce((a, b) => a + b, 0) || 1;
      const cx = W / 2, cy = 150, r = 125, ir = kind === "doughnut" ? 80 : 0;
      let a0 = -Math.PI / 2, out = "";
      vals.forEach((v, i) => {
        const a1 = a0 + (v / sum) * Math.PI * 2, large = a1 - a0 > Math.PI ? 1 : 0;
        const p = (rr, a) => `${(cx + rr * Math.cos(a)).toFixed(1)} ${(cy + rr * Math.sin(a)).toFixed(1)}`;
        const d = vals.length === 1 ? `M ${p(r, 0)} A ${r} ${r} 0 1 1 ${p(r, Math.PI)} A ${r} ${r} 0 1 1 ${p(r, 0)} Z`
          : ir ? `M ${p(r, a0)} A ${r} ${r} 0 ${large} 1 ${p(r, a1)} L ${p(ir, a1)} A ${ir} ${ir} 0 ${large} 0 ${p(ir, a0)} Z`
            : `M ${cx} ${cy} L ${p(r, a0)} A ${r} ${r} 0 ${large} 1 ${p(r, a1)} Z`;
        const fill = T.pal[i % T.pal.length];
        out += `<path d="${d}" fill="${css(fill)}" stroke="${css(T.bg)}" stroke-width="2"/>`;
        if (kind === "pie" && v / sum > 0.06) {
          const am = (a0 + a1) / 2;
          out += `<text x="${(cx + r * 0.62 * Math.cos(am)).toFixed(1)}" y="${(cy + r * 0.62 * Math.sin(am) + 5).toFixed(1)}" text-anchor="middle" font-size="14" font-weight="700" fill="${css(pick(fill, [255, 255, 255], [20, 20, 20]))}">${fmt(v)}${ch.percent ? "%" : ""}</text>`;
        }
        a0 = a1;
      });
      if (ir) {
        const top = vals.indexOf(Math.max(...vals));
        out += `<text x="${cx}" y="${cy + 4}" text-anchor="middle" font-size="34" font-weight="700" fill="${css(T.title)}">${fmt(vals[top])}${ch.percent ? "%" : ""}</text>
          <text x="${cx}" y="${cy + 28}" text-anchor="middle" font-size="13" fill="${tc}">${esc(cats[top].slice(0, 18))}</text>`;
      }
      return `<svg viewBox="0 0 ${W} ${H}" class="sv-svg">${out}${legend(cats)}</svg>`;
    }
    const all = series.flatMap((s) => s.values);
    let lo = Math.min(0, ...all), hi = Math.max(0, ...all);
    if (hi === lo) hi = lo + 1;
    const step = Math.pow(10, Math.floor(Math.log10((hi - lo) / 4))) * ([1, 2, 2.5, 5, 10].find((m) => (hi - lo) / 4 <= Math.pow(10, Math.floor(Math.log10((hi - lo) / 4))) * m) || 10);
    hi = Math.ceil(hi / step) * step; lo = Math.floor(lo / step) * step;
    const ticks = []; for (let v = lo; v <= hi + 1e-9; v += step) ticks.push(v);
    const multi = series.length > 1, bot = multi ? 50 : 30;
    if (kind === "bar") {
      const L = 110, R = W - 30, top = 6, B = H - bot;
      const x = (v) => L + ((v - lo) / (hi - lo)) * (R - L);
      const band = (B - top) / cats.length, bw = Math.min(34, (band * 0.7) / series.length);
      let out = ticks.map((v) => `<line x1="${x(v)}" x2="${x(v)}" y1="${top}" y2="${B}" stroke="${grid}"/><text x="${x(v)}" y="${B + 16}" text-anchor="middle" font-size="12" fill="${tc}">${fmt(v)}</text>`).join("");
      cats.forEach((c, i) => {
        const y0 = top + band * i + (band - bw * series.length) / 2;
        out += `<text x="${L - 8}" y="${top + band * i + band / 2 + 4}" text-anchor="end" font-size="13" fill="${tc}">${esc(c.slice(0, 16))}</text>`;
        series.forEach((s, j) => {
          const v = s.values[i], a = x(Math.min(0, v)), b = x(Math.max(0, v));
          out += `<rect x="${a}" y="${y0 + j * bw}" width="${Math.max(1, b - a)}" height="${bw - 3}" rx="${Math.min(6, (bw - 3) / 2)}" fill="url(#${uid}h${j % T.pal.length})"/>`;
          if (!multi) out += `<text x="${v < 0 ? a - 5 : b + 5}" y="${y0 + bw / 2 + 3}" text-anchor="${v < 0 ? "end" : "start"}" font-size="12" fill="${tc}">${fmt(v)}</text>`;
        });
      });
      return `<svg viewBox="0 0 ${W} ${H}" class="sv-svg">${defs}${out}${legend(series.map((s) => s.name))}</svg>`;
    }
    const L = 50, R = W - 12, top = 18, B = H - bot;
    const y = (v) => B - ((v - lo) / (hi - lo)) * (B - top);
    const band = (R - L) / cats.length;
    let out = ticks.map((v) => `<line x1="${L}" x2="${R}" y1="${y(v)}" y2="${y(v)}" stroke="${grid}"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end" font-size="12" fill="${tc}">${fmt(v)}</text>`).join("");
    out += cats.map((c, i) => `<text x="${L + band * i + band / 2}" y="${B + 18}" text-anchor="middle" font-size="12.5" fill="${tc}">${esc(c.slice(0, 10))}</text>`).join("");
    if (kind === "line") {
      series.forEach((s, j) => {
        const col = css(T.pal[j % T.pal.length]);
        const pts = s.values.map((v, i) => [L + band * i + band / 2, y(v)]);
        out += `<polygon points="${pts[0][0]},${y(Math.max(lo, 0))} ${pts.map((p) => p.join(",")).join(" ")} ${pts[pts.length - 1][0]},${y(Math.max(lo, 0))}" fill="url(#${uid}a${j % T.pal.length})"/>`;
        out += `<polyline points="${pts.map((p) => p.join(",")).join(" ")}" fill="none" stroke="${col}" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>`;
        out += pts.map((p) => `<circle cx="${p[0]}" cy="${p[1]}" r="4.5" fill="${col}"/>`).join("");
      });
    } else {
      const bw = Math.min(46, (band * 0.68) / series.length);
      cats.forEach((_, i) => series.forEach((s, j) => {
        const v = s.values[i], x0 = L + band * i + (band - bw * series.length) / 2 + j * bw;
        const a = y(Math.max(0, v)), b = y(Math.min(0, v));
        out += `<rect x="${x0}" y="${a}" width="${bw - 3}" height="${Math.max(1, b - a)}" rx="${Math.min(6, (bw - 3) / 3)}" fill="url(#${uid}v${j % T.pal.length})"/>`;
        if (!multi) out += `<text x="${x0 + (bw - 3) / 2}" y="${a - 6}" text-anchor="middle" font-size="12" fill="${tc}">${fmt(v)}</text>`;
      }));
    }
    return `<svg viewBox="0 0 ${W} ${H}" class="sv-svg">${defs}${out}${legend(series.map((s) => s.name))}</svg>`;
  }

  // ---- slides
  function render(sl, t, n) {
    const T = theme(t);
    sl = sl || {};
    const lay = sl.l || "bullets";
    const title = esc(sl.title || "");
    const st = (o) => Object.entries(o).map(([k, v]) => `${k}:${v}`).join(";");
    const wrap = (bg, inner) => `<div class="sv" style="background:${css(bg)};color:${css(T.text)};font-family:${font(T.font)}">${inner}</div>`;
    const tfont = `font-family:${font(T.titleFont)}`;
    const head = `<i class="sv-hbar" style="background:${css(T.accent)}"></i><h2 class="sv-h" style="color:${css(T.title)};${tfont};font-size:${pt(30)}">${title}</h2>`;
    const num = n ? `<span class="sv-n" style="color:${css(mix(T.text, T.bg, 0.3))};font-size:${pt(11)}">${n}</span>` : "";
    const bullets = (items, size, color, on) => {
      const dot = pick(on || T.bg, T.accent, color || T.text);
      return `<ul class="sv-ul" style="font-size:${pt(size)};color:${css(color || T.text)}">${(items || []).slice(0, 7).map((b) => `<li><span style="background:${css(dot)}"></span>${esc(b)}</li>`).join("")}</ul>`;
    };
    const darkPage = T.banded ? T.surface : T.bg;
    const darkCol = T.banded ? T.onSurface : T.title;
    if (lay === "cover") {
      return wrap(T.bg, `<img class="sv-art cover" src="${artUrl(T, 900, 1210, 1)}" alt="" loading="lazy" decoding="async" />
        <i class="sv-rule" style="background:${css(T.accent)}"></i>
        <h1 class="sv-cover-t" style="color:${css(T.title)};${tfont};font-size:${pt(44)}">${title}</h1>
        <p class="sv-cover-s" style="font-size:${pt(18)}">${esc(sl.sub)}</p>`);
    }
    if (lay === "section") {
      return wrap(darkPage, `<img class="sv-art section" src="${artUrl(T, 640, 1210, 2 + (n || 1))}" alt="" loading="lazy" decoding="async" />
        <div class="sv-sec"><b style="color:${css(pick(darkPage, T.accent, darkCol))};${tfont};font-size:${pt(60)}">${esc(sl.n || "")}</b>
        <h2 style="color:${css(darkCol)};${tfont};font-size:${pt(40)}">${title}</h2><p style="color:${css(mix(darkCol, darkPage, 0.25))};font-size:${pt(18)}">${esc(sl.sub)}</p></div>`);
    }
    if (lay === "quote") {
      return wrap(darkPage, `<div class="sv-quote"><b style="color:${css(T.accent)};font-size:${pt(120)}">“</b>
        <p style="color:${css(darkCol)};${tfont};font-size:${pt(30)}">${esc(sl.quote)}</p>${sl.by ? `<small style="color:${css(T.accent)};font-size:${pt(16)}">— ${esc(sl.by)}</small>` : ""}</div>`);
    }
    if (lay === "closing") {
      return wrap(darkPage, `<div class="sv-close"><i style="background:${css(T.accent)}"></i><h2 style="color:${css(darkCol)};${tfont};font-size:${pt(46)}">${title || "Thank you"}</h2>
        <p style="color:${css(mix(darkCol, darkPage, 0.2))};font-size:${pt(18)}">${esc(sl.sub)}</p></div>`);
    }
    let body = "";
    if (lay === "agenda") {
      body = `<ol class="sv-agenda">${(sl.items || []).slice(0, 6).map((it, i) => `<li style="border-color:${css(mix(T.bg, T.text, 0.15))}"><b style="color:${css(T.accent)};${tfont};font-size:${pt(22)}">${String(i + 1).padStart(2, "0")}</b><span style="font-size:${pt(20)}">${esc(it)}</span></li>`).join("")}</ol>`;
    } else if (lay === "stats") {
      const panel = T.banded ? T.surface : T.soft, pcol = T.banded ? T.onSurface : T.title;
      const stats = (sl.stats || []).filter((x) => Array.isArray(x)).slice(0, 4);
      body = `<div class="sv-stats">${stats.map(([v, l]) => `<div style="background:${css(panel)}"><b style="color:${css(pick(panel, T.accent, T.bg, pcol))};${tfont};font-size:${pt(44)}">${esc(v)}</b><span style="color:${css(pcol)};font-size:${pt(16)}">${esc(l)}</span></div>`).join("")}</div>
        ${sl.note ? `<p class="sv-note" style="color:${css(mix(T.text, T.bg, 0.2))};font-size:${pt(14)}">${esc(sl.note)}</p>` : ""}`;
    } else if (lay === "chart") {
      const panel = T.banded ? T.surface : T.soft;
      body = `<div class="sv-chart${sl.note ? "" : " wide"}"><div class="sv-plot">${chart(sl.chart || {}, T)}</div>
        ${sl.note ? `<div class="sv-cnote" style="background:${css(panel)};color:${css(T.banded ? T.onSurface : T.title)};font-size:${pt(17)}"><i style="background:${css(pick(panel, T.accent, T.bg))}"></i>${esc(sl.note)}</div>` : ""}</div>`;
    } else if (lay === "timeline") {
      const steps = (sl.steps || []).filter((x) => Array.isArray(x)).slice(0, 6);
      body = `<div class="sv-tl"><i class="sv-tl-line" style="background:${css(mix(T.bg, T.text, 0.25))}"></i>${steps.map(([w, d]) => `<div><b style="color:${css(T.accent)};${tfont};font-size:${pt(18)}">${esc(w)}</b><i style="background:${css(T.accent)}"></i><span style="font-size:${pt(15)}">${esc(d)}</span></div>`).join("")}</div>`;
    } else if (lay === "cards") {
      const cards = (sl.cards || []).filter((x) => Array.isArray(x)).slice(0, 4);
      body = `<div class="sv-cards">${cards.map(([h, b]) => `<div style="background:${css(T.soft)}"><i style="background:${css(T.accent)}"></i><b style="color:${css(T.title)};${tfont};font-size:${pt(19)}">${esc(h)}</b><span style="font-size:${pt(15)}">${esc(b)}</span></div>`).join("")}</div>`;
    } else if (lay === "table") {
      const hd = (sl.head || []).slice(0, 6);
      const rows = (sl.rows || []).filter((r) => Array.isArray(r)).slice(0, 8);
      body = `<table class="sv-table" style="font-size:${pt(15)}"><thead><tr>${hd.map((h) => `<th style="background:${css(T.headFill)};color:${css(T.headText)}">${esc(h)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map((r, i) => `<tr style="background:${css(i % 2 ? T.bg : T.soft)}">${hd.map((_, j) => `<td>${esc(r[j] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    } else if (lay === "compare") {
      body = `<div class="sv-compare">${["left", "right"].map((side) => {
        const blk = sl[side] || {}, hl = side === "right";
        const fill = hl ? (T.banded ? T.surface : T.accent) : T.soft;
        const col = hl ? (T.banded ? T.onSurface : T.headText) : T.title;
        return `<div style="background:${css(fill)}"><b style="color:${css(col)};${tfont};font-size:${pt(22)}">${esc(blk.title)}</b>${bullets(blk.items, 17, col, fill)}</div>`;
      }).join("")}</div>`;
    } else {
      body = bullets(sl.items || sl.bullets, 20);
    }
    return wrap(T.bg, `${head}<div class="sv-body">${body}</div>${num}`);
  }

  /** The slides of a deck, cover first (older decks had no cover slide). */
  function slides(deck) {
    const list = (deck && Array.isArray(deck.slides) ? deck.slides : []).filter((s) => s && typeof s === "object");
    if (!list.length || list[0].l !== "cover") list.unshift({ l: "cover", title: deck?.title || "Untitled", sub: deck?.subtitle || "" });
    return list;
  }

  window.OculizSlideView = { render, slides, theme, DEFAULT };
})();
