/* Oculiz companion overlay.
 *
 * One of these runs per display, in a transparent, click-through,
 * always-on-top window that never takes focus. The Rust shell feeds it the
 * cursor and the global keys (hold Ctrl+O to talk, Ctrl+Win to dictate,
 * double-tap Ctrl to type); the Python backend does the listening, looking,
 * thinking and talking and streams back what to draw.
 */
(function () {
  "use strict";

  const T = window.__TAURI__ || null;
  const invoke = (cmd, args) => (T ? T.core.invoke(cmd, args || {}).catch((e) => console.warn(cmd, e)) : Promise.resolve());
  const listen = (name, fn) => (T ? T.event.listen(name, (e) => fn(e.payload || {})) : null);
  const $ = (sel) => document.querySelector(sel);

  // ------------------------------------------------------------ this display
  const qs = new URLSearchParams(location.search);
  const MON = {
    index: +qs.get("i") || 0,
    x: +qs.get("x") || 0,
    y: +qs.get("y") || 0,
    w: +qs.get("w") || Math.round(innerWidth * devicePixelRatio),
    h: +qs.get("h") || Math.round(innerHeight * devicePixelRatio),
    s: +qs.get("s") || devicePixelRatio || 1,
    primary: qs.get("p") === "1",
  };
  const monDict = () => ({ index: MON.index, x: MON.x, y: MON.y, w: MON.w, h: MON.h, scale: MON.s, primary: MON.primary });
  const toLocal = (px, py) => [(px - MON.x) / MON.s, (py - MON.y) / MON.s];
  const toPhys = (lx, ly) => [MON.x + lx * MON.s, MON.y + ly * MON.s];
  const vw = () => innerWidth;
  const vh = () => innerHeight;

  // ------------------------------------------------------------ elements
  const els = {
    marks: $("#marks"), labels: $("#labels"), cards: $("#cards"),
    confirmHost: $("#confirmHost"), progressHost: $("#progressHost"),
    voice: $("#voice"), edge: $("#edge"), bubble: $("#bubble"), bubbleBg: $("#bubble .bg"), you: $("#bubble .you"), say: $("#bubble .say"), pills: $("#bubble .pills"),
    guidebar: $("#guidebar"), guideText: $("#guidebar .text"), guideDone: $("#guidebar .done"), guideStop: $("#guidebar .stop"),
    guideDoit: $("#guidebar .doit"), planbar: $("#planbar"), planList: $("#planbar ol"), planCount: $("#planbar .pc"), planMin: $("#planbar .pmin"),
    typebox: $("#typebox"), typeinput: $("#typeinput"), toasts: $("#toasts"),
    waveBars: Array.from(document.querySelectorAll("#voice > i")),
    waveLabel: $("#voice .wl"),
    orb: $("#orb"), orbCore: $("#orb .orb-core"), orbMenu: $("#orb .orb-menu"),
    presentChip: $("#presentChip"), presentText: $("#presentChip .ptext"),
    presentWave: Array.from(document.querySelectorAll("#presentChip .pwave i")),
    modelMenu: $("#modelMenu"), dockGhost: $("#dockGhost"), teachPill: $("#teachPill"),
  };

  const CALM = window.matchMedia("(prefers-reduced-motion: reduce)");
  const SPRING = getComputedStyle(document.documentElement).getPropertyValue("--spring-glide").trim() || "ease-out";

  // ------------------------------------------------------------ state
  const cfg = {
    enabled: true,
    orb: { enabled: true, open_on: "hover", position: null },
  };
  const cursor = { x: vw() / 2, y: vh() / 2 };
  let mood = "idle";  // what Oculiz is doing: idle, listening, dictating, thinking or speaking
  let turn = null; // the answer currently on screen
  // Where the bubble is pinned: "orb" (under the orb) or a fixed [x, y].
  // Set when a bubble first appears, so it never chases the mouse.
  let bubbleAnchor = null;
  let guide = null; // {kind:"target"|"manual", rect:[x,y,w,h] local, screen, label, shot}
  let skillRun = null; // a taught skill being replayed: {id, title, auto}
  let guideOnly = false; // phase 5 (f): the user chose to be guided through the rest (no Do it for me)
  // A spoken back-and-forth: after each spoken answer Oculiz listens again,
  // until "okay thanks", Stop, Esc, or silence.
  const convo = { on: false, quietRounds: 0 };
  let spokenTurn = false;  // the request now running was spoken, not typed (the user, 20 Dec: answer its cards by voice)
  let listening = ""; // "talk" | "dictate" | ""
  let levelTimer = 0;
  let clearTimer = 0;
  let busy = false;
  let typeOpen = false;
  // The trust gate's confirm card (phase 4): {id, card, focus, listening}, or null.
  let confirmCard = null;
  let progressCard = null;  // F84: a long install, download or scan
  let lastStepText = "";
  // The floating orb (centre, in this window's CSS px).
  const orb = { x: 0, y: 0, shown: false, open: false, drag: null, closeTimer: 0 };
  let orbNear = false; // pointer close to the orb (it wakes up)
  // Hands-free listening ("Hey Oculiz" / the orb's Talk): ends on its own after a pause.
  let hands = null;
  // The user is in a different window (or browser tab) from the one the answer is about.
  let away = false;
  // Presenting: started from the app's screen button. Hands-free and always allowed to look.
  const present = { on: false, log: [], cur: null, drag: null, dock: "top" };
  try { present.dock = localStorage.getItem("oc_present_dock") || "top"; } catch (e) { /* storage off */ }
  if (!["top", "bottom", "left", "right"].includes(present.dock)) present.dock = "top";

  // ------------------------------------------------------------ helpers
  async function post(path, body, signal) {
    const r = await fetch(path, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}), signal,
    });
    return r;
  }
  async function postJSON(path, body) {
    try {
      const r = await post(path, body);
      return await r.json();
    } catch (e) {
      return { ok: false, error: String(e) };
    }
  }
  const svg = (tag, attrs) => {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const k in attrs || {}) el.setAttribute(k, attrs[k]);
    return el;
  };
  const div = (cls, text) => {
    const el = document.createElement("div");
    el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  };
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  /** Diagnostics into companion.log (overlays have no visible console). */
  const clog = (msg) => {
    try { fetch("/api/companion/log", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ i: MON.index, msg }) }); } catch (e) { /* ignore */ }
  };
  const rectsOverlap = (a, b) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];

  /** A sound from the shared set (sounds.js); silent when the user turned sounds off. */
  const sound = (name) => { try { if (window.OculizSound) window.OculizSound.play(name); } catch (e) { /* no audio */ } };

  function setBusy(b) {
    b = !!b;
    if (b === busy) return;
    busy = b;
    invoke("companion_busy", { busy: b });
  }
  function recomputeBusy() {
    setBusy(!!(listening || typeOpen || guide || orb.open || convo.on || els.bubble.classList.contains("pinned")
      || (turn && (!turn.ended || turn.drawn.length || turn.pillsShown))));
  }

  // Click-through except over our own controls.
  let regionsQueued = false;
  function updateRegions() {
    if (regionsQueued) return;
    regionsQueued = true;
    requestAnimationFrame(() => {
      regionsQueued = false;
      const rects = [];
      const add = (el) => {
        if (!el || el.classList.contains("hidden")) return;
        if (away && (el === els.guidebar || el === els.planbar)) return;
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) rects.push([r.left - 4, r.top - 4, r.width + 8, r.height + 8]);
      };
      if (els.bubble.classList.contains("pinned")) add(els.bubble);
      else if (els.pills.childElementCount) add(els.pills);
      if (els.bubble.querySelector(".act")) add(els.bubble.querySelector(".act"));
      add(els.guidebar);
      add(els.planbar);
      add(els.typebox);
      add(els.presentChip);
      add(els.modelMenu);
      add(els.teachPill);
      if (confirmCard) add(confirmCard.card.el);
      if (progressCard) add(progressCard.card.el);
      els.toasts.querySelectorAll(".toast").forEach(add);
      if (orb.shown) {
        add(els.orbCore);
        if (orb.open) add(els.orbMenu);
      }
      // While the orb is being dragged the whole display catches the pointer,
      // so a fast drag never "drops" it onto the app underneath.
      invoke("companion_regions", { rects: orb.drag || present.drag ? [[0, 0, vw(), vh()]] : rects });
    });
  }
  function inOurUI(lx, ly) {
    const hit = (el) => {
      if (!el || el.classList.contains("hidden")) return false;
      const r = el.getBoundingClientRect();
      return lx >= r.left - 4 && lx <= r.right + 4 && ly >= r.top - 4 && ly <= r.bottom + 4;
    };
    return hit(els.pills) || (els.bubble.classList.contains("pinned") && hit(els.bubble)) || (!away && (hit(els.guidebar) || hit(els.planbar))) || hit(els.typebox) || hit(els.presentChip) || hit(els.modelMenu) || hit(els.teachPill) || Array.from(els.toasts.children).some(hit)
      || (orb.shown && (hit(els.orbCore) || (orb.open && hit(els.orbMenu))));
  }

  // ------------------------------------------------------------ the companion
  let thoughtTurn = null;  // the turn whose "thinking" has been heard: once per request, not once per step
  function setState(s) {
    if (s === "thinking" && turn !== thoughtTurn) { thoughtTurn = turn; sound("think"); }
    mood = s;
    els.orb.dataset.state = s;
    updateOrbIdle();
    showVoice();
  }
  /** Listening: the voice pill comes out of the orb (or sits at the bottom of this display when the orb isn't on it),
   * and the edges of the screen light up. Nothing follows the mouse. */
  function showVoice() {
    const on = (mood === "listening" || mood === "dictating") && cfg.enabled && !present.on;
    els.edge.classList.toggle("voice", on && mood === "listening");
    els.voice.classList.toggle("hidden", !on);
    if (!on) return;
    const w = els.voice.offsetWidth, h = els.voice.offsetHeight;
    const left = orb.x > vw() / 2;
    const x = !orb.shown ? (vw() - w) / 2 : left ? orb.x - 16 - w : orb.x + 16;
    const y = !orb.shown ? vh() - h - 84 : orb.y - h / 2;
    els.voice.dataset.from = !orb.shown ? "none" : left ? "left" : "right";
    els.voice.style.translate = `${clamp(x, 8, vw() - w - 8).toFixed(1)}px ${clamp(y, 8, vh() - h - 8).toFixed(1)}px`;
  }

  // ------------------------------------------------------------ bubble
  /** An answer as it reads best: "• " and "1. " lines as a list with its own indent, "Sources: …" small at the end,
   *  everything else as it is. Text only (textContent): nothing in an answer is ever markup. */
  function paintSay(el, text) {
    const lines = String(text).split("\n");
    if (!lines.some((l) => /^\s*(?:•|\d{1,2}[.)])\s+\S|^Sources?: /.test(l))) { el.textContent = text; return; }
    const box = document.createDocumentFragment();
    for (const l of lines) {
      if (!l.trim()) continue;
      const m = /^\s*(•|\d{1,2}[.)])\s+(.+)$/.exec(l);
      const row = document.createElement("div");
      if (m) {
        row.className = "li";
        const dot = document.createElement("span"), words = document.createElement("span");
        dot.className = m[1] === "•" ? "dot" : "num";
        dot.textContent = m[1] === "•" ? "" : m[1];
        words.textContent = m[2];
        row.append(dot, words);
      } else {
        row.className = /^Sources?: /.test(l) ? "src" : "p";
        row.textContent = l;
      }
      box.appendChild(row);
    }
    el.replaceChildren(box);
  }
  function showBubble({ you, say, status, error } = {}) {
    if (you !== undefined) els.you.textContent = you || "";
    if (say !== undefined) {
      const first = !status && els.say.classList.contains("status");  // the words replace "Thinking"
      paintSay(els.say, say || "");
      els.say.className = "say" + (status ? " status" : "") + (error ? " error" : "") + (first ? " fresh" : "");
    }
    if (els.bubble.classList.contains("hidden") || !bubbleAnchor) {
      bubbleAnchor = orb.shown ? "orb"
        : [cursor.x, cursor.y];
    }
    els.bubble.classList.remove("hidden", "dim");
    placeBubble();
    updateRegions();
  }
  function pinBubble(on) {
    if (on && !els.bubble.classList.contains("pinned")) {
      sound(els.say.classList.contains("error") ? "error" : "card");
      burst();
    }
    els.bubble.classList.toggle("pinned", !!on);
    placeBubble();
    updateRegions();
    recomputeBusy();
  }
  /** The answer is ready: one ring of light leaves the orb. */
  function burst() {
    if (!orb.shown) return;
    els.orb.classList.remove("burst");
    void els.orb.offsetWidth;  // start it again
    els.orb.classList.add("burst");
    setTimeout(() => els.orb.classList.remove("burst"), 900);
  }
  function hideBubble() {
    els.bubble.classList.add("hidden");
    els.bubble.classList.remove("pinned");
    bubbleAnchor = null;
    bubbleBox = null;
    els.pills.innerHTML = "";
    els.you.textContent = "";
    els.say.textContent = "";
    updateRegions();
  }
  /** The card moves to its place; when its size changed it grows from what it was into what it is (only the glass
   * behind the words moves, so the words never jump or stretch). */
  let bubbleBox = null;
  let growing = null;
  function moveBubble(x, y, w, h) {
    const was = bubbleBox;
    bubbleBox = { x, y, w, h };
    els.bubble.style.translate = `${x.toFixed(1)}px ${y.toFixed(1)}px`;
    if (!was || (Math.abs(was.w - w) < 2 && Math.abs(was.h - h) < 2) || CALM.matches || !els.bubbleBg.animate) return;
    const now = getComputedStyle(els.bubbleBg);  // mid-growth: carry on from there
    const [l, t, r, b] = [now.left, now.top, now.right, now.bottom].map((v) => parseFloat(v) || 0);
    const from = { left: `${was.x + l - x}px`, top: `${was.y + t - y}px`, right: `${x + w - (was.x + was.w - r)}px`, bottom: `${y + h - (was.y + was.h - b)}px` };
    const to = { left: "-1px", top: "-1px", right: "-1px", bottom: "-1px" };
    if (growing) growing.cancel();
    try { growing = els.bubbleBg.animate([from, to], { duration: 360, easing: SPRING }); }
    catch (e) { growing = els.bubbleBg.animate([from, to], { duration: 260, easing: "cubic-bezier(0.2, 1, 0.3, 1)" }); }
  }
  function placeBubble() {
    if (els.bubble.classList.contains("hidden")) return;
    const bw = els.bubble.offsetWidth, bh = els.bubble.offsetHeight;
    if (present.on) {
      const [x, y] = presentSpot(bw, bh, 10);
      moveBubble(x, y, bw, bh);
      updateRegions();
      return;
    }
    if (bubbleAnchor === "orb" && orb.shown) {
      // Just under the orb (above it when the orb sits low), kept on screen.
      const below = orb.y + 40 + bh < vh() - 12;
      const x = clamp(orb.x - bw / 2, 12, vw() - bw - 12);
      const y = below ? orb.y + 40 : orb.y - 40 - bh;
      moveBubble(x, clamp(y, 12, vh() - bh - 12), bw, bh);
      els.bubble.style.transformOrigin = `${clamp(orb.x - x, 20, bw - 20).toFixed(0)}px ${below ? 0 : bh}px`;  // it grows out of the orb
      updateRegions();
      return;
    }
    const fixed = Array.isArray(bubbleAnchor);
    const bx = fixed ? bubbleAnchor[0] : cursor.x;
    const by = fixed ? bubbleAnchor[1] : cursor.y;
    // Beside that spot, on whichever side doesn't cover what's drawn.
    const taken = placed.concat(turn ? turn.drawn.map((d) => d.box).filter(Boolean) : []);
    const cands = [
      [bx + 24, by + 10], [bx - 24 - bw, by + 10], [bx + 24, by - 10 - bh], [bx - 24 - bw, by - 10 - bh],
      [bx - bw / 2, by + 34], [bx - bw / 2, by - 34 - bh],
    ];
    let best = null, bestHits = Infinity;
    for (const [cx, cy] of cands) {
      const r = [clamp(cx, 12, vw() - bw - 12), clamp(cy, 12, vh() - bh - 12), bw, bh];
      const hits = taken.filter((tk) => rectsOverlap(tk, r)).length;
      if (hits < bestHits) {
        best = r;
        bestHits = hits;
        if (!hits) break;
      }
    }
    moveBubble(best[0], best[1], bw, bh);
    if (els.pills.childElementCount) updateRegions();
  }

  function shotPoint(shot, x, y) {
    const m = shot.monitor;
    return toLocal(m.x + (x * m.w) / shot.w, m.y + (y * m.h) / shot.h);
  }
  function shotRect(shot, r) {
    const [x, y] = shotPoint(shot, r.x, r.y);
    const [x2, y2] = shotPoint(shot, r.x + r.w, r.y + r.h);
    return [x, y, x2 - x, y2 - y];
  }
  function physToShot(shot, px, py) {
    const m = shot.monitor;
    return [((px - m.x) * shot.w) / m.w, ((py - m.y) * shot.h) / m.h];
  }

  // ------------------------------------------------------------ drawing
  function rrPath(x, y, w, h, r) {
    r = Math.max(0, Math.min(r, w / 2, h / 2));
    return `M${x + r},${y} H${x + w - r} A${r},${r} 0 0 1 ${x + w},${y + r} V${y + h - r} A${r},${r} 0 0 1 ${x + w - r},${y + h} H${x + r} A${r},${r} 0 0 1 ${x},${y + h - r} V${y + r} A${r},${r} 0 0 1 ${x + r},${y} Z`;
  }
  function ringRadius(w, h) {
    const s = Math.min(w, h), l = Math.max(w, h);
    if (s <= 40) return s / 2; // pill for thin things, circle-ish for small ones
    if (l <= 90 && l < s * 1.4) return s / 2;
    return Math.max(8, Math.min(16, s * 0.12));
  }
  function penDraw(path, ms) {
    els.marks.lastChild.appendChild(path);
    const len = path.getTotalLength ? path.getTotalLength() : 600;
    path.style.strokeDasharray = `${len}`;
    path.style.strokeDashoffset = `${len}`;
    path.style.setProperty("--dur", `${ms || Math.min(900, 320 + len * 0.45)}ms`);
    path.classList.add("draw");
  }

  const placed = []; // label boxes already on screen, so names never stack
  function placeLabel(el, box, prefer) {
    els.labels.appendChild(el);
    const w = el.offsetWidth, h = el.offsetHeight;
    const [x, y, bw, bh] = box;
    const cx = x + bw / 2;
    const options = {
      above: [cx - w / 2, y - h - 9],
      below: [cx - w / 2, y + bh + 9],
      right: [x + bw + 10, y + bh / 2 - h / 2],
      left: [x - w - 10, y + bh / 2 - h / 2],
    };
    const order = prefer === "below" ? ["below", "above", "right", "left"] : ["above", "below", "right", "left"];
    let best = null;
    for (const k of order) {
      let [lx, ly] = options[k];
      lx = clamp(lx, 8, vw() - w - 8);
      ly = clamp(ly, 8, vh() - h - 8);
      const r = [lx, ly, w, h];
      if (!placed.some((p) => rectsOverlap(p, r)) && !rectsOverlap(r, [x, y, bw, bh])) {
        best = r;
        break;
      }
      if (!best) best = r;
    }
    el.style.left = best[0] + "px";
    el.style.top = best[1] + "px";
    placed.push(best);
    return best;
  }

  function drawMark(t, m) {
    const g = svg("g", { class: "mark" });
    els.marks.appendChild(g);
    const drawn = { g, extra: [], box: null };
    const shot = t.shot;
    const pad = 6;
    // Nothing on screen to point at (the model's numbers were off it): the words stand alone.
    if (m.source === "none" && (m.kind === "ring" || m.kind === "target" || m.kind === "point")) {
      t.drawn.push(drawn);
      return drawn;
    }
    if (m.source === "guess" && (m.kind === "ring" || m.kind === "target" || m.kind === "point")) {
      // Nothing confirms the spot: a soft area that says so, never a sharp ring.
      const [x, y, w, h] = m.kind === "point"
        ? (() => { const [px, py] = shotPoint(shot, m.x, m.y); return [px - 16, py - 16, 32, 32]; })()
        : shotRect(shot, m);
      const grow = 18;
      const bx = x - grow, by = y - grow, bw = w + grow * 2, bh = h + grow * 2;
      g.appendChild(svg("path", { d: rrPath(bx, by, bw, bh, Math.min(22, ringRadius(bw, bh))), class: "guess-area fade-in" }));
      drawn.box = [bx, by, bw, bh];
      drawn.target = m.kind === "target";
      const pill = div("pill-label guess", m.label ? "around here: " + m.label : "around here");
      drawn.extra.push(pill);
      placeLabel(pill, drawn.box, by < 60 ? "below" : "above");
      t.drawn.push(drawn);
      return drawn;
    }
    if (m.source === "choice" && m.choices && (m.kind === "ring" || m.kind === "target")) {
      // Several controls carry this very name: number each, ring none as "the one".
      m.choices.forEach((c, i) => {
        const [x, y, w, h] = shotRect(shot, c);
        const box = [x - pad, y - pad, w + pad * 2, h + pad * 2];
        penDraw(svg("path", { d: rrPath(...box, ringRadius(box[2], box[3])), class: "pen thin" }), 520);
        const badge = div("num-badge", String(i + 1));
        badge.style.left = box[0] + "px";
        badge.style.top = box[1] + "px";
        els.labels.appendChild(badge);
        drawn.extra.push(badge);
        placed.push(box);
        if (!drawn.box) {
          drawn.box = box;
        }
      });
      t.drawn.push(drawn);
      return drawn;
    }
    if (m.kind === "ring" || m.kind === "target") {
      const [x, y, w, h] = shotRect(shot, m);
      const bx = x - pad, by = y - pad, bw = w + pad * 2, bh = h + pad * 2;
      const r = ringRadius(bw, bh);
      if (m.kind === "target") {
        drawn.target = true;
        const pulse = svg("path", { d: rrPath(bx, by, bw, bh, r), class: "target-pulse" });
        g.appendChild(pulse);
      }
      penDraw(svg("path", { d: rrPath(bx, by, bw, bh, r), class: "pen" }), 520);
      drawn.box = [bx, by, bw, bh];
      if (m.label || m.kind === "target") {
        const pill = div("pill-label" + (m.kind === "target" ? " click" : ""), m.label || "here");
        drawn.extra.push(pill);
        placeLabel(pill, drawn.box, by < 60 ? "below" : "above");
      }
    } else if (m.kind === "box") {
      const [x, y, w, h] = shotRect(shot, m);
      const bx = x - 4, by = y - 4, bw = w + 8, bh = h + 8;
      const r = Math.min(14, ringRadius(bw, bh));
      const wrap = svg("g", { class: "marquee" });
      wrap.appendChild(svg("path", { d: rrPath(bx, by, bw, bh, r), class: "tint" }));
      wrap.appendChild(svg("path", { d: rrPath(bx, by, bw, bh, r), class: "pen thin dash" }));
      g.appendChild(wrap);
      drawn.box = [bx, by, bw, bh];
      if (m.label) {
        const pill = div("pill-label", m.label);
        drawn.extra.push(pill);
        placeLabel(pill, drawn.box, by < 60 ? "below" : "above");
      }
    } else if (m.kind === "point") {
      const [x, y] = shotPoint(shot, m.x, m.y);
      penDraw(svg("circle", { cx: x, cy: y, r: 15, class: "pen", transform: `rotate(-90 ${x} ${y})` }), 480);
      g.appendChild(svg("circle", { cx: x, cy: y, r: 4, class: "dot fade-in" }));
      g.appendChild(svg("circle", { cx: x, cy: y, r: 15, class: "ripple" }));
      drawn.box = [x - 17, y - 17, 34, 34];
      if (m.label) {
        const pill = div("pill-label", m.label);
        drawn.extra.push(pill);
        placeLabel(pill, drawn.box, y < 60 ? "below" : "above");
      }
    } else if (m.kind === "arrow") {
      const [x1, y1] = shotPoint(shot, m.x1, m.y1);
      const [x2, y2] = shotPoint(shot, m.x2, m.y2);
      const dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy) || 1;
      const bend = Math.min(60, len * 0.18);
      const cx = (x1 + x2) / 2 - (dy / len) * bend, cy = (y1 + y2) / 2 + (dx / len) * bend;
      const p = svg("path", { d: `M${x1},${y1} Q${cx},${cy} ${x2},${y2}`, class: "pen", "marker-end": "url(#head)" });
      penDraw(p, 560);
      drawn.box = [Math.min(x1, x2), Math.min(y1, y2), Math.abs(dx), Math.abs(dy)];
      if (m.label) {
        const pill = div("pill-label", m.label);
        drawn.extra.push(pill);
        placeLabel(pill, [cx - 10, cy - 10, 20, 20], "above");
      }
    } else if (m.kind === "underline") {
      const [x, y] = shotPoint(shot, m.x, m.y);
      const [x2] = shotPoint(shot, m.x + m.w, m.y);
      penDraw(svg("path", { d: `M${x},${y + 3} Q${(x + x2) / 2},${y + 5} ${x2},${y + 2}`, class: "pen thin" }), 420);
      drawn.box = [x, y - 6, x2 - x, 12];
    } else if (m.kind === "num") {
      const [x, y] = shotPoint(shot, m.x, m.y);
      const b = div("num-badge", String(m.n));
      b.style.left = x + "px";
      b.style.top = y + "px";
      els.labels.appendChild(b);
      drawn.extra.push(b);
      drawn.box = [x - 13, y - 13, 26, 26];
      placed.push(drawn.box);
    } else if (m.kind === "note") {
      const [x, y] = shotPoint(shot, m.x, m.y);
      const n = div("note-label", m.text);
      n.style.left = clamp(x, 8, vw() - 290) + "px";
      n.style.top = clamp(y, 8, vh() - 40) + "px";
      els.labels.appendChild(n);
      drawn.extra.push(n);
      const r = n.getBoundingClientRect();
      drawn.box = [r.left, r.top, r.width, r.height];
      placed.push(drawn.box);
    } else if (m.kind === "card") {
      const c = div("card");
      c.appendChild(div("grab"));
      if (m.title) {
        const h4 = document.createElement("h4");
        h4.textContent = m.title;
        c.appendChild(h4);
      }
      const ul = document.createElement("ul");
      (m.lines || []).forEach((line, i) => {
        const li = document.createElement("li");
        li.textContent = line;
        li.style.animationDelay = 120 + i * 140 + "ms";
        ul.appendChild(li);
      });
      c.appendChild(ul);
      els.cards.appendChild(c);
      const [cx, cy] = cardSpot(t, c, m);
      c.style.left = cx + "px";
      c.style.top = cy + "px";
      drawn.extra.push(c);
      drawn.box = [cx, cy, c.offsetWidth, c.offsetHeight];
      placed.push(drawn.box);
    }
    t.drawn.push(drawn);
    return drawn;
  }

  function cardSpot(t, card, m) {
    const w = card.offsetWidth, h = card.offsetHeight;
    if (present.on) {
      // Beside the answer, on the side away from the bar.
      const b = els.bubble.getBoundingClientRect();
      const d = present.dock, gap = 12;
      if (d === "top") return [clamp(b.left, 16, vw() - w - 16), clamp(b.bottom + gap, 16, vh() - h - 16)];
      if (d === "bottom") return [clamp(b.left, 16, vw() - w - 16), clamp(b.top - gap - h, 16, vh() - h - 16)];
      if (d === "left") return [clamp(b.right + gap, 16, vw() - w - 16), clamp(b.top, 16, vh() - h - 16)];
      return [clamp(b.left - gap - w, 16, vw() - w - 16), clamp(b.top, 16, vh() - h - 16)];
    }
    if (m.x != null && m.y != null) {
      const [x, y] = shotPoint(t.shot, m.x, m.y);
      return [clamp(x, 16, vw() - w - 16), clamp(y, 16, vh() - h - 16)];
    }
    // Calm space: away from everything already drawn and from the bubble.
    const taken = t.drawn.map((d) => d.box).filter(Boolean);
    const b = els.bubble.getBoundingClientRect();
    if (b.width) taken.push([b.left, b.top, b.width, b.height]);
    const cands = [
      [cursor.x + 60, cursor.y - h / 2],
      [cursor.x - w - 60, cursor.y - h / 2],
      [vw() - w - 40, 90],
      [40, 90],
      [vw() - w - 40, vh() - h - 90],
      [40, vh() - h - 90],
      [vw() / 2 - w / 2, vh() / 2 - h / 2],
    ];
    for (const [x0, y0] of cands) {
      const r = [clamp(x0, 16, vw() - w - 16), clamp(y0, 16, vh() - h - 16), w, h];
      if (!taken.some((tk) => rectsOverlap(tk, r))) return [r[0], r[1]];
    }
    return [clamp(cands[2][0], 16, vw() - w - 16), clamp(cands[2][1], 16, vh() - h - 16)];
  }

  function clearInk(fast) {
    if (!turn) return;
    const drawn = turn.drawn;
    turn.drawn = [];
    placed.length = 0;
    for (const d of drawn) {
      d.g.classList.add("leaving");
      d.extra.forEach((e) => { e.style.transition = "opacity .3s"; e.style.opacity = "0"; });
      setTimeout(() => { d.g.remove(); d.extra.forEach((e) => e.remove()); }, fast ? 0 : 340);
    }
  }

  function clearAnswer(fast) {
    clearTimeout(clearTimer);
    if (turn && turn.abort && !turn.ended) {
      try { turn.abort.abort(); } catch (e) { /* already done */ }
    }
    hideProgress();
    clearInk(fast);
    hideBubble();
    hideGuide();
    stopFocusWatch();
    turn = null;
    els.edge.classList.remove("driving");
    if (!listening) setState("idle");
    recomputeBusy();
  }

  // ------------------------------------------------------------ guide bar
  function showGuide(text, manual) {
    els.guideText.textContent = text;
    els.guideDone.classList.toggle("hidden", !manual);
    // A step handed to the user (F24) ends the walkthrough: Done just closes it.
    els.guideDone.textContent = guide && guide.handoff ? "Done" : "Done, next";
    els.guideDoit.classList.toggle("hidden", !!manual || !(guide && guide.kind === "target" && guide.screen && !guide.noDoit && !guideOnly));
    els.guidebar.classList.remove("hidden");
    placeGuide();
    updateRegions();
  }
  function placeGuide() {
    if (els.guidebar.classList.contains("hidden")) return;
    // Bottom centre, like a status bar for the walkthrough — out of the way of
    // the target and the companion's bubble; moved up if the target is down there.
    const w = els.guidebar.offsetWidth, h = els.guidebar.offsetHeight;
    let y = vh() - h - 56;
    if (guide && guide.rect && guide.rect[1] + guide.rect[3] > y - 20) y = 72;
    els.guidebar.style.left = clamp(vw() / 2 - w / 2, 12, vw() - w - 12) + "px";
    els.guidebar.style.top = clamp(y, 12, vh() - h - 12) + "px";
  }
  function hideGuide() {
    guide = null;
    els.guidebar.classList.add("hidden");
    updateRegions();
  }

  // ------------------------------------------------------------ the plan (a checklist of the whole task)
  const plan = { steps: [], current: 0, min: false, hideTimer: 0 };
  function showPlan(steps) {
    clearTimeout(plan.hideTimer);
    plan.steps = steps || [];
    plan.current = Math.min(plan.current || 0, plan.steps.length);  // 0: the plan, not started (F107)
    renderPlan();
  }
  function renderPlan() {
    if (!plan.steps.length) { els.planbar.classList.add("hidden"); updateRegions(); return; }
    els.planList.innerHTML = plan.steps.map((s, i) => {
      const n = i + 1, cls = n < plan.current ? "done" : n === plan.current ? "now" : "";
      return `<li class="${cls}"><i>${n < plan.current ? "✓" : n}</i><span></span></li>`;
    }).join("");
    els.planList.querySelectorAll("li span").forEach((sp, i) => { sp.textContent = plan.steps[i]; });
    els.planCount.textContent = plan.current
      ? `${Math.min(plan.current, plan.steps.length)} of ${plan.steps.length}`
      : `${plan.steps.length} step${plan.steps.length === 1 ? "" : "s"}`;  // F107: not started yet
    els.planbar.classList.toggle("min", plan.min);
    els.planbar.classList.remove("hidden");
    placePlan();
    updateRegions();
  }
  function placePlan() {
    // Top-right, or top-left when the current target is up there.
    const w = els.planbar.offsetWidth || 300;
    let left = vw() - w - 18;
    if (guide && guide.rect && guide.rect[0] + guide.rect[2] > left - 10 && guide.rect[1] < 300) left = 18;
    els.planbar.style.left = left + "px";
    els.planbar.style.top = "70px";
  }
  function setPlanStep(n) {
    if (!plan.steps.length || !n) return;
    plan.current = n;
    renderPlan();
  }
  function hidePlan(after) {
    clearTimeout(plan.hideTimer);
    const go = () => { plan.steps = []; plan.current = 0; els.planbar.classList.add("hidden"); updateRegions(); };
    if (after) plan.hideTimer = setTimeout(go, after); else go();
  }
  els.planMin.addEventListener("click", (e) => { e.stopPropagation(); plan.min = !plan.min; renderPlan(); });

  // ------------------------------------------------------------ a turn
  function newTurn(mine) {
    if (confirmCard) answerConfirm("cancel");  // the last request's question: never left up over a new one
    clearAnswer(true);
    turn = {
      id: Math.random().toString(36).slice(2), mine: !!mine, shot: null, lines: new Map(), drawn: [],
      next: [], step: null, ended: false, pillsShown: false, abort: new AbortController(), speaking: false,
      said: window.OculizAnswerText.create(),  // the card's whole answer so far (answer-text.js)
    };
    return turn;
  }

  async function runTurn(body, opts) {
    // a spoken request (talk key, "Hey Oculiz", a conversation's follow-up): its cards listen for a spoken answer too
    if (body && (body.voice || body.text)) spokenTurn = !!body.voice;
    const t = newTurn(true);
    recomputeBusy();
    if (opts && opts.you) showBubble({ you: opts.you, say: phrase("thinking"), status: true });
    else showBubble({ say: opts && opts.status ? opts.status : phrase("thinking"), status: true });
    setState("thinking");
    // Out of Oculiz's own screenshot (the AI should see the screen, not us);
    // back in view as soon as the shot is taken ("shot" event).
    await captureHide(true);
    let res;
    try {
      const mode = present.on ? "present" : "companion";
      res = await post("/api/companion/turn", { monitor: monDict(), cursor: toPhys(cursor.x, cursor.y), ...body, mode,
        look: present.on || !!body.look }, t.abort.signal);
    } catch (e) {
      captureHide(false);
      if (turn === t) failTurn(t, "Oculiz isn't responding. Is the app still running?");
      return;
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, i);
          buf = buf.slice(i + 2);
          if (chunk.startsWith("data: ") && turn === t) {
            try { onEvent(t, JSON.parse(chunk.slice(6))); } catch (e) { console.warn(e); }
          }
        }
      }
    } catch (e) {
      /* aborted */
    }
    captureHide(false);
    if (turn === t && !t.ended) onEvent(t, { type: "end" });
  }

  /** Overlays are visible in the user's screenshots, except while Oculiz
   * captures the screen for the AI. */
  let capHidden = false;
  function captureHide(on) {
    if (on === capHidden) return Promise.resolve();
    capHidden = on;
    return invoke("companion_capture_hidden", { hidden: on });
  }

  function failTurn(t, message, withOpen) {
    if (t) t.failed = true;
    if (convo.on) setConvo(false); // something went wrong: don't keep listening into an error
    captureHide(false);
    showBubble({ say: message, error: true });
    if (!els.bubble.classList.contains("pinned")) sound("error");
    if (withOpen) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pill-btn primary act";
      btn.textContent = "Open Oculiz";
      btn.addEventListener("click", () => { invoke("show_main_window"); clearAnswer(); });
      els.say.appendChild(document.createElement("br"));
      els.say.appendChild(btn);
      updateRegions();
    }
    setState("idle");
    t.ended = true;
    clearTimeout(clearTimer);
    clearTimer = setTimeout(() => { if (turn === t) clearAnswer(); }, withOpen ? 12000 : 6000);
    recomputeBusy();
    if (present.on) setTimeout(() => presentListen(false), 2500);
  }

  // What Oculiz says while it works: varied, human, a little time-aware.
  const SAY = {
    listening: ["I'm all ears", "Go on, I'm listening", "Listening closely", "Talk to me", "I'm here, go ahead"],
    handsfree: ["I'm all ears, just talk", "Go ahead, I'm listening", "Say it however you like", "Listening, take your time"],
    transcribing: ["Catching every word", "Got it, one sec", "Taking that in", "Mm-hmm, noted"],
    looking: ["Taking a look", "Peeking at your screen", "Let me see what you see", "Reading your screen", "Having a look"],
    thinking: ["Mulling it over", "Connecting the dots", "On it", "Thinking it through", "Piecing it together", "Give me a sec",
      "Working on it", "Let me think"],
    morning: ["Brewing an answer", "Warming up the neurons"],
    night: ["Burning the midnight oil", "Night-owl mode on", "Quietly thinking"],
    next: ["Nice, next step", "Got it, moving on", "Perfect, one sec"],
    retry: ["One sec", "Let me check", "Hmm, let me look again"],
  };
  const lastSaid = {};
  function phrase(kind) {
    let pool = SAY[kind] || [kind];
    if (kind === "thinking") {
      const h = new Date().getHours();
      if (h >= 22 || h < 5) pool = pool.concat(SAY.night);
      else if (h >= 5 && h < 10) pool = pool.concat(SAY.morning);
    }
    let p = pool[Math.floor(Math.random() * pool.length)];
    if (pool.length > 1 && p === lastSaid[kind]) p = pool[(pool.indexOf(p) + 1) % pool.length];
    lastSaid[kind] = p;
    return p;
  }
  const STATUS = { transcribing: () => phrase("transcribing"), looking: () => phrase("looking"), thinking: () => phrase("thinking"),
                   searching: () => "Searching the web",
                   retrying: () => "Trying another way…" };  // phase 5: the only thing a retry shows
  const EYE = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';

  function onEvent(t, ev) {
    switch (ev.type) {
      case "status":
        if (STATUS[ev.state] && !t.speaking) {
          showBubble({ say: STATUS[ev.state](), status: true });
          setState("thinking");
        }
        break;
      case "screen":
        if (present.cur) present.cur.shot = ev.lib_id || "";
        break;
      case "model":
        setModelLabel(ev.label || "Oculiz AI", ev.tool, ev.model);
        break;
      case "heard":
        showBubble({ you: ev.text });
        if (present.on) present.cur = { you: ev.text, say: [], cards: [], shot: "" };
        break;
      case "shot":
        t.shot = ev;
        t.win = ev.window && ev.window.hwnd ? ev.window : null;
        captureHide(false);
        break;
      case "line":
        t.lines.set(ev.id, { text: ev.text, marks: [], started: false });
        if (present.cur && ev.text && ev.text.trim()) present.cur.say.push(ev.text.trim());
        // Show the first words straight away; the voice catches up a moment
        // later (the drawing still follows the voice).
        if (!t.speaking && !t.shownEarly && ev.text && ev.text.trim()) {
          t.shownEarly = true;
          showBubble({ say: ev.text });
        }
        break;
      case "mark": {
        if (present.cur && ev.kind === "card") present.cur.cards.push({ title: ev.title || "", lines: ev.lines || [] });
        const line = t.lines.get(ev.line);
        if (!line) break;
        line.marks.push(ev);
        if (line.started && t.shot) revealMark(t, ev, line);
        break;
      }
      case "line_start": {
        const line = t.lines.get(ev.id);
        if (!line) break;
        line.started = true;
        t.speaking = true;
        // The card holds the whole answer so far: each spoken line is added, never swapped in.
        if (line.text && line.text.trim()) showBubble({ say: window.OculizAnswerText.add(t.said, ev.id, line.text) });
        setState("speaking");
        if (line.marks.length) {
          t.drawn.forEach((d) => {
            d.g.classList.add("past");
            d.extra.forEach((e) => e.classList.add("past"));
          });
        }
        line.marks.forEach((m, i) => setTimeout(() => turn === t && revealMark(t, m, line), i * 160));
        break;
      }
      case "task":
        setTaskChip(ev);
        break;
      case "step":
        t.step = ev;
        setPlanStep(ev.n);
        break;
      case "plan":
        // F107: the backend says where the walkthrough is (0: the plan, not started); the panel agrees.
        plan.current = typeof ev.current === "number" ? ev.current : 1;
        showPlan(ev.steps);
        break;
      case "target": {
        if (!t.shot) break;
        const [x, y, w, h] = shotRect(t.shot, ev);
        const stepNo = t.step ? "Step " + t.step.n + (t.step.total ? " of " + t.step.total : "") + " · " : "";
        if (ev.source === "none") {
          // No place on screen to show: the user does the step and presses Done.
          guide = { kind: "manual", rect: null, label: ev.label, shot: t.shot };
          lastStepText = `${stepNo}${ev.label ? "Click " + ev.label : "Do this step"}`;
          break;
        }
        // Only a target known to be a real control can be clicked for the user.
        guide = { kind: "target", rect: [x - 6, y - 6, w + 12, h + 12], screen: ev.screen, screens: ev.screens,
          anchor: ev.anchor, label: ev.label, shot: t.shot, noDoit: !!ev.source && ev.source !== "control" };
        const what = ev.label || "the highlighted control";
        lastStepText = ev.source === "guess" ? `${stepNo}Look around the dashed area for ${what}`
          : ev.source === "choice" ? `${stepNo}Which ${what}? Click ${ev.choices.length > 2 ? "1, 2 or 3" : "1 or 2"}`
            : `${stepNo}Click ${what}`;
        break;
      }
      case "wait_user":
        // ev.handoff: the same step came back twice after a click; it's the user's now and the
        // walkthrough is over (F24, F26): Done and Stop just close it.
        guide = { kind: "manual", rect: null, label: ev.label, shot: t.shot, handoff: !!ev.handoff };
        lastStepText = `${t.step ? "Step " + t.step.n + " · " : ""}${ev.label || "Do this step"}`;
        break;
      case "next":
        t.next = ev.items || [];
        break;
      case "need_screen":
        t.needScreen = ev;
        break;
      case "look_now":
        // The AI needs the screen for this question: ask it again, with a screenshot.
        t.lookNow = ev.question || "";
        break;
      case "input":
        runInput(t, ev);
        break;
      case "confirm":
        if (turn === t && !t.ended) showConfirm(ev);
        break;
      case "driving": drivingEvent(ev); break;
      case "confirm_end":
        if (confirmCard && confirmCard.id === ev.id) hideConfirm();
        break;
      case "input_unsure":
        // The click wasn't confirmed: the user decides; no automatic retry. A
        // step handed over (phase 5) pauses a skill's auto-run for this step
        // only: once the user has done it, auto-run carries on.
        if (skillRun) {
          if (ev.resume_auto) skillRun.pauseOnce = true;
          else skillRun.auto = false;
        }
        // The same step again. A target that isn't on a real control can't be
        // clicked for them (F23): keep it for the user's own click, no Do it for me.
        if (doitGuide) guide = ev.status === "not_snapped" ? { ...doitGuide, noDoit: true } : doitGuide;
        break;
      case "guide_only":
        guideOnly = true;
        if (skillRun) skillRun.auto = false;
        break;
      case "guide_end":
        // The backend ended the walkthrough (F26): left idle, or replaced by a new request.
        guide = null;
        skillRun = null;
        guideOnly = false;
        hidePlan();
        break;
      case "guide_done":
        t.guideDone = true;
        guide = null;
        skillRun = null;
        guideOnly = false;
        if (plan.steps.length) { plan.current = plan.steps.length + 1; renderPlan(); hidePlan(5000); }
        break;
      case "handoff":
        toast("Working on it in the background", ev.title || "Background job", "ok");
        break;
      case "notice":
        toast(ev.message, "", "");
        break;
      case "granted_done":
        // Phase 7.2 (h): "Always allow" covered it, so no card: "Done: … · Undo".
        toast(String(ev.message || "Done"), "Undo", "ok", async () => {
          const r = await postJSON("/api/companion/undo", {});
          if (r && r.message) toast(String(r.message), "", "");
        });
        break;
      case "progress":
        if (turn === t && !t.ended) showProgress(ev);
        break;
      case "progress_end":
        if (progressCard && progressCard.id === ev.id) hideProgress();
        break;
      case "settings_link":
        // PR D1: the user's own click on a card's Connect button: open Settings now (no second click)
        if (ev.now) { invoke("show_main_window"); emitAll("oc:open-settings", { section: String(ev.section || "") }); break; }
        // Phase 8: a pack turned off, or a switch someone asked to flip: only a click in Settings changes it.
        toast(ev.section === "apps" ? "Connected apps" : "What Oculiz can do", String(ev.label || "Open Settings"), "",
              () => { invoke("show_main_window"); emitAll("oc:open-settings", { section: String(ev.section || "") }); });
        break;
      case "undo_ready":
        // The last action can be taken back: a line with Undo (the same as saying "undo that").
        toast("Undo " + String(ev.what || "that"), "Click to undo", "",
              () => runTurn({ text: "undo that" }, { you: "Undo that" }));
        break;
      case "error":
        if (ev.soft) {
          t.failed = true;
          showBubble({ say: ev.message, error: true });
          setState("idle");
        } else {
          failTurn(t, ev.message, !!ev.no_model);
        }
        break;
      case "teach":
        if (ev.on) startTeach();
        break;
      case "skill":
        skillRun = { id: ev.id, title: ev.title || "", auto: !!ev.auto };
        guideOnly = false;
        break;
      case "offer_skill":
        t.offerSkill = ev;
        break;
      case "convo_end":
        t.convoEnd = true;
        break;
      case "end":
        endTurn(t, ev);
        break;
    }
  }

  function revealMark(t, m, line) {
    if (m._drawn) return;
    m._drawn = true;
    drawMark(t, m);
    startFocusWatch();
    placeBubble();  // the card keeps off what was just drawn
    recomputeBusy();
  }

  function endTurn(t, ev) {
    if (t.ended && ev.type === "end" && t.endSeen) return;
    t.ended = true;
    t.endSeen = true;
    t.speaking = false;
    if (t.lookNow !== undefined && !present.on) {
      const q = t.lookNow;
      setTimeout(() => runTurn({ text: q, look: true }, { status: phrase("looking") }), 0);
      return;
    }
    if (present.cur) { present.log.push(present.cur); present.cur = null; }
    if (guide || t.drawn.length) startFocusWatch();
    if (present.on && !guide) setTimeout(() => presentListen(false), 450);
    // Lines that never got a voice (stopped, failed): show their marks anyway.
    t.lines.forEach((line) => { if (!line.started) line.marks.forEach((m) => revealMark(t, m, line)); });
    if (guide && guide.kind === "target") {
      showGuide(lastStepText, false);
      setState("idle");  // the ring on the control does the pointing; the orb rests while the user works
      // "Do it for me": a beat to see where it's going, then Oculiz clicks.
      if (skillRun && skillRun.auto && skillRun.pauseOnce) {
        skillRun.pauseOnce = false; // this step is the user's; the next one is auto again
      } else if (skillRun && skillRun.auto && guide.screen) {
        const g = guide;
        setTimeout(() => { if (guide === g && skillRun && skillRun.auto) els.guideDoit.click(); }, 650);
      }
    } else if (guide && guide.kind === "manual") {
      showGuide(lastStepText, true);
      setState("idle");
      if (skillRun && skillRun.auto) toast("Your turn for this step", "Do it, then press Done and I'll carry on.", "");
    } else {
      if (t.guideDone && t.offerSkill) {
        // A walkthrough that worked: keep it, and next time it's instant.
        toast("All done. Save this as a skill?", "Tap to keep it: next time I'll walk you through it instantly.", "ok", async () => {
          let r, data;
          try { r = await post("/api/skills/from-guide", { title: "" }); data = await r.json(); } catch (e) { data = null; }
          if (!r || !r.ok || !data) { toast("Couldn't save that one", (data && data.detail) || "Try teaching it instead.", "err"); return; }
          emitAll("oc:skills-changed", { id: data.id });
          toast(`Saved: ${data.title}`, `Filed under ${data.expert_name}. Say “run my ${data.title.toLowerCase()} skill” any time.`, "ok");
        });
      } else if (t.guideDone) toast("All done", "That's the whole task.", "ok");
      setState("idle");
      showPills(t);
      clearTimeout(clearTimer);
      // The answer stays where it is until closed or double-clicked.
      if (!els.bubble.classList.contains("hidden") && !els.say.classList.contains("status")) pinBubble(true);
    }
    if (!ev.guiding && !t.guideDone && !guide) hidePlan();
    if (els.say.classList.contains("status")) {
      // Nothing was said (e.g. stopped): don't leave a "Thinking…" behind.
      hideBubble();
    }
    if (t.convoEnd) setTimeout(() => { endConvo(true); if (els.say.textContent.length < 14) clearAnswer(); }, 900);
    else if (convo.on && guide) setConvo(false); // a walkthrough: the user clicks now, not talks
    else if (convo.on) convoContinue(t);
    recomputeBusy();
  }

  function showPills(t) {
    els.pills.innerHTML = "";
    if (t.needScreen) {
      const q = t.needScreen.question || "";
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pill-btn primary look";
      b.innerHTML = EYE + "<span>Look at my screen</span>";
      b.title = "Let Oculiz see your screen for this question only";
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        runTurn({ text: q, look: true }, { you: q });
      });
      els.pills.appendChild(b);
    }
    (t.next || []).forEach((text, i) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pill-btn";
      b.style.animationDelay = i * 70 + "ms";
      b.textContent = text;
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        runTurn({ text, suggested: true }, { you: text });  // the model's words: never widen a task's scope
      });
      els.pills.appendChild(b);
    });
    t.pillsShown = !!((t.next && t.next.length) || t.needScreen);
    if (t.pillsShown && els.bubble.classList.contains("hidden")) showBubble({});
    placeBubble();
    updateRegions();
  }

  // ------------------------------------------------------------ guided steps
  function continueGuide(clickPhys, seenAt) {
    if (!guide) return;
    const g = guide;
    let clicked = null;
    if (clickPhys && g.shot) {
      const [sx, sy] = physToShot(g.shot, clickPhys.x, clickPhys.y);
      const tol = 14;
      // A ring that was taken down marks an old spot: a click there is not a click on the target.
      const onTarget = !g.lost && (g.screens || (g.screen ? [g.screen] : [])).some(([x, y, w, h]) =>
        clickPhys.x >= x - tol && clickPhys.x <= x + w + tol && clickPhys.y >= y - tol && clickPhys.y <= y + h + tol);
      clicked = { x: sx, y: sy, on_target: onTarget };
      // F120: timings for the trace, numbers only. detect_ms: the click reaching the ring check here (the hop from the
      // OS hook to this window isn't in it); sent_at: when the request left, so the backend can time the next ring.
      if (typeof seenAt === "number") clicked.detect_ms = Math.round(performance.now() - seenAt);
      clicked.sent_at = Date.now();
    }
    clearInk();
    hideGuide();
    runTurn({ continue_guide: true, clicked }, { status: phrase(clicked && clicked.on_target ? "next" : "retry") });
  }

  els.guideDone.addEventListener("click", (e) => {
    e.stopPropagation();
    if (guide && guide.handoff) { endGuideLocally(); return; } // the walkthrough already ended
    continueGuide(null);
  });
  function endGuideLocally() {
    guide = null;
    skillRun = null;
    guideOnly = false;
    clearInk();
    hideGuide();
    hidePlan();
    recomputeBusy();
  }
  let doitGuide = null; // the step "Do it for me" was pressed on (restored if the click isn't confirmed)
  els.guideDoit.addEventListener("click", (e) => {
    e.stopPropagation();
    if (!guide || !guide.screen) return;
    doitGuide = guide;
    // "Do it for me": the backend decides (act()) and asks for the click with an
    // "input" event on this turn's stream; see runInput.
    els.guidebar.classList.add("hidden");
    clearInk(true);
    hideGuide();
    runTurn({ continue_guide: true, do_it: true }, { status: phrase("next") });
  });

  /** The gate asks (phase 4): show the card. Its text is set as text only
   * (confirm-card.js); the answer goes back with this card's id. */
  async function showConfirm(ev) {
    if (!window.OculizConfirm) return; // no card: the backend's timeout counts as Cancel
    hideConfirm();
    const card = window.OculizConfirm.build(document, ev, {
      confirm: () => answerConfirm("confirm"),
      cancel: () => answerConfirm("cancel"),
      answer: (a) => answerConfirm(a), // the stuck card's own choices (phase 5)
    });
    confirmCard = { id: ev.id, kind: ev.kind || "confirm", card, focus: !typeOpen, listening: false,
      choices: ev.kind === "choice" || ev.kind === "picker" ? cardChoices(ev) : [] };
    els.confirmHost.appendChild(card.el);
    els.confirmHost.classList.remove("hidden");
    updateRegions();
    if (confirmCard.focus) await invoke("companion_focus", { focus: true });
    setTimeout(() => confirmCard && confirmCard.card.confirmButton.focus(), 30);
    if (confirmCard.kind === "confirm") confirmHandsFree(ev.id);
    else if ((confirmCard.kind === "choice" || confirmCard.kind === "picker") && (spokenTurn || convo.on)
             && cardChoices(ev).length) confirmHandsFree(ev.id, cardChoices(ev));
  }
  /** A plain confirm card: once Oculiz has finished reading it out, listen for "confirm", "go ahead", "cancel" with
   * no key held. Clicking, Enter, Esc and the talk key all still work and end this listen. */
  /** A choice card's choices (answer id, label), to match a spoken answer against. */
  function cardChoices(ev) {
    return Array.isArray(ev && ev.choices) ? ev.choices.filter((c) => c && c.answer)
      .map((c) => ({ answer: String(c.answer), label: String(c.label || "") })).slice(0, 8) : [];
  }
  async function confirmHandsFree(id, choices) {
    const t0 = Date.now();
    // Only a card read out loud is waited for. Live, 20 Dec (Windows, Voice replies off): turn.speaking stays true
    // while the card waits (the turn can't end before it is answered), so every listen started 8 s late.
    while (cfg.voiceReplies && confirmCard && confirmCard.id === id && turn && turn.speaking && Date.now() - t0 < 8000) {
      await new Promise((r) => setTimeout(r, 150));
    }
    await new Promise((r) => setTimeout(r, 350));  // the room goes quiet: never hear Oculiz's own voice
    // The user, 20 Dec: "I was screaming confirm but it was never listening": one listen of 8 s, then the card only
    // took a click. It listens for as long as the card is up, a listen after another, until it is answered.
    let misses = 0;
    while (confirmCard && confirmCard.id === id && !confirmCard.listening) {
      confirmCard.card.setHint(choices ? "Listening… say which one." : "Listening… say confirm or cancel.");
      const r = await postJSON("/api/companion/confirm/hands_free", choices ? { id, choices } : { id });
      if (!confirmCard || confirmCard.id !== id) return;
      if (r.answer && !["none", "off", "skipped"].includes(r.answer)) { hideConfirm(); return; }  // answered (or stale)
      if (r.answer === "busy") { await new Promise((res) => setTimeout(res, 1000)); continue; }  // the mic is in use
      if (r.answer !== "none") break;  // switched off, this card takes no voice, or the request failed
      misses += 1;
      if (misses % 2 === 0 && !confirmCard.listening) {
        confirmCard.card.setHint(choices ? "Didn't catch that: say it again, or click one." : "Didn't catch that: say confirm, or click.");
      }
      await new Promise((r) => setTimeout(r, 250));
    }
    if (confirmCard && confirmCard.id === id && !confirmCard.listening) confirmCard.card.setHint("");
  }

  function hideConfirm() {
    if (!confirmCard) return;
    const c = confirmCard;
    confirmCard = null;
    c.card.el.remove();
    els.confirmHost.classList.add("hidden");
    if (c.listening) { stopLevel(); postJSON("/api/companion/listen/cancel", {}); }
    if (c.focus && !typeOpen && !menuFocus) invoke("companion_focus", { focus: false });
    updateRegions();
  }
  function answerConfirm(answer) {
    if (!confirmCard) return;
    const id = confirmCard.id;
    hideConfirm();
    postJSON("/api/companion/input_result", { id, answer });
  }
  /** F84: what is running, which step, and Stop. */
  function showProgress(ev) {
    if (!window.OculizConfirm) return;
    if (progressCard && progressCard.id === ev.id) { progressCard.card.update(ev); return; }
    hideProgress();
    const card = window.OculizConfirm.buildProgress(document, ev, { stop: stopProgress, label: ev.stop_label });
    progressCard = { id: ev.id, card };
    els.progressHost.appendChild(card.el);
    els.progressHost.classList.remove("hidden");
    updateRegions();
  }
  function hideProgress() {
    if (!progressCard) return;
    progressCard.card.el.remove();
    progressCard = null;
    els.progressHost.classList.add("hidden");
    updateRegions();
  }
  function stopProgress() {
    // The turn's stream stays open: its last line says what had already happened.
    if (progressCard) progressCard.card.stopping();
    postJSON("/api/companion/stop", {});
  }
  document.addEventListener("keydown", (e) => {
    if (!confirmCard || !window.OculizConfirm) return;
    const typed = typeOpen && e.target === els.typeinput;
    if (typed && e.key === "Enter" && els.typeinput.value.trim()) {
      // A new request typed while a card is up is not a yes to the card: the card is cancelled, the request goes.
      answerConfirm(window.OculizConfirm.keyAnswer("Escape", confirmCard.kind) || "cancel");
      return;
    }
    if (typed && e.key === "Enter") return;
    const a = window.OculizConfirm.keyAnswer(e.key, confirmCard.kind);
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    answerConfirm(a);
  }, true);
  /** The talk key while the card is up: a spoken yes or no for this card. */
  async function confirmListen() {
    if (!confirmCard || confirmCard.listening) return;
    if ((confirmCard.kind === "picker" || confirmCard.kind === "choice") && !confirmCard.choices.length) {
      confirmCard.card.setHint("Click one: this card takes a click only.");  // phase 8
      return;
    }
    confirmCard.listening = true;
    startLevel();
    confirmCard.card.setHint(confirmCard.kind === "stuck" ? "Listening… say done, skip or stop."
      : confirmCard.kind === "away" ? "Listening… say carry on or go back."
      : confirmCard.kind === "folder" ? "Listening… say allow, always or no."
      : confirmCard.choices.length ? "Listening… say which one." : "Listening… say yes or no.");
    const r = await postJSON("/api/companion/confirm/listen", { id: confirmCard.id });
    if (!r.ok && confirmCard) { confirmCard.listening = false; stopLevel(); }
  }
  async function confirmHeard() {
    if (!confirmCard || !confirmCard.listening) return;
    confirmCard.listening = false;
    stopLevel();
    const id = confirmCard.id;
    confirmCard.card.setHint("…");
    const choices = confirmCard.choices.length ? confirmCard.choices : undefined;
    const r = await postJSON("/api/companion/confirm/voice", choices ? { id, choices } : { id });
    if (!confirmCard || confirmCard.id !== id) return;
    if (r.answer === "again" && choices) confirmCard.card.setHint("Sorry, which one? Say it again, or click it.");
    else if (r.answer === "again") confirmCard.card.setHint(confirmCard.kind === "stuck" ? "Sorry: done, skip or stop?"
      : confirmCard.kind === "away" ? "Sorry: carry on, or go back?"
      : confirmCard.kind === "folder" ? "Sorry: allow once, always, or no?" : "Sorry, was that a yes or a no?");
    else if (r.answer === "click_only") confirmCard.card.setHint("Click one: this card takes a click only.");
    else hideConfirm(); // confirm, cancel or stale: the backend already has it
  }

  /* Oculiz's pointer, its rings and its ink go to every display (the user, 20 Dec: "the pointer never arrived on the
   * Amazon page": the turn's events reach only the overlay that started it, and a point on another display fell
   * outside that window). The overlay that gets the event draws it if the point is on its display and passes it to the
   * others, which do the same; the one it is not on hides its own pointer. The bar with its buttons stays here. */
  const DRIVING_SEEN_BY_ALL = new Set(["show", "show_off", "point", "pointer_off", "ink", "ink_off", "handoff"]);
  const insideDisplay = (lx, ly) => lx >= 0 && ly >= 0 && lx < vw() && ly < vh();
  function drawDriving(ev) {
    if (window.OculizDriving) window.OculizDriving.handle(ev, { toLocal, postJSON, updateRegions, host: els.toasts, inside: insideDisplay });
  }
  function drivingEvent(ev) {
    drawDriving(ev);
    if (ev && DRIVING_SEEN_BY_ALL.has(ev.state)) emitAll("oc:driving-visual", { from: MON.index, ev });
  }
  listen("oc:driving-visual", (p) => { if (p && p.ev && p.from !== MON.index && DRIVING_SEEN_BY_ALL.has(p.ev.state)) drawDriving(p.ev); });

  /** The backend asked for input ("Do it for me"): do it once, then report.
   * Never after Esc or Stop (the turn is gone), and never repeated here. */
  async function runInput(t, ev) {
    if (turn !== t || t.ended) return;
    let status = "ok", error = "";
    try {
      if (ev.action === "click") await invoke("companion_click", { x: Math.round(ev.x), y: Math.round(ev.y) });
      else status = "failed";
    } catch (e) {
      status = "failed";
      error = String((e && e.message) || e).slice(0, 200);
    }
    postJSON("/api/companion/input_result", { id: ev.id, status, error });
  }
  els.bubble.querySelector(".bx").addEventListener("click", (e) => { e.stopPropagation(); clearAnswer(); });
  els.bubble.addEventListener("dblclick", (e) => {
    if (e.target.closest("button")) return;
    e.stopPropagation();
    clearAnswer();
  });
  els.bubble.querySelectorAll("[data-bact]").forEach((b) => b.addEventListener("click", (e) => {
    e.stopPropagation();
    if (b.dataset.bact === "stop") { endConvo(false); return; }
    if (b.dataset.bact === "reply") { if (convo.on) endConvo(true); openTypeBox({ reply: true }); return; }
    else if (b.dataset.bact === "model") toggleModelMenu(b);
    else beginTalk({ handsFree: true, chime: true });
  }));
  els.guideStop.addEventListener("click", (e) => { e.stopPropagation(); stopEverything(); });

  function stopEverything() {
    skillRun = null;
    setConvo(false);
    hidePlan();
    postJSON("/api/companion/stop", { end_guide: true });
    if (listening) {
      postJSON(listening === "dictate" ? "/api/dictation/stop" : "/api/companion/listen/cancel", {});
      stopLevel();
      listening = "";
    }
    closeTypeBox(false);
    clearAnswer();
    setState("idle");
    recomputeBusy();
  }

  // ------------------------------------------------------------ listening
  function startLevel() {
    stopLevel();
    levelTimer = setInterval(async () => {
      try {
        const r = await fetch("/api/companion/level");
        const { level, speech } = await r.json();
        const loud = Math.min(1, level * 1.6);
        els.waveBars.forEach((bar, i) => {
          const shape = [0.4, 0.7, 0.9, 1, 0.85, 0.65, 0.4][i];
          bar.style.transform = `scaleY(${Math.max(0.17, Math.min(1, 0.17 + loud * shape * (0.7 + Math.random() * 0.6))).toFixed(2)})`;
        });
        els.orb.style.setProperty("--lvl", loud.toFixed(2));
        els.edge.style.setProperty("--lvl", loud.toFixed(2));
        if (present.on) els.presentWave.forEach((bar, i) => {
          const shape = [0.6, 1, 0.85, 0.55][i];
          bar.style.height = Math.max(4, Math.min(14, 4 + level * 20 * shape * (0.75 + Math.random() * 0.5))) + "px";
        });
        handsFreeTick(level, speech);
      } catch (e) { /* backend busy */ }
    }, 70);
  }
  function stopLevel() {
    clearInterval(levelTimer);
    levelTimer = 0;
    els.waveBars.forEach((b) => { b.style.transform = ""; });
    els.orb.style.setProperty("--lvl", "0");
  }

  /** Hands-free: stop by itself once the user has spoken and gone quiet. */
  function handsFreeTick(level, speech) {
    if (!hands || listening !== "talk") return;
    const now = performance.now();
    const loud = speech === undefined ? level > 0.2 : speech;
    if (loud) {
      hands.speech = true;
      hands.quietAt = 0;
    } else if (hands.speech) {
      hands.quietAt = hands.quietAt || now;
      if (now - hands.quietAt > 1100) { hands = null; endTalk(); return; }
    }
    if (hands.present && !hands.speech) {
      // Presenting: keep listening quietly; refresh the mic now and then.
      if (now - hands.t0 > 40000) {
        hands.t0 = now;
        postJSON("/api/companion/listen/cancel", {}).then(() =>
          listening === "talk" && postJSON("/api/companion/listen/start", { monitor: monDict(), cursor: toPhys(cursor.x, cursor.y) }));
      }
      return;
    }
    if (hands.convo && !hands.speech && now - hands.t0 > 8000) {
      // Nothing more to say: the conversation ends quietly, the answer stays.
      hands = null;
      endConvo(true);
      return;
    }
    if (!hands.speech && now - hands.t0 > 7000) {
      hands = null;
      cancelTalk();
      failTurn(newTurn(true), "I couldn't hear anything. Check your microphone isn't muted (Settings → Companion → Microphone), then try again.");
      return;
    }
    if (now - hands.t0 > 30000) { hands = null; endTalk(); }
  }

  /** "I'm listening". */
  function chime() { sound("listen"); }

  async function beginTalk(opts) {
    if (!cfg.enabled && !present.on) return;
    const presenting = !!(opts && opts.present);
    const followUp = !!(opts && opts.convo);
    // Presenting (and a conversation's follow-up) keeps the last answer on
    // screen while it listens for the next question.
    if (!presenting && !followUp) clearAnswer(true);
    listening = "talk";
    hands = opts && opts.handsFree ? { t0: performance.now(), speech: false, quietAt: 0, present: presenting, convo: followUp } : null;
    els.waveLabel.textContent = presenting ? "Presenting, I'm listening" : followUp ? "Go on, I'm listening" : phrase(hands ? "handsfree" : "listening");
    if (present.on) setChip("listening", "Presenting · I'm listening");
    setState("listening");
    if (!presenting && !followUp) hideBubble();
    if (followUp) els.bubble.classList.add("convo-listening");
    recomputeBusy();
    startLevel();
    if (opts && opts.chime) chime();
    const r = await postJSON("/api/companion/listen/start", { monitor: monDict(), cursor: toPhys(cursor.x, cursor.y) });
    if (!r.ok && listening === "talk") {
      listening = "";
      hands = null;
      stopLevel();
      const t = newTurn(true);
      failTurn(t, r.error || "Oculiz couldn't start listening.");
    }
  }
  function endTalk() {
    if (listening !== "talk") return;
    listening = "";
    hands = null;
    stopLevel();
    if (present.on) setChip("busy", "Presenting · thinking");
    if (!present.on && cfg.conversation !== false) setConvo(true);
    runTurn({ voice: true, look: present.on });
  }
  function cancelTalk(keepAnswer) {
    if (listening !== "talk") return;
    listening = "";
    hands = null;
    stopLevel();
    els.bubble.classList.remove("convo-listening");
    postJSON("/api/companion/listen/cancel", {});
    if (!keepAnswer) clearAnswer();
  }

  // ------------------------------------------------------------ conversation mode
  function setConvo(on) {
    convo.on = !!on;
    if (!on) convo.quietRounds = 0;
    els.bubble.querySelector(".bstop")?.classList.toggle("hidden", !convo.on);
    document.body.classList.toggle("conversing", convo.on);
    updateRegions();
  }
  /** End the back-and-forth. `quiet`: the user just stopped talking (keep the answer up). */
  function endConvo(quiet) {
    const was = convo.on;
    setConvo(false);
    if (listening === "talk") cancelTalk(true);
    els.bubble.classList.remove("convo-listening");
    if (was && !els.bubble.classList.contains("hidden") && !els.say.classList.contains("status")) pinBubble(true);
    setState("idle");
    recomputeBusy();
  }
  /** After a spoken answer: listen for the next thing. */
  function convoContinue(t) {
    if (!convo.on || present.on || typeOpen || listening || guide || teach.on) return;
    if (t && (t.failed || t.convoEnd)) { endConvo(true); return; }
    setTimeout(() => {
      if (!convo.on || listening || typeOpen || guide || (turn && !turn.ended)) return;
      beginTalk({ handsFree: true, chime: true, convo: true });
    }, 380);
  }

  // ------------------------------------------------------------ the floating orb
  function orbHome() {
    const p = cfg.orb.position;
    if (p && Number.isFinite(p.fx) && Number.isFinite(p.fy)) {
      return p.display === MON.index ? [p.fx * vw(), p.fy * vh()] : null;
    }
    return MON.primary ? [vw() - 46, vh() * 0.62] : null;
  }
  function placeOrb() {
    const home = cfg.enabled && cfg.orb.enabled && !present.on ? orbHome() : null;
    orb.shown = !!home;
    els.orb.classList.toggle("hidden", !home);
    if (!home) {
      setOrbOpen(false);
      updateRegions();
      return;
    }
    if (!orb.drag) {
      orb.x = clamp(home[0], 30, vw() - 30);
      orb.y = clamp(home[1], 30, vh() - 30);
    }
    els.orb.style.transform = `translate3d(${orb.x.toFixed(1)}px, ${orb.y.toFixed(1)}px, 0)`;
    els.orb.dataset.side = orb.x > vw() / 2 ? "left" : "right";
    updateOrbIdle();
    if (bubbleAnchor === "orb") placeBubble();
    showVoice();
    updateRegions();
  }
  function setOrbOpen(open, quiet) {
    open = !!open && orb.shown && !orb.drag;
    clearTimeout(orb.closeTimer);
    orb.closeTimer = 0;
    if (open === orb.open) return;
    orb.open = open;
    els.orb.dataset.open = open ? "1" : "0";
    if (open || !quiet) sound(open ? "open" : "close");
    updateOrbIdle();
    // Regions after the menu has finished growing, so its full size is clickable.
    updateRegions();
    setTimeout(updateRegions, 420);
    recomputeBusy();
  }
  function overOrb(margin) {
    const hit = (el) => {
      const r = el.getBoundingClientRect();
      return r.width && cursor.x >= r.left - margin && cursor.x <= r.right + margin && cursor.y >= r.top - margin && cursor.y <= r.bottom + margin;
    };
    return hit(els.orbCore) || (orb.open && hit(els.orbMenu));
  }
  /** The orb is perfectly still while idle (no animation, so the overlay
   * never repaints); it comes alive when hovered, opened or busy. */
  function updateOrbIdle() {
    const live = orb.open || orb.drag || orbNear || mood !== "idle";
    els.orb.classList.toggle("idle", !live);
  }
  /** Near the pointer the orb leans to it, and the light on its glass turns the same way. */
  function leanOrb(x, y) {
    if (CALM.matches) return;
    els.orbCore.style.setProperty("--lx", `${x.toFixed(1)}px`);
    els.orbCore.style.setProperty("--ly", `${y.toFixed(1)}px`);
  }
  function orbHover() {
    const near = orb.shown && Math.hypot(cursor.x - orb.x, cursor.y - orb.y) < 70;
    if (near !== orbNear) { orbNear = near; updateOrbIdle(); if (!near) leanOrb(0, 0); }
    if (near && !orb.drag) leanOrb((cursor.x - orb.x) * 0.1, (cursor.y - orb.y) * 0.1);
    if (!orb.shown || orb.drag || listening || cfg.orb.open_on !== "hover") return;
    if (Math.hypot(cursor.x - orb.x, cursor.y - orb.y) < 30) {
      setOrbOpen(true);
    } else if (orb.open && !orb.closeTimer && !overOrb(14)) {
      orb.closeTimer = setTimeout(() => {
        orb.closeTimer = 0;
        if (!overOrb(14)) setOrbOpen(false);
      }, 450);
    }
  }
  function orbAction(act) {
    clog("orb action " + act);
    setOrbOpen(false, true);  // the button's own click is the sound
    if (act === "talk") {
      if (listening === "talk") endTalk();
      else beginTalk({ handsFree: true });
    } else if (act === "type") {
      openTypeBox();
    } else if (act === "app") {
      invoke("show_main_window");
    } else if (act === "model") {
      toggleModelMenu(els.orbCore);
    } else if (act === "teach") {
      startTeach();
    }
  }
  els.orbMenu.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-act]");
    if (b) {
      e.stopPropagation();
      orbAction(b.dataset.act);
    }
  });
  els.orbCore.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    orb.drag = { sx: e.clientX, sy: e.clientY, ox: orb.x, oy: orb.y, moved: false };
    updateOrbIdle();
    try { els.orbCore.setPointerCapture(e.pointerId); } catch (err) { /* fine */ }
    updateRegions();
  });
  /* Dragging across displays. Each display has its own overlay, so while the
   * pointer is over another display this overlay hides its orb and tells the
   * others where the pointer is (physical px); the overlay under it draws the
   * orb there, and on release that overlay becomes the orb's home. This page
   * keeps the pointer captured, so it still gets the release. */
  const emitAll = (name, payload) => {
    try { return T ? T.event.emit(name, payload) : null; } catch (e) { return null; }
  };
  const insideMe = (lx, ly) => lx >= 0 && ly >= 0 && lx < vw() && ly < vh();
  els.orbCore.addEventListener("pointermove", (e) => {
    const d = orb.drag;
    if (!d) return;
    const dx = e.clientX - d.sx, dy = e.clientY - d.sy;
    if (!d.moved && Math.hypot(dx, dy) < 5) return;
    if (!d.moved) {
      d.moved = true;
      setOrbOpen(false);
      leanOrb(0, 0);
      els.orb.classList.add("dragging");
    }
    const tx = d.ox + dx, ty = d.oy + dy;
    if (insideMe(e.clientX, e.clientY)) {
      if (d.away) {
        d.away = false;
        els.orb.style.visibility = "";
        emitAll("oc:orb-ghost", { from: MON.index, hide: true });
      }
      orb.x = clamp(tx, 28, vw() - 28);
      orb.y = clamp(ty, 28, vh() - 28);
      els.orb.style.transform = `translate3d(${orb.x.toFixed(1)}px, ${orb.y.toFixed(1)}px, 0)`;
    } else {
      // Over another display: hand the drawing over to that display's overlay.
      d.away = true;
      els.orb.style.visibility = "hidden";
      const [px, py] = toPhys(e.clientX, e.clientY);
      emitAll("oc:orb-ghost", { from: MON.index, x: px, y: py });
    }
  });
  function endOrbDrag(cancelled, e) {
    const d = orb.drag;
    if (!d) return;
    orb.drag = null;
    updateOrbIdle();
    els.orb.classList.remove("dragging");
    if (d.moved && d.away && e) {
      // Dropped on another display: that overlay takes the orb.
      const [px, py] = toPhys(e.clientX, e.clientY);
      emitAll("oc:orb-drop", { from: MON.index, x: px, y: py });
      // If nobody took it (dropped in a gap between displays), it comes back here.
      setTimeout(() => loadConfig().then(() => { els.orb.style.visibility = ""; }), 900);
    } else if (d.moved) {
      els.orb.style.visibility = "";
      cfg.orb.position = { display: MON.index, fx: orb.x / vw(), fy: orb.y / vh() };
      postJSON("/api/companion/orb/position", cfg.orb.position);
      emitAll("oc:orb-moved", cfg.orb.position);
      placeOrb();
    } else if (!cancelled) {
      // A click: stop listening if we are; otherwise talk (hover mode) or open the menu (click mode).
      if (listening === "talk") endTalk();
      else if (cfg.orb.open_on === "click") setOrbOpen(!orb.open);
      else orbAction("talk");
    }
    updateRegions();
  }
  els.orbCore.addEventListener("pointerup", (e) => endOrbDrag(false, e));
  els.orbCore.addEventListener("pointercancel", (e) => endOrbDrag(true, e));
  els.orbCore.addEventListener("lostpointercapture", (e) => endOrbDrag(true, e));

  // The other side of a cross-display drag.
  const ghost = { on: false };
  listen("oc:orb-ghost", (p) => {
    if (+p.from === MON.index || orb.drag) return;
    const [lx, ly] = p.hide ? [-1, -1] : toLocal(p.x, p.y);
    if (!p.hide && insideMe(lx, ly)) {
      if (!ghost.on) {
        ghost.on = true;
        orb.shown = true;
        els.orb.classList.remove("hidden");
        els.orb.classList.add("dragging");
        els.orb.style.visibility = "";
        setOrbOpen(false);
      }
      orb.x = clamp(lx, 28, vw() - 28);
      orb.y = clamp(ly, 28, vh() - 28);
      els.orb.style.transform = `translate3d(${orb.x.toFixed(1)}px, ${orb.y.toFixed(1)}px, 0)`;
      els.orb.dataset.side = orb.x > vw() / 2 ? "left" : "right";
    } else if (ghost.on) {
      ghost.on = false;
      els.orb.classList.remove("dragging");
      placeOrb(); // back to whatever this display normally shows (usually nothing)
    }
  });
  listen("oc:orb-drop", (p) => {
    if (+p.from === MON.index) return;
    const [lx, ly] = toLocal(p.x, p.y);
    const wasGhost = ghost.on;
    ghost.on = false;
    els.orb.classList.remove("dragging");
    if (!insideMe(lx, ly)) {
      if (wasGhost) placeOrb();
      return;
    }
    cfg.orb.position = { display: MON.index, fx: clamp(lx, 28, vw() - 28) / vw(), fy: clamp(ly, 28, vh() - 28) / vh() };
    placeOrb();
    // Tell the other overlays directly: they must let go of the orb even if the
    // position can't be saved right now, or two orbs stay on screen.
    emitAll("oc:orb-moved", cfg.orb.position);
    postJSON("/api/companion/orb/position", cfg.orb.position).then(() => emitAll("oc:settings", {}));
  });
  listen("oc:orb-moved", (p) => {
    cfg.orb.position = { display: +p.display, fx: +p.fx, fy: +p.fy };
    if (!orb.drag) placeOrb();
  });

  // ------------------------------------------------------------ "Hey Oculiz"
  function onWake(ev) {
    const [lx, ly] = toLocal(ev.x, ev.y);
    // Only the display the pointer is on answers.
    if (!(lx >= 0 && ly >= 0 && lx < vw() && ly < vh()) || !cfg.enabled || typeOpen) return;
    cursor.x = lx;
    cursor.y = ly;
    if (listening) return;
    if (ev.command) runTurn({ text: ev.command }, { you: ev.command });
    else beginTalk({ handsFree: true, chime: true });
  }
  // E8, live talk: the "Live" chip (Mute, Stop) while the mic streams, and the conversation's captions. A do_task
  // arrives as an ordinary "wake" with its command (onWake runs it as a normal request). Text set as text only.
  let liveChip = null;
  function onLive(ev) {
    const [lx, ly] = toLocal(ev.x || 0, ev.y || 0);
    const here = lx >= 0 && ly >= 0 && lx < vw() && ly < vh();
    if (ev.type === "live_caption") {
      if (here && ev.text) showBubble(ev.who === "you" ? { you: ev.text } : { say: ev.text });
      return;
    }
    if (!ev.on) {
      if (liveChip && liveChip.parentNode) liveChip.parentNode.removeChild(liveChip);
      liveChip = null;
      updateRegions();
      if (here && ev.line) showBubble({ say: ev.line });
      return;
    }
    if (liveChip || !here) return;
    liveChip = document.createElement("div");
    liveChip.className = "toast live-chip";
    liveChip.setAttribute("role", "status");
    const dot = document.createElement("span");
    dot.className = "live-dot";
    const label = document.createElement("span");
    label.textContent = "Live";
    const mute = document.createElement("button");
    mute.type = "button";
    mute.className = "db-btn";
    mute.textContent = "Mute";
    let muted = false;
    mute.addEventListener("click", (e) => {
      e.stopPropagation();
      muted = !muted;
      mute.textContent = muted ? "Unmute" : "Mute";
      postJSON("/api/companion/engine/talk/mute", { on: muted });
    });
    const stop = document.createElement("button");
    stop.type = "button";
    stop.className = "db-btn db-stop";
    stop.textContent = "Stop";
    stop.addEventListener("click", (e) => { e.stopPropagation(); postJSON("/api/companion/engine/talk/stop", {}); });
    liveChip.append(dot, label, mute, stop);
    els.toasts.appendChild(liveChip);
    updateRegions();
  }
  (function connectWake() {
    let es;
    try { es = new EventSource("/api/companion/wake/stream"); } catch (e) { return; }
    es.onmessage = (m) => {
      try {
        const ev = JSON.parse(m.data);
        if (ev.type === "wake") onWake(ev);
        else if (ev.type === "live_state" || ev.type === "live_caption") onLive(ev);
      } catch (e) { /* ignore */ }
    };
    es.onerror = () => { es.close(); setTimeout(connectWake, 5000); };
  })();

  async function beginDictation() {
    if (!cfg.enabled) return;
    clearAnswer(true);
    listening = "dictate";
    els.waveLabel.textContent = "Dictating";
    setState("dictating");
    hideBubble();
    recomputeBusy();
    startLevel();
    const r = await postJSON("/api/dictation/start", {});
    if (!r.ok && listening === "dictate") {
      listening = "";
      stopLevel();
      const t = newTurn(true);
      failTurn(t, r.error || "Couldn't start the microphone.");
    }
  }
  async function endDictation(cancel) {
    if (listening !== "dictate") return;
    listening = "";
    stopLevel();
    setState("thinking");
    showBubble({ say: "Typing", status: true });
    const r = await postJSON("/api/dictation/stop", {});
    if (cancel) {
      clearAnswer();
      return;
    }
    const text = (r && r.text) || "";
    if (text) {
      await invoke("paste_text", { text });
      showBubble({ say: "Typed  ✓" });
    } else {
      showBubble({ say: "I didn't catch that.", error: true });
    }
    setState("idle");
    clearTimeout(clearTimer);
    clearTimer = setTimeout(() => { if (!turn && !listening) hideBubble(); recomputeBusy(); }, 1400);
    recomputeBusy();
  }

  // ------------------------------------------------------------ only on the window it's about
  const BROWSERS = /^(chrome|msedge|firefox|brave|opera|vivaldi|arc|iexplore|launcher)\.exe$/i;
  const cleanTitle = (s) => String(s || "").replace(/^\(\d+\+?\)\s*/, "").trim();
  let focusTimer = 0;
  function watchedWindow() { return turn && turn.win ? turn.win : null; }
  // Phase 6 (d): 3 s in another window mid-walkthrough: ask once per step
  // whether to carry on from there or go back (the backend checks it's
  // really another app). Oculiz never switches apps itself.
  const AWAY_ASK_MS = 3000;
  let awayTimer = 0;
  let awayAskedFor = "";
  function awayStepKey() { return guide ? `${guide.n || plan.current || 0}:${(guide.home || guide.screen || []).join(",")}` : ""; }
  function setAway(on) {
    if (on === away) return;
    away = on;
    clearTimeout(awayTimer);
    if (on && guide && awayAskedFor !== awayStepKey()) {
      awayTimer = setTimeout(() => {
        if (!away || !guide || turn && !turn.ended) return;
        awayAskedFor = awayStepKey();
        runTurn({ continue_guide: true, away: true }, { status: phrase("looking") });
      }, AWAY_ASK_MS);
    }
    document.body.classList.toggle("away", on);
    updateRegions();
  }
  async function focusTick() {
    const w = watchedWindow();
    if (!w || !(turn.drawn.length || guide)) { stopFocusWatch(); return; }
    try {
      const f = await (await fetch("/api/companion/focus")).json();
      if (f.own || !f.hwnd || watchedWindow() !== w) return; // Oculiz itself, or a new answer meanwhile
      const elsewhere = f.hwnd !== w.hwnd || (BROWSERS.test(w.process || "") && cleanTitle(f.title) !== cleanTitle(w.title));
      setAway(elsewhere);
      if (!elsewhere) await followTarget();
    } catch (e) { /* backend busy */ }
  }
  // The window can move and the page can scroll without the wheel (keyboard, scroll bar, a page that finishes
  // loading): the ring goes with its target, or comes down when the target is no longer where it can be found.
  let following = false;
  async function followTarget() {
    const g = guide;
    if (following || !g || g.kind !== "target" || !g.anchor || !turn || !turn.ended) return;
    following = true;
    try {
      const a = await (await post("/api/companion/anchor", g.anchor)).json();
      if (guide !== g || !g.anchor) return; // answered about a step that's over
      if (a.state === "moved") {
        const old = g.home || (g.home = g.anchor.screen);
        const [ox, oy] = toLocal(old[0], old[1]);
        const [nx, ny] = toLocal(a.screen[0], a.screen[1]);
        const [px, py] = toLocal(g.anchor.screen[0], g.anchor.screen[1]);
        g.anchor = { ...g.anchor, screen: a.screen, window: a.window || g.anchor.window };
        if (g.screen) g.screen = a.screen;
        g.rect = [g.rect[0] + nx - px, g.rect[1] + ny - py, g.rect[2], g.rect[3]];
        g.shift = [nx - ox, ny - oy];
        g.misses = 0;
        showTargetInk(g, true);
        updateRegions();
      } else if (a.state === "gone") {
        g.misses = (g.misses || 0) + 1; // twice, so a hover effect or an animation doesn't blink the ring
        if (g.misses === 2) {
          showTargetInk(g, false);
          els.guideText.textContent = "It moved out of sight. Scroll back to it and I'll ring it again.";
        }
      } else if (a.state === "there") {
        if (g.misses >= 2) showTargetInk(g, true);
        g.misses = 0;
      }
    } finally {
      following = false;
    }
  }
  function showTargetInk(g, on) {
    const wasLost = g.lost;
    g.lost = !on;
    const [dx, dy] = g.shift || [0, 0];
    for (const d of turn.drawn.filter((x) => x.target)) {
      for (const el of [d.g, ...d.extra]) {
        el.style.display = on ? "" : "none";
        el.style.translate = `${dx}px ${dy}px`;
      }
    }
    if (on && wasLost) els.guideText.textContent = lastStepText;
  }
  function startFocusWatch() {
    if (!focusTimer && watchedWindow()) focusTimer = setInterval(focusTick, 400);
  }
  function stopFocusWatch() {
    clearInterval(focusTimer);
    focusTimer = 0;
    setAway(false);
  }

  // ------------------------------------------------------------ presenting
  // The app's screen button: Oculiz steps aside, and the companion listens
  // hands-free, looks at the screen for every question and points as it
  // answers, until "Stop presenting". The exchange goes back into the chat.
  function presentIsMine() { return MON.primary; }
  function setChip(state, text) {
    els.presentChip.dataset.state = state;
    els.presentText.textContent = text.replace(/^Presenting · /, "");
  }

  // ------------------------------------------------------------ the Present bar's place on screen
  /** Where a box of size w x h goes next to the bar, on the side away from the screen edge. */
  function presentSpot(w, h, gap) {
    const c = els.presentChip.getBoundingClientRect(), d = present.dock;
    let x, y;
    if (d === "bottom") { x = vw() / 2 - w / 2; y = c.top - gap - h; }
    else if (d === "left") { x = c.right + gap; y = c.top + c.height / 2 - h / 2; }
    else if (d === "right") { x = c.left - gap - w; y = c.top + c.height / 2 - h / 2; }
    else { x = vw() / 2 - w / 2; y = c.bottom + gap; }
    return [clamp(x, 12, vw() - w - 12), clamp(y, 12, vh() - h - 12)];
  }
  function nearestDock(x, y) {
    const d = { top: y, bottom: vh() - y, left: x * 0.75, right: (vw() - x) * 0.75 };
    return Object.keys(d).reduce((a, b) => (d[b] < d[a] ? b : a));
  }
  function showDockGhost(dock) {
    const g = els.dockGhost, W = vw(), H = vh();
    const r = { top: [W / 2 - 330, 6, 660, 58], bottom: [W / 2 - 330, H - 64, 660, 58], left: [6, H / 2 - 150, 126, 300], right: [W - 132, H / 2 - 150, 126, 300] }[dock];
    g.style.left = r[0] + "px"; g.style.top = r[1] + "px"; g.style.width = r[2] + "px"; g.style.height = r[3] + "px";
    g.classList.remove("hidden");
  }
  els.presentChip.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || e.target.closest("button")) return;
    e.preventDefault();
    const r = els.presentChip.getBoundingClientRect();
    present.drag = { dx: e.clientX - r.left, dy: e.clientY - r.top, moved: false, sx: e.clientX, sy: e.clientY };
    try { els.presentChip.setPointerCapture(e.pointerId); } catch (err) { /* fine */ }
    hideModelMenu();
    updateRegions();
  });
  els.presentChip.addEventListener("pointermove", (e) => {
    const d = present.drag;
    if (!d) return;
    if (!d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 5) return;
    d.moved = true;
    const chip = els.presentChip;
    chip.classList.add("dragging");
    chip.style.left = clamp(e.clientX - d.dx, 4, vw() - chip.offsetWidth - 4) + "px";
    chip.style.top = clamp(e.clientY - d.dy, 4, vh() - chip.offsetHeight - 4) + "px";
    chip.style.right = "auto";
    chip.style.bottom = "auto";
    showDockGhost(nearestDock(e.clientX, e.clientY));
  });
  function endPresentDrag(e) {
    const d = present.drag;
    if (!d) return;
    present.drag = null;
    const chip = els.presentChip;
    chip.classList.remove("dragging");
    ["left", "top", "right", "bottom"].forEach((k) => { chip.style[k] = ""; });
    els.dockGhost.classList.add("hidden");
    if (d.moved && e) {
      present.dock = nearestDock(e.clientX, e.clientY);
      chip.dataset.dock = present.dock;
      try { localStorage.setItem("oc_present_dock", present.dock); } catch (err) { /* storage off */ }
      placeBubble();
      if (turn) turn.drawn.forEach((dr) => {
        dr.extra.forEach((el) => {
          if (!el.classList.contains("card")) return;
          const [cx, cy] = cardSpot(turn, el, {});
          el.style.left = cx + "px";
          el.style.top = cy + "px";
        });
      });
    }
    updateRegions();
  }
  els.presentChip.addEventListener("pointerup", (e) => endPresentDrag(e));
  els.presentChip.addEventListener("pointercancel", () => endPresentDrag(null));
  els.presentChip.addEventListener("lostpointercapture", () => endPresentDrag(null));

  // ------------------------------------------------------------ model picker (companion and Present)
  function currentMode() { return present.on ? "present" : "companion"; }
  // Logos for the label and the menu: the Oculiz models come from the catalog,
  // the user's own AIs from this map.
  const OWN_LOGO = { claude: "claude-color.svg", gpt4o: "openai.svg", gemini: "gemini-color.svg", grok: "grok.svg", groq: "groq.svg",
    openrouter: "openrouter.svg", ollama: "ollama.svg", perplexity: "perplexity-color.svg" };
  const LEVEL_N = { lite: 1, fast: 2, balanced: 3, strong: 4, strongest: 5 };
  let modelCat = null;
  const loadCatalog = () => modelCat || (modelCat = fetch("/api/models/catalog").then((r) => r.json())
    .then((c) => {
      // Warm the logos so the menu never opens with blank spaces.
      [...new Set((c.models || []).map((m) => m.logo).filter(Boolean).concat(Object.values(OWN_LOGO)))].forEach((f) => { const i = new Image(); i.src = "assets/ai/" + f; });
      return Object.fromEntries((c.models || []).map((m) => [m.key, m]));
    }).catch(() => { modelCat = null; return {}; }));
  loadCatalog();
  const escH = (v) => String(v == null ? "" : v).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const logoHtml = (file, mark) => file ? `<img class="mlg" src="assets/ai/${escH(file)}" alt="" />`
    : mark ? `<span class="mlg mmark">${escH(mark)}</span>` : `<img class="mlg ring oc-ring" src="assets/logo-ring-t.png" alt="" />`;
  async function logoFor(tool, model) {
    if (tool === "oculiz_ai") {
      const m = (await loadCatalog())[model];
      return m ? logoHtml(m.logo, m.logo ? "" : m.maker.slice(0, 3).toUpperCase()) : logoHtml("");
    }
    return tool && OWN_LOGO[tool] ? logoHtml(OWN_LOGO[tool]) : logoHtml("");
  }
  let labelSeq = 0;
  // F74: a v1 build (Oculiz AI only) shows no model picker and no model names on the card:
  // the label is "Oculiz AI". v1 until /api/edition says this build has own keys.
  let v1Build = true;
  function applyEdition() {
    document.querySelectorAll('[data-bact="model"], [data-pact="model"]').forEach((b) => b.classList.toggle("hidden", v1Build));
    if (v1Build) { hideModelMenu(); document.querySelectorAll(".mname").forEach((el) => { el.textContent = "Oculiz AI"; }); }
  }
  async function loadEdition() {
    try { v1Build = !(await (await fetch("/api/edition")).json()).own_keys; } catch (e) { v1Build = true; }
    applyEdition();
  }
  // F106: the task chip on the answer card: this task's title; "New task" when the resolver starts one; "Back to"
  // when it went back to an earlier task. Text only (textContent), never HTML.
  function setTaskChip(ev) {
    const chip = document.querySelector("#bubble .taskchip");
    if (!chip) return;
    const title = String(ev.title || "").trim();
    const label = ev.new ? "New task" : ev.back ? "Back to" : "";
    if (ev.new || (!label && !title)) { chip.classList.add("hidden"); return; }  // a new task's title is the question, right below
    chip.querySelector(".tlabel").textContent = label;
    chip.querySelector(".ttitle").textContent = ev.new && title ? "· " + title : title;
    chip.classList.toggle("new", !!ev.new);
    chip.classList.remove("hidden");
  }

  async function setModelLabel(text, tool, model) {
    if (v1Build) { text = "Oculiz AI"; tool = ""; model = ""; }
    const seq = ++labelSeq;
    document.querySelectorAll(".mname").forEach((el) => { el.textContent = text; });
    const logo = await logoFor(tool, model);
    if (seq !== labelSeq) return; // a newer label won
    document.querySelectorAll(".mname").forEach((el) => {
      let slot = el.previousElementSibling;
      if (!slot || !slot.classList.contains("mlslot")) { slot = document.createElement("span"); slot.className = "mlslot"; el.before(slot); }
      slot.innerHTML = logo;
    });
  }
  async function refreshModelLabel() {
    try {
      const r = await (await fetch("/api/companion/models?mode=" + currentMode())).json();
      setModelLabel(r.choice === "best" ? r.label + " (best)" : r.label, r.choice === "auto" ? "" : r.tool, r.model);
    } catch (e) { /* backend busy */ }
  }
  let menuFocus = false;
  function hideModelMenu() {
    document.body.classList.remove("menu-open");
    els.modelMenu.classList.add("hidden");
    els.modelMenu.innerHTML = "";
    if (menuFocus && !typeOpen) invoke("companion_focus", { focus: false });
    menuFocus = false;
    updateRegions();
  }
  async function toggleModelMenu(anchor) {
    if (v1Build) return; // F74: no model picker in v1
    if (!els.modelMenu.classList.contains("hidden")) { hideModelMenu(); return; }
    let data;
    try { data = await (await fetch("/api/companion/models?mode=" + currentMode())).json(); } catch (e) { return; }
    const m = els.modelMenu;
    m.innerHTML = '<div class="mhead"><b>Choose your AI</b><span>Every answer shows who replied</span></div><div class="msearch"><input type="text" placeholder="Search: code, fast, sees screens…" spellcheck="false" aria-label="Search AIs" /></div><div class="mlist" role="group"></div>';
    const list = m.querySelector(".mlist"), search = m.querySelector("input");
    let lastGroup = "";
    data.choices.forEach((c) => {
      const group = c.id === "auto" ? "" : c.group === "yours" ? "Your connected AIs · no credits" : "Oculiz models · all plans";
      if (group && group !== lastGroup) {
        const g = document.createElement("div");
        g.className = "mgroup";
        g.textContent = group;
        list.appendChild(g);
        lastGroup = group;
      }
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("role", "menuitemradio");
      b.setAttribute("aria-checked", String(c.id === data.choice));
      if (c.id === data.choice) b.classList.add("on");
      if (c.level === "lite") b.classList.add("weak");
      const off = c.available === false;
      if (off) { b.classList.add("off"); b.setAttribute("aria-disabled", "true"); }
      const own = c.group === "yours";
      const logo = c.id === "auto" ? logoHtml("") : own ? logoHtml(OWN_LOGO[c.id] || "", "AI") : logoHtml(c.logo, c.logo ? "" : (c.maker || "").slice(0, 3).toUpperCase());
      const meter = c.level ? `<span class="mmeter">${[1, 2, 3, 4, 5].map((i) => `<i class="${i <= (LEVEL_N[c.level] || 0) ? "on" : ""}"></i>`).join("")}</span>` : "";
      const tags = (c.tags || []).slice(0, 3).map((t) => `<em class="mtag ${t === "Recommended" ? "rec" : ""}">${escH(t)}</em>`).join("");
      b.innerHTML = `${logo}<span class="mmain"><span class="mtop"><b>${escH(c.label)}</b>${c.maker ? `<span class="mmaker">${escH(c.maker)}</span>` : ""}${meter}${c.credits ? `<em class="mcr" title="Credits per answer">${c.credits}×</em>` : ""}</span>`
        + (c.hint ? `<small>${escH(c.hint)}</small>` : "")
        + (tags ? `<span class="mtags">${tags}</span>` : "")
        + (c.note ? `<small class="mnote ${c.level === "lite" ? "warn" : ""}">${escH(c.note)}</small>` : "")
        + (off ? `<small class="moff">${c.why === "off" ? "Not switched on yet" : "Resting until tomorrow: today's allowance is used up"}</small>` : "")
        + `</span><span class="tick">${c.id === data.choice ? "✓" : ""}</span>`;
      b.addEventListener("click", async (e) => {
        e.stopPropagation();
        if (off) return;
        hideModelMenu();
        const r = await postJSON("/api/companion/model", { mode: currentMode(), choice: c.id });
        if (r && r.label) setModelLabel(r.choice === "best" ? r.label + " (best)" : r.label, r.choice === "auto" ? "" : r.tool, r.model);
        toast(`Now answering with ${r && r.label ? r.label : c.label}`, c.level === "lite" ? "A light model: quick, but keep it to simple questions." : "", "ok");
      });
      b.dataset.q = (c.label + " " + c.id + " " + (c.maker || "") + " " + (c.tags || []).join(" ") + " " + (c.hint || "")).toLowerCase();
      list.appendChild(b);
    });
    const none = document.createElement("div");
    none.className = "mnone hidden";
    none.textContent = "No model matches.";
    list.appendChild(none);
    search.addEventListener("input", () => {
      const q = search.value.trim().toLowerCase();
      let shown = 0;
      list.querySelectorAll("button").forEach((b) => { const on = !q || b.dataset.q.includes(q); b.hidden = !on; shown += on ? 1 : 0; });
      list.querySelectorAll(".mgroup").forEach((g) => { g.hidden = !!q; });
      none.classList.toggle("hidden", shown > 0);
    });
    search.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); hideModelMenu(); }
      else if (e.key === "Enter") { const first = [...list.querySelectorAll("button")].find((b) => !b.hidden && !b.classList.contains("off")); if (first) first.click(); }
    });
    const hint = document.createElement("div");
    hint.className = "mhint";
    hint.textContent = "Auto is the default. Or just say “switch to Claude”.";
    m.appendChild(hint);
    m.classList.remove("hidden");
    const a = anchor.getBoundingClientRect(), w = m.offsetWidth, h = m.offsetHeight;
    const side = present.on && anchor.closest("#presentChip") ? present.dock : "";
    if (side === "left" || side === "right") {
      m.style.left = (side === "left" ? a.right + 10 : a.left - 10 - w) + "px";
      m.style.top = clamp(a.top + a.height / 2 - h / 2, 8, vh() - h - 8) + "px";
    } else {
      const below = side === "bottom" ? false : a.bottom + 8 + h < vh() - 8;
      m.style.left = clamp(a.right - w, 8, vw() - w - 8) + "px";
      m.style.top = (below ? a.bottom + 8 : a.top - 8 - h) + "px";
    }
    // Follow-up suggestions step aside while the menu is open (they come back when it closes).
    const mr = m.getBoundingClientRect(), pr = els.pills.getBoundingClientRect();
    const overlaps = pr.width && !(mr.right < pr.left || mr.left > pr.right || mr.bottom < pr.top || mr.top > pr.bottom);
    document.body.classList.toggle("menu-open", overlaps);
    updateRegions();
    // The search box needs the keyboard: let this overlay take focus while the menu is open.
    menuFocus = true;
    await invoke("companion_focus", { focus: true });
    setTimeout(() => search.focus(), 30);
  }
  function startPresent() {
    if (present.on) return;
    present.on = true;
    clearAnswer(true);
    document.body.classList.add("presenting");
    invoke("companion_set_active", { active: true });
    placeOrb();
    refreshModelLabel();
    present.log = [];
    present.cur = null;
    setChip("listening", "Presenting · I'm listening");
    els.presentChip.dataset.dock = present.dock;
    els.presentChip.classList.remove("hidden");
    updateRegions();
    presentListen(true);
  }
  function presentListen(withChime) {
    if (!present.on || listening || typeOpen || guide) return;
    if (turn && !turn.ended) return;
    beginTalk({ handsFree: true, chime: withChime, present: true });
  }
  function stopPresent(fromApp) {
    if (!present.on) return;
    present.on = false;
    if (present.cur) { present.log.push(present.cur); present.cur = null; }
    if (listening === "talk") cancelTalk();
    els.presentChip.classList.add("hidden");
    hideModelMenu();
    document.body.classList.remove("presenting");
    clearAnswer(true);
    invoke("companion_set_active", { active: !!cfg.enabled });
    placeOrb();
    updateRegions();
    const log = present.log;
    present.log = [];
    if (!fromApp) emitAll("oc:present-done", { log });
  }
  els.presentChip.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-pact]");
    if (!b) return;
    e.stopPropagation();
    if (b.dataset.pact === "stop") stopPresent(false);
    else if (b.dataset.pact === "model") toggleModelMenu(b);
    else {
      if (listening === "talk") { listening = ""; hands = null; stopLevel(); postJSON("/api/companion/listen/cancel", {}); }
      openTypeBox();
    }
  });
  listen("oc:present", (p) => {
    if (p.on) { if (presentIsMine()) startPresent(); }
    else stopPresent(true);
  });

  // ------------------------------------------------------------ type box
  async function openTypeBox(opts) {
    if (!cfg.enabled && !present.on) return;
    // Live, 18 Dec: the orb's click starts listening; choosing Type left that listening open, and when it gave up
    // (7 s of silence: "I couldn't hear anything") or ended (30 s), it cleared the answer and aborted the typed task
    // running by then. Typing ends the listening first, quietly.
    if (listening === "talk") cancelTalk(true);
    const reply = !!(opts && opts.reply) && !els.bubble.classList.contains("hidden");
    if (!reply) clearAnswer(true);
    typeOpen = true;
    sound("open");
    recomputeBusy();
    // Remember which app they're in before the box takes focus (no screenshot).
    const prep = postJSON("/api/companion/prepare", { monitor: monDict(), cursor: toPhys(cursor.x, cursor.y) });
    const w = 420;
    if (reply) {
      // Right under the answer (above it if there's no room).
      const r = els.bubble.getBoundingClientRect();
      const top = r.bottom + 8 + 56 < vh() ? r.bottom + 8 : r.top - 64;
      els.typebox.style.left = clamp(r.left, 12, vw() - w - 12) + "px";
      els.typebox.style.top = clamp(top, 12, vh() - 70) + "px";
    } else {
      els.typebox.style.left = clamp(cursor.x + 18, 12, vw() - w - 12) + "px";
      els.typebox.style.top = clamp(cursor.y + 22, 12, vh() - 70) + "px";
    }
    els.typeinput.value = "";
    await prep;
    els.typebox.classList.remove("hidden");
    updateRegions();
    await invoke("companion_focus", { focus: true });
    setTimeout(() => els.typeinput.focus(), 30);
  }
  function closeTypeBox(send) {
    if (!typeOpen) return;
    typeOpen = false;
    const text = els.typeinput.value.trim();
    els.typebox.classList.add("hidden");
    // Jarvis: focus goes back to the user's app BEFORE the request leaves, so the engine reads their window in front
    // (not the orb's type box) and acts there.
    const back = Promise.resolve(invoke("companion_focus", { focus: false })).catch(() => {});
    updateRegions();
    if (send && text) back.then(() => runTurn({ text, look: present.on }, { you: text }));
    else {
      setState("idle");
      recomputeBusy();
      if (present.on) presentListen(false);
    }
  }
  els.typebox.addEventListener("submit", (e) => { e.preventDefault(); closeTypeBox(true); });
  els.typeinput.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); closeTypeBox(false); }
  });
  els.typeinput.addEventListener("blur", () => setTimeout(() => { if (typeOpen && document.activeElement !== els.typeinput) closeTypeBox(false); }, 120));

  // ------------------------------------------------------------ toasts
  function toast(title, sub, kind, onClick) {
    if (!MON.primary && !(turn && turn.mine)) return;
    const t = div("toast" + (kind ? " " + kind : ""));
    const img = document.createElement("img");
    img.src = "assets/buddy-ring.png";
    t.appendChild(img);
    const b = document.createElement("b");
    b.textContent = title;
    const s = document.createElement("span");
    s.textContent = sub || "";
    t.appendChild(b);
    t.appendChild(s);
    t.addEventListener("click", () => {
      if (onClick) onClick();
      dismiss();
    });
    els.toasts.appendChild(t);
    sound(kind === "ok" ? "done" : kind === "err" || kind === "warn" ? "error" : "card");
    updateRegions();
    const dismiss = () => {
      t.classList.add("leaving");
      setTimeout(() => { t.remove(); updateRegions(); }, 360);
    };
    setTimeout(dismiss, onClick ? 9000 : 4200);
  }
  window.oculizToast = toast;

  // ------------------------------------------------------------ events from the shell
  const forMe = (p) => p && (p.monitor === undefined || +p.monitor === MON.index);

  listen("oc:cursor", (p) => {
    const [lx, ly] = toLocal(p.x, p.y);
    cursor.x = lx;
    cursor.y = ly;
    orbHover();
  });

  listen("oc:cursor-leave", () => {
    leanOrb(0, 0);
    if (orb.open && cfg.orb.open_on === "hover") setOrbOpen(false);
  });

  // Key events carry the cursor, so the companion starts in the right place
  // even if the pointer hasn't moved since this page loaded.
  function syncCursor(p) {
    if (p && Number.isFinite(p.x) && Number.isFinite(p.y)) {
      [cursor.x, cursor.y] = toLocal(p.x, p.y);
    }
  }
  listen("oc:talk-start", (p) => {
    if (confirmCard) { confirmListen(); return; } // a yes or no for the card, never a new turn
    if (forMe(p)) { syncCursor(p); beginTalk(); } else if (turn) clearAnswer(true);
  });
  listen("oc:talk-end", () => { if (confirmCard && confirmCard.listening) confirmHeard(); else endTalk(); });
  listen("oc:talk-cancel", () => cancelTalk());
  listen("oc:dictate-start", (p) => { if (forMe(p)) { syncCursor(p); beginDictation(); } });
  listen("oc:dictate-end", () => endDictation(false));
  listen("oc:dictate-cancel", () => endDictation(true));
  listen("oc:type-open", (p) => { if (forMe(p)) { syncCursor(p); openTypeBox(); } });
  // On a Mac, clicking an overlay makes Oculiz the active app. After a click on
  // one of its buttons (not while typing), focus goes straight back to the
  // app the user was in, so their next keystroke lands there.
  if (/Macintosh|Mac OS X/.test(navigator.userAgent || "")) {
    document.addEventListener("click", () => {
      setTimeout(() => { if (!typeOpen && !menuFocus) invoke("companion_focus", { focus: false }); }, 80);
    });
  }

  // ------------------------------------------------------------ teaching a skill ("show me once")
  // Every overlay hears about it (clicks can land on any display); the pill
  // lives on the primary display. Clicks are reported by the shell's teach
  // flag, which never swallows keys, so Esc still works in the app being taught.
  const teach = { on: false, steps: 0, sub: "", busyPost: Promise.resolve() };
  function applyTeach(p) {
    const was = teach.on;
    teach.on = !!p.on;
    teach.steps = p.steps || 0;
    if (p.say) teach.sub = "Got it: " + p.say;
    if (!teach.on) teach.sub = "";
    const pill = els.teachPill;
    pill.classList.toggle("hidden", !(teach.on && MON.primary));
    pill.querySelector(".tp-count").textContent = teach.steps === 1 ? "1 step" : teach.steps + " steps";
    pill.querySelector(".tp-sub").textContent = teach.sub || "Do the task once. Each click becomes a step.";
    pill.querySelector(".tp-done").disabled = teach.steps === 0;
    if (teach.on && p.say) { pill.classList.remove("tick"); void pill.offsetWidth; pill.classList.add("tick"); }
    document.body.classList.toggle("teaching", teach.on);
    if (was !== teach.on) updateRegions();
    else if (teach.on) updateRegions();
  }
  async function startTeach() {
    if (teach.on) return;
    if (guide) stopEverything();
    clearAnswer(true);
    const r = await postJSON("/api/skills/record/start", {});
    if (!r || !r.id) { toast("Couldn't start teaching", "Is Oculiz still running?", "err"); return; }
    await invoke("companion_teach", { on: true });
    applyTeach({ on: true, steps: 0 });
    emitAll("oc:teach", { on: true, steps: 0 });
  }
  async function endTeach(save) {
    if (!teach.on) return;
    await teach.busyPost; // the last click is still being read
    await invoke("companion_teach", { on: false });
    applyTeach({ on: false });
    emitAll("oc:teach", { on: false });
    if (!save) {
      postJSON("/api/skills/record/cancel", {});
      toast("Stopped teaching", "Nothing was saved.", "");
      return;
    }
    toast("Learning your skill…", "Naming it and filing it under the right Expert.", "");
    let r, data;
    try {
      r = await post("/api/skills/record/finish", { title: "" });
      data = await r.json();
    } catch (e) { data = null; }
    if (!r || !r.ok || !data) {
      toast("Couldn't save that skill", (data && data.detail) || "Try teaching it again.", "err");
      return;
    }
    emitAll("oc:skills-changed", { id: data.id });
    toast(`Learned: ${data.title}`, `${data.steps.length} steps · filed under ${data.expert_name}. Tap to see it in Oculiz.`, "ok",
      () => { invoke("show_main_window"); emitAll("oc:open-skill", { id: data.id }); });
  }
  function teachClick(x, y) {
    teach.busyPost = teach.busyPost.then(async () => {
      const r = await postJSON("/api/skills/record/click", { x, y });
      if (r && r.ok && !r.dup && !r.own) {
        applyTeach({ on: true, steps: r.steps, say: r.say });
        emitAll("oc:teach", { on: true, steps: r.steps, say: r.say });
      }
    }).catch(() => {});
  }
  els.teachPill.querySelector(".tp-done").addEventListener("click", (e) => { e.stopPropagation(); endTeach(true); });
  els.teachPill.querySelector(".tp-cancel").addEventListener("click", (e) => { e.stopPropagation(); endTeach(false); });
  // "Teach a skill" pressed in the app: the primary display's overlay starts it.
  listen("oc:teach-request", () => { if (MON.primary) startTeach(); });
  listen("oc:teach", (p) => { if (!!p.on !== teach.on || p.steps !== teach.steps) applyTeach(p || {}); });
  // A skill run started from the app (Experts → Run with me / Do it for me).
  listen("oc:skill-run", (p) => {
    if (!forMe(p) || !p.id) return;
    if (teach.on) return;
    if (guide) { hideGuide(); guide = null; }
    clearAnswer(true);
    runTurn({ skill: p.id, auto: !!p.auto }, { status: p.auto ? "Running your skill…" : "Getting your skill ready…" });
  });

  listen("oc:escape", () => {
    postJSON("/api/companion/engine/escape", {}); // the engine: Esc twice within a second stops everything
    if (confirmCard) { answerConfirm("cancel"); return; } // Esc on the card: Cancel
    if (progressCard) { stopProgress(); return; }         // Esc on the progress card: Stop
    if (orb.open) setOrbOpen(false);
    if (busy || turn) stopEverything();
  });

  let lastOutsideDown = 0;
  let lastDownEvent = { x: NaN, y: NaN, at: 0 };
  listen("oc:mouse-down", (p) => {
    // The same click can arrive twice (window + webview targets): drop the echo.
    const at = performance.now();
    if (p.x === lastDownEvent.x && p.y === lastDownEvent.y && at - lastDownEvent.at < 40) return;
    lastDownEvent = { x: p.x, y: p.y, at };
    const [lx, ly] = toLocal(p.x, p.y);
    const onThisDisplay = lx >= 0 && ly >= 0 && lx < vw() && ly < vh();
    if (teach.on) {
      // Teaching: each left click in another app is a step (the display it
      // landed on records it); nothing is cleared or stopped meanwhile.
      if (onThisDisplay && p.button === 0 && !inOurUI(lx, ly)) teachClick(p.x, p.y);
      return;
    }
    if (onThisDisplay && inOurUI(lx, ly)) return;
    if (!els.modelMenu.classList.contains("hidden")) hideModelMenu();
    if (orb.open) setOrbOpen(false);
    // Double-click anywhere outside Oculiz: stop and clear everything but the
    // orb, so the mouse is entirely the user's again. (Not while guiding —
    // the step may itself be a double-click.)
    const now = performance.now();
    const doubled = now - lastOutsideDown < 450;
    lastOutsideDown = doubled ? 0 : now;
    if (doubled && !guide && (busy || turn)) {
      stopEverything();
      return;
    }
    if (typeOpen) return;
    if (away) return; // a click in another window or tab: the guide waits for them to come back
    // F120: a click on the ring counts while the line is still being spoken: the new turn stops the speech.
    if (guide && guide.kind === "target" && turn && (turn.ended || turn.speaking)) {
      continueGuide({ x: p.x, y: p.y }, at);
      return;
    }
    if (turn && turn.ended && !guide && !els.bubble.classList.contains("pinned")) clearAnswer();
  });
  let scrollTimer = 0;
  listen("oc:wheel", () => {
    if (away) return;
    if (guide && guide.kind === "target") {
      // The page moved under the target: as soon as scrolling stops, look
      // again and point at it in its new place.
      clearInk(true);
      guide.screen = null;
      guide.screens = null;
      guide.anchor = null;
      els.guideDoit.classList.add("hidden");
      els.guideText.textContent = "Keep scrolling, I'll find it again…";
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(() => {
        if (!guide) return;
        hideGuide();
        runTurn({ continue_guide: true, scrolled: true }, { status: phrase("looking") });
      }, 750);
      return;
    }
    if (turn && turn.ended && !els.bubble.classList.contains("pinned")) clearAnswer();
  });
  listen("oc:monitor", (p) => {
    if (+p.index !== MON.index) return;
    Object.assign(MON, { x: p.x, y: p.y, w: p.w, h: p.h, s: p.scale || MON.s, primary: !!p.primary });
  });
  listen("oc:settings", () => loadConfig());
  listen("oc:hidden-to-tray", () => {
    // The first time the window is closed, say Oculiz is still around.
    let told = false;
    try { told = localStorage.getItem("oc_tray_told") === "1"; } catch (e) { /* storage off */ }
    if (told || !MON.primary) return;
    try { localStorage.setItem("oc_tray_told", "1"); } catch (e) { /* storage off */ }
    toast("Oculiz is still here", "Say “Hey Oculiz”, hold Ctrl+O or use the orb. Quit from the tray icon.", "ok");
  });

  // ------------------------------------------------------------ config
  async function loadConfig() {
    try {
      const r = await fetch("/api/companion/config");
      const c = await r.json();
      cfg.enabled = c.enabled !== false;
      cfg.conversation = c.conversation !== false;
      cfg.voiceReplies = c.voice_replies === true;
      if (c.orb) cfg.orb = c.orb;
      // The shell stays inert (Ctrl+O passes through, no mouse hook) until
      // the companion is set up and switched on.
      invoke("companion_set_active", { active: !!cfg.enabled || present.on });
      showVoice();
      placeOrb();
    } catch (e) { /* backend restarting */ }
  }
  loadConfig();
  loadEdition();
  refreshModelLabel();
  setInterval(loadConfig, 60000);
  // Settings changed in the app: apply right away (cursor style, orb, hover/click, position).
  listen("oc:settings", () => { loadConfig(); refreshModelLabel(); });

  // Background jobs report in through the primary display's toasts.
  if (MON.primary) {
    const connect = () => {
      let es;
      try { es = new EventSource("/api/agents/stream"); } catch (e) { return; }
      es.onmessage = (m) => {
        try {
          const ev = JSON.parse(m.data);
          if (ev.type === "job_done") toast(ev.title || "Job finished", "Done — click to see the result", "ok", () => invoke("show_main_window", {}).then(() => fetch("/api/agents/focus/" + ev.id, { method: "POST" })));
          else if (ev.type === "job_failed") toast(ev.title || "Job stopped", ev.message || "It couldn't finish", "warn", () => invoke("show_main_window", {}));
          else if (ev.type === "automation_needs_you") toast(ev.title || "An automation is waiting", ev.message || "Review", "warn", () => runTurn({ text: "review my " + ev.title }, { you: "Review my " + ev.title }));
          else if (ev.type === "job_needs_you") toast(ev.title || "A job needs you", ev.message || "It has a question", "warn", () => invoke("show_main_window", {}).then(() => fetch("/api/agents/focus/" + ev.id, { method: "POST" })));
        } catch (e) { /* ignore */ }
      };
      es.onerror = () => { es.close(); setTimeout(connect, 5000); };
    };
    connect();
  }

  window.addEventListener("resize", () => { placeBubble(); placeGuide(); placeOrb(); });
  invoke("companion_ready", { index: MON.index });

  // First run: say hello once, on the main display.
  if (MON.primary) {
    setTimeout(async () => {
      let seen = false;
      try { seen = localStorage.getItem("oc_welcomed") === "1"; } catch (e) { /* storage off */ }
      if (seen || !cfg.enabled) return;
      let ai = null;
      try { ai = (await (await fetch("/api/companion/config")).json()).ai; } catch (e) { return; }
      try { localStorage.setItem("oc_welcomed", "1"); } catch (e) { /* storage off */ }
      if (ai) {
        toast("Hold Ctrl+O and ask me anything", "I'll look at your screen, answer out loud and point at things.", "ok");
      } else {
        toast("Hi, I'm Oculiz", "Open Oculiz to set me up — click here.", "",
          () => invoke("show_main_window", {}));
      }
    }, 3500);
  }

  // Visual test hook (only with ?debug=1): replay a turn's events without the
  // shell or a model, e.g. __oc.play([...events]).
  if (qs.has("debug")) {
    window.__oc = {
      cursor(x, y) { cursor.x = x; cursor.y = y; orbHover(); },
      orb: () => ({ ...orb }),
      wake: (command) => onWake({ x: MON.x + cursor.x * MON.s, y: MON.y + cursor.y * MON.s, command: command || "" }),
      play(events, gap) {
        const t = newTurn(true);
        setState("thinking");
        showBubble({ say: phrase("thinking"), status: true });
        events.forEach((ev, i) => setTimeout(() => turn === t && onEvent(t, ev), (gap || 250) * i));
        return t;
      },
      state: () => ({ mood, guide, busy, turn: turn && { ended: turn.ended, drawn: turn.drawn.length } }),
      mouseDown(x, y) { T || continueGuide({ x, y }); },
      present(on) { if (on) startPresent(); else stopPresent(true); },
      dock(d) { present.dock = d; els.presentChip.dataset.dock = d; placeBubble(); },
    };
  }

  // Buttons and switches drawn here click like the ones in the app.
  if (window.OculizSound) window.OculizSound.wirePage();
})();
