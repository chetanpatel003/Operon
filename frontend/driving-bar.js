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

  function handle(ev, h) {
    const doc = (h && h.doc) || root.document;
    if (!ev || !doc) return;
    if (ev.state === "off") { clear(h); return; }
    if (ev.state === "handoff") { showRing(doc, ev, h); return; }
    if (ev.state === "show") {
      if (showTimer) clearTimeout(showTimer);
      showRing(doc, ev, h, "show");
      const ms = Math.max(200, Math.min(10000, Number(ev.ms) || 1200));
      showTimer = setTimeout(() => { showTimer = null; if (ring && ring.classList.contains("driving-show")) clearRing(); }, ms);
      return;
    }
    if (ev.state === "show_off") {
      if (ring && ring.classList.contains("driving-show")) clearRing();
      return;
    }
    if (ev.state === "on" || ev.state === "paused") {
      if (ev.state === "on") clearRing();
      show(doc, ev, h);
    }
  }

  root.OculizDriving = { handle, _state: () => ({ id, bar, ring }) };
})(typeof window !== "undefined" ? window : globalThis);
