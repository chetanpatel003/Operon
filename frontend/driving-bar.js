/* The "Oculiz is driving" bar for the desktop lane (UIX-D; backend/companion/autopilot/desktop/bar.py).
 *
 * companion.js passes each "driving" event here with its own helpers (one line, case "driving"):
 *   handle(ev, {toLocal, postJSON, updateRegions, host})
 * ev.state: "on" (text, Stop), "paused" (text, Carry on, Stop), "handoff" (ring the control, Guide's line),
 * "show" (the engine, E2: ring what it is about to act on, or a dry-run plan's step, for ev.ms; no buttons),
 * "show_off" (that ring goes), "off" (everything goes). The buttons answer the bar's id over /api/companion/input_result, as a card does.
 * Esc needs nothing here: the shell's Esc already stops the turn (oc:escape).
 * Words come from the backend's code and are set as text (textContent), never as HTML; no inline handlers (CSP).
 * The bar lives in the toasts host as a ".toast", so the overlay's click regions include it. */
(function (root) {
  "use strict";

  let bar = null;
  let ring = null;
  let id = "";
  let showTimer = null;

  function button(doc, label, answer, h) {
    const b = doc.createElement("button");
    b.type = "button";
    b.className = "db-btn db-" + answer;
    b.textContent = label;
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      if (id) h.postJSON("/api/companion/input_result", { id, answer });
    });
    return b;
  }

  function clearRing() {
    if (ring && ring.parentNode) ring.parentNode.removeChild(ring);
    ring = null;
  }

  function clear(h) {
    if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
    bar = null;
    clearRing();
    id = "";
    if (h && h.updateRegions) h.updateRegions();
  }

  function show(doc, ev, h) {
    if (!bar) {
      bar = doc.createElement("div");
      bar.className = "toast driving-bar";
      bar.setAttribute("role", "status");
      bar.setAttribute("aria-live", "polite");
      (h.host || doc.body).appendChild(bar);
    }
    id = String(ev.id || "");
    bar.dataset.state = ev.state;
    bar.textContent = "";
    const text = doc.createElement("span");
    text.className = "db-text";
    text.textContent = String(ev.text || "").slice(0, 160);
    bar.appendChild(text);
    if (ev.state === "paused") bar.appendChild(button(doc, "Carry on", "carry_on", h));
    bar.appendChild(button(doc, "Stop", "stop", h));
    h.updateRegions();
  }

  function showRing(doc, ev, h, kind) {
    clearRing();
    const s = ev.screen || [];
    if (s.length !== 4 || !(s[2] > 0) || !(s[3] > 0)) return;
    const [x1, y1] = h.toLocal(s[0], s[1]);
    const [x2, y2] = h.toLocal(s[0] + s[2], s[1] + s[3]);
    ring = doc.createElement("div");
    ring.className = kind === "show" ? "driving-ring driving-show" : "driving-ring";
    ring.style.left = (x1 - 6) + "px";
    ring.style.top = (y1 - 6) + "px";
    ring.style.width = (x2 - x1 + 12) + "px";
    ring.style.height = (y2 - y1 + 12) + "px";
    const tip = doc.createElement("div");
    tip.className = "driving-ring-tip";
    tip.textContent = String(ev.text || "").slice(0, 160);
    ring.appendChild(tip);
    doc.body.appendChild(ring);
  }

  /* Jarvis: Oculiz's own pointer, in its green, beside the real one. On each "show" (what the engine is about to act
   * on) it glides to the middle of that target, so you can see where Oculiz is working; it fades after a few idle
   * seconds and on "off". It is drawn only: it takes no clicks, and the real pointer is never hidden. */
  const POINTER_LINGER_MS = 1500;  // after the task ends
  let cursor = null;
  let cursorTimer = null;
  let pointerAt = null;

  function pointerTo(doc, ev, h) {
    const s = ev.screen || [];
    if (s.length !== 4 || !finite(s[0], s[1], s[2], s[3]) || typeof doc.createElementNS !== "function") return;
    const [x, y] = h.toLocal(s[0] + s[2] / 2, s[1] + s[3] / 2);
    if (!cursor || !cursor.parentNode) {
      cursor = doc.createElementNS(SVG, "svg");
      cursor.setAttribute("class", "oculiz-pointer");
      cursor.setAttribute("aria-hidden", "true");
      cursor.setAttribute("width", "30");
      cursor.setAttribute("height", "30");
      cursor.setAttribute("viewBox", "0 0 30 30");
      // the user, 18 Dec: an arrow like HeyClicky's, in Oculiz's blended green and black. A sleek arrowhead, its tip
      // at (3, 3): Oculiz green at the tip, fading to near-black at the tail, a thin green edge so it reads on dark
      // screens, and a soft glow (companion.css).
      const defs = doc.createElementNS(SVG, "defs");
      const grad = doc.createElementNS(SVG, "linearGradient");
      grad.setAttribute("id", "oculiz-arrow-fill");
      grad.setAttribute("x1", "0"); grad.setAttribute("y1", "0"); grad.setAttribute("x2", "1"); grad.setAttribute("y2", "1");
      [["0", "#3dffc0"], ["0.3", "#14b582"], ["0.6", "#073b29"], ["1", "#010604"]].forEach(([at, colour]) => {
        const stop = doc.createElementNS(SVG, "stop");
        stop.setAttribute("offset", at);
        stop.setAttribute("stop-color", colour);
        grad.appendChild(stop);
      });
      defs.appendChild(grad);
      cursor.appendChild(defs);
      const p = doc.createElementNS(SVG, "path");
      p.setAttribute("d", "M3 3 L26.5 11.5 L15.5 15.5 L11.5 26.5 Z");
      cursor.appendChild(p);
      const shine = doc.createElementNS(SVG, "path");
      shine.setAttribute("d", "M5.5 5.5 L18 10.2");
      shine.setAttribute("class", "oculiz-pointer-shine");
      cursor.appendChild(shine);
      const tap = doc.createElementNS(SVG, "circle");  // a ring from the tip as it lands
      tap.setAttribute("cx", "3"); tap.setAttribute("cy", "3"); tap.setAttribute("r", "15");
      tap.setAttribute("class", "oculiz-pointer-tap");
      cursor.appendChild(tap);
      cursor.style.transform = "translate(" + (x - 3) + "px," + (y + 60) + "px)";
      doc.body.appendChild(cursor);
      void cursor.getBoundingClientRect();  // start the glide from just below the target
    }
    // Near is quick, far takes a little longer: the same speed to the eye.
    const far = pointerAt ? Math.hypot(x - pointerAt[0], y - pointerAt[1]) : 60;
    const ms = Math.round(Math.max(240, Math.min(560, 220 + far * 0.3)));
    pointerAt = [x, y];
    cursor.classList.remove("tap");
    void cursor.getBoundingClientRect();
    cursor.style.setProperty("--glide", ms + "ms");
    cursor.classList.add("on", "tap");
    cursor.style.transform = "translate(" + (x - 3) + "px," + (y - 3) + "px)";
    if (cursorTimer) clearTimeout(cursorTimer);
    // It stays while the task runs (the user, 19 Dec: "the Oculiz pointer should be there, so we know it is being
    // used"); the engine sends "pointer_off" when the task ends. This is only the fallback if that never comes.
    cursorTimer = setTimeout(hidePointer, 20000);
  }

  function hidePointer() {
    if (cursorTimer) { clearTimeout(cursorTimer); cursorTimer = null; }
    if (cursor) cursor.classList.remove("on");
  }

  /* Freefall parity, Guide ink (engine/entry.EngineHost.ink): "ink" adds one shape, in the overlay's own pixels
   * (ev.shape.screen [x, y, w, h], or an arrow's a and b); "ink_off" clears them all. Each goes after ev.ms. Shapes
   * are SVG drawn with createElementNS; labels are set as text, never as HTML. Nothing here takes a click. */
  const SVG = "http://www.w3.org/2000/svg";
  let inkLayer = null;
  const inkTimers = [];

  function inkRoot(doc) {
    if (inkLayer && inkLayer.parentNode) return inkLayer;
    inkLayer = doc.createElementNS(SVG, "svg");
    inkLayer.setAttribute("class", "driving-ink");
    inkLayer.setAttribute("aria-hidden", "true");
    const defs = doc.createElementNS(SVG, "defs");
    const marker = doc.createElementNS(SVG, "marker");
    marker.setAttribute("id", "driving-ink-head");
    marker.setAttribute("viewBox", "0 0 10 10");
    marker.setAttribute("refX", "8");
    marker.setAttribute("refY", "5");
    marker.setAttribute("markerWidth", "7");
    marker.setAttribute("markerHeight", "7");
    marker.setAttribute("orient", "auto-start-reverse");
    const tip = doc.createElementNS(SVG, "path");
    tip.setAttribute("d", "M0,0 L10,5 L0,10 z");
    tip.setAttribute("class", "driving-ink-head");
    marker.appendChild(tip);
    defs.appendChild(marker);
    inkLayer.appendChild(defs);
    doc.body.appendChild(inkLayer);
    return inkLayer;
  }

  function clearInk() {
    while (inkTimers.length) clearTimeout(inkTimers.pop());
    if (inkLayer && inkLayer.parentNode) inkLayer.parentNode.removeChild(inkLayer);
    inkLayer = null;
  }

  function finite(...v) { return v.every((n) => typeof n === "number" && isFinite(n)); }

  function drawInk(doc, ev, h) {
    const s = ev.shape || {};
    const layer = inkRoot(doc);
    const g = doc.createElementNS(SVG, "g");
    g.setAttribute("class", "driving-ink-" + String(s.kind || "box").replace(/[^a-z]/g, ""));
    let labelAt = null;
    if (s.kind === "arrow") {
      const a = s.a || [], b = s.b || [];
      if (!finite(a[0], a[1], b[0], b[1])) return;
      const [ax, ay] = h.toLocal(a[0], a[1]);
      const [bx, by] = h.toLocal(b[0], b[1]);
      const line = doc.createElementNS(SVG, "line");
      line.setAttribute("x1", ax); line.setAttribute("y1", ay);
      line.setAttribute("x2", bx); line.setAttribute("y2", by);
      line.setAttribute("marker-end", "url(#driving-ink-head)");
      g.appendChild(line);
    } else {
      const r = s.screen || [];
      if (r.length !== 4 || !finite(r[0], r[1], r[2], r[3]) || !(r[2] > 0) || !(r[3] > 0)) return;
      const [x1, y1] = h.toLocal(r[0], r[1]);
      const [x2, y2] = h.toLocal(r[0] + r[2], r[1] + r[3]);
      let el;
      if (s.kind === "circle" || s.kind === "point") {
        el = doc.createElementNS(SVG, "ellipse");
        el.setAttribute("cx", (x1 + x2) / 2); el.setAttribute("cy", (y1 + y2) / 2);
        el.setAttribute("rx", Math.max(4, (x2 - x1) / 2)); el.setAttribute("ry", Math.max(4, (y2 - y1) / 2));
      } else {
        el = doc.createElementNS(SVG, "rect");
        el.setAttribute("x", x1 - 4); el.setAttribute("y", y1 - 4);
        el.setAttribute("width", x2 - x1 + 8); el.setAttribute("height", y2 - y1 + 8);
        el.setAttribute("rx", 8);
      }
      g.appendChild(el);
      labelAt = [x1, y2 + 22];
    }
    const text = String(s.text || "").slice(0, 80);
    if (text && labelAt) {
      const t = doc.createElementNS(SVG, "text");
      t.setAttribute("x", labelAt[0]); t.setAttribute("y", labelAt[1]);
      t.setAttribute("class", "driving-ink-label");
      t.textContent = text;
      g.appendChild(t);
    }
    layer.appendChild(g);
    const ms = Math.max(500, Math.min(60000, Number(ev.ms) || 20000));
    inkTimers.push(setTimeout(() => {
      if (g.parentNode) g.parentNode.removeChild(g);
      if (inkLayer && inkLayer.childNodes.length <= 1) clearInk();
    }, ms));
  }

  /* The edges of the screen are lit while Oculiz has the mouse (companion.css #edge). */
  function edgeLight(doc, on) {
    const edge = typeof doc.getElementById === "function" ? doc.getElementById("edge") : null;
    if (edge && edge.classList) edge.classList.toggle("driving", on);
  }

  /* Every display's overlay gets the pointer's events (companion.js, oc:driving-visual). `h.inside(lx, ly)`: is this
   * point on this overlay's display. Not here: this overlay's own pointer and ring go, the display it is on draws them. */
  function centre(ev, h) {
    const s = (ev.shape && (ev.shape.screen || ev.shape.a)) || ev.screen || [];
    if (!finite(s[0], s[1])) return null;
    return h.toLocal(s[0] + (finite(s[2]) ? s[2] / 2 : 0), s[1] + (finite(s[3]) ? s[3] / 2 : 0));
  }
  function elsewhere(ev, h) {
    if (!h || typeof h.inside !== "function") return false;
    const c = centre(ev, h);
    return !!c && !h.inside(c[0], c[1]);
  }

  function handle(ev, h) {
    const doc = (h && h.doc) || root.document;
    if (!ev || !doc) return;
    if ((ev.state === "show" || ev.state === "point" || ev.state === "handoff" || ev.state === "ink") && elsewhere(ev, h)) {
      if (ev.state !== "ink") { if (ring && ev.state !== "point") clearRing(); hidePointer(); }
      return;
    }
    if (ev.state === "ink") { drawInk(doc, ev, h); return; }
    if (ev.state === "ink_off") { clearInk(); return; }
    if (ev.state === "off") { edgeLight(doc, false); clear(h); hidePointer(); return; }
    if (ev.state === "handoff") { showRing(doc, ev, h); return; }
    if (ev.state === "show") {
      if (showTimer) clearTimeout(showTimer);
      showRing(doc, ev, h, "show");
      pointerTo(doc, ev, h);
      const ms = Math.max(200, Math.min(10000, Number(ev.ms) || 1200));
      showTimer = setTimeout(() => { showTimer = null; if (ring && ring.classList.contains("driving-show")) clearRing(); }, ms);
      return;
    }
    if (ev.state === "point") { pointerTo(doc, ev, h); return; }  // a scroll: the pointer only, no ring
    if (ev.state === "pointer_off") {
      // The task is over: the pointer stays a moment where it last acted, so a quick one (an instant scroll, under a
      // second) is seen at all, then fades. A new task's pointer before then cancels this.
      if (cursorTimer) clearTimeout(cursorTimer);
      cursorTimer = setTimeout(hidePointer, POINTER_LINGER_MS);
      return;
    }
    if (ev.state === "show_off") {
      if (ring && ring.classList.contains("driving-show")) clearRing();
      return;
    }
    if (ev.state === "on" || ev.state === "paused") {
      edgeLight(doc, ev.state === "on");
      if (ev.state === "on") clearRing();
      show(doc, ev, h);
    }
  }

  root.OculizDriving = { handle, _state: () => ({ id, bar, ring, cursor, pointerOn: !!(cursor && cursor.classList.contains("on")) }) };
})(typeof window !== "undefined" ? window : globalThis);
