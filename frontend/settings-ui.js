/* The building blocks of Settings: one row per setting, a name on the left and its control on the right. A row says what
 * it is in a few words; anything longer lives behind its small "i". Text is always set as text. */
(function () {
  "use strict";
  const P = {
    power: "M12 3v9M6.4 6.4a8 8 0 1 0 11.2 0", cursor: "M5 4l6 15 2.3-6.1L19.5 10.5z", teach: "M3 9.5 12 5l9 4.5-9 4.5zM7 11.6V16c0 1.2 2.2 2.5 5 2.5s5-1.3 5-2.5v-4.4",
    loop: "M4 12a8 8 0 0 1 13.7-5.6L20 8.5M20 4v4.5h-4.5M20 12a8 8 0 0 1-13.7 5.6L4 15.5M4 20v-4.5h4.5", wave: "M4 10v4M8 7v10M12 4v16M16 8v8M20 10.5v3",
    steady: "M12 3v4M12 17v4M3 12h4M17 12h4M12 12m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0", key: "M14.5 9.5m-4.5 0a4.5 4.5 0 1 0 9 0a4.5 4.5 0 1 0-9 0M11 13l-7 7M6.5 17.5 9 20",
    spark: "M12 3l1.9 5.6L19.5 10.5l-5.6 1.9L12 18l-1.9-5.6L4.5 10.5l5.6-1.9zM19 16.5v4M17 18.5h4", shield: "M12 3l7.5 2.8v5.4c0 4.6-3.1 8-7.5 9.8-4.4-1.8-7.5-5.2-7.5-9.8V5.8z",
    eye: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 12m-2.8 0a2.8 2.8 0 1 0 5.6 0a2.8 2.8 0 1 0-5.6 0",
    chat: "M4 5.5h16v11H10l-4.5 3.5v-3.5H4z", mic: "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21",
    speaker: "M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4.2 4.2 0 0 1 0 6M18 6.5a7.8 7.8 0 0 1 0 11", globe: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
    orb: "M12 12m-8 0a8 8 0 1 0 16 0a8 8 0 1 0-16 0M12 12m-3.4 0a3.4 3.4 0 1 0 6.8 0a3.4 3.4 0 1 0-6.8 0", hand: "M9 11V5.5a1.5 1.5 0 0 1 3 0V10M12 10V4.5a1.5 1.5 0 0 1 3 0V11M15 11V6.5a1.5 1.5 0 0 1 3 0V14c0 4-2.5 7-6.5 7-3 0-4.6-1.4-6-4l-2-3.6a1.5 1.5 0 0 1 2.6-1.5L9 14.5",
    moon: "M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z", tray: "M4 13.5h4.5l1.5 2.5h4l1.5-2.5H20M4 13.5 6.5 5h11L20 13.5V19H4z", start: "M8 5.5v13l10.5-6.5z",
    file: "M6 3h8l4.5 4.5V21H6zM14 3v4.5h4.5", trash: "M5 7h14M9.5 7V4.5h5V7M7 7l1 13h8l1-13M10.5 11v5.5M13.5 11v5.5", clock: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0M12 7v5l3.5 2",
    bug: "M8 9a4 4 0 0 1 8 0M7 9.5h10v5a5 5 0 0 1-10 0zM12 10v9.5M3.5 13H7M17 13h3.5M5 7l2.5 2.5M19 7l-2.5 2.5M5 19.5 7.6 17M19 19.5 16.4 17", plug: "M9 3v5M15 3v5M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0zM12 17v4",
    check: "M5 12.5l4.2 4.2L19 7", window: "M3.5 5h17v14h-17zM3.5 9h17M6.5 7h.01M9 7h.01", terminal: "M4 5h16v14H4zM7.5 9.5 10 12l-2.5 2.5M12.5 15h4", gear: "M12 12m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.2 2.2M16.2 16.2l2.2 2.2M18.4 5.6l-2.2 2.2M7.8 16.2l-2.2 2.2",
    send: "M21 3 10.5 13.5M21 3l-6.5 18-4-7.5L3 9.5z", keyboard: "M3 6.5h18v11H3zM7 10h.01M11 10h.01M15 10h.01M7.5 14h9", speed: "M4.5 18a9 9 0 1 1 15 0M12 14l4-5",
  };
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  };
  function icon(name) {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS("http://www.w3.org/2000/svg", "path");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("aria-hidden", "true");
    p.setAttribute("d", P[name] || P.gear);
    s.appendChild(p);
    const box = el("span", "set-ic");
    box.appendChild(s);
    return box;
  }
  /* The small "i": the words show on hover, on focus and on a click. */
  function info(text) {
    const b = el("button", "set-i", "i");
    b.type = "button";
    b.setAttribute("aria-label", String(text));
    b.dataset.tip = String(text);
    b.dataset.sound = "tick";
    b.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); });
    return b;
  }
  /* {icon, title, hint (a few words), tip (the rest), control (an element)} */
  function row(o) {
    const r = el(o.tag || "div", "set-row" + (o.cls ? " " + o.cls : ""));
    if (o.icon) r.appendChild(icon(o.icon));
    const w = el("span", "set-words"), t = el("span", "set-title", o.title);
    if (o.tip) t.appendChild(info(o.tip));
    w.appendChild(t);
    if (o.hint) w.appendChild(el("span", "set-hint", o.hint));
    r.appendChild(w);
    if (o.control) { const c = el("span", "set-ctl"); (Array.isArray(o.control) ? o.control : [o.control]).forEach((x) => c.appendChild(x)); r.appendChild(c); }
    return r;
  }
  /* A row whose control is a switch; the whole row is its label. onChange(on) may return a promise. */
  function toggle(o) {
    const cb = el("input", "set-cb"), knob = el("span", "set-sw");
    cb.type = "checkbox";
    cb.checked = !!o.on;
    cb.disabled = !!o.disabled;
    const r = row(Object.assign({}, o, { tag: "label", control: [cb, knob] }));
    if (o.disabled) r.setAttribute("aria-disabled", "true");
    if (o.onChange) cb.addEventListener("change", async () => { cb.disabled = true; await o.onChange(cb.checked); });
    r.input = cb;
    return r;
  }
  function button(text, onClick, cls) {
    const b = el("button", "set-btn" + (cls ? " " + cls : ""), text);
    b.type = "button";
    if (onClick) b.addEventListener("click", () => onClick(b));
    return b;
  }
  /* Rows written in the page: <div data-ic="mic" data-tip-text="…"> gets its icon and its "i". */
  function hydrate(root) {
    root.querySelectorAll("[data-ic]").forEach((r) => {
      r.insertBefore(icon(r.dataset.ic), r.firstChild);
      r.removeAttribute("data-ic");
      const t = r.querySelector(".set-title");
      if (t && r.dataset.tipText) t.appendChild(info(r.dataset.tipText));
    });
  }

  /* One floating tip for the page (no library, nothing running while it is closed). */
  let tip = null;
  function showTip(b) {
    if (!tip) { tip = el("div", "set-tip"); tip.setAttribute("role", "tooltip"); document.body.appendChild(tip); }
    tip.textContent = b.dataset.tip;
    tip.classList.add("on");
    const r = b.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.max(12, Math.min(innerWidth - w - 12, r.left + r.width / 2 - w / 2)) + "px";
    tip.style.top = (r.top - h - 10 > 8 ? r.top - h - 10 : r.bottom + 10) + "px";
  }
  const hideTip = () => tip && tip.classList.remove("on");
  document.addEventListener("pointerover", (e) => { const b = e.target.closest && e.target.closest(".set-i"); if (b) showTip(b); else hideTip(); });
  document.addEventListener("focusin", (e) => { if (e.target.classList && e.target.classList.contains("set-i")) showTip(e.target); });
  document.addEventListener("focusout", hideTip);
  document.addEventListener("scroll", hideTip, true);

  window.OcSet = { row, toggle, button, icon, info, el, hydrate };

  document.addEventListener("DOMContentLoaded", () => {
    const view = document.getElementById("settingsView");
    if (view) hydrate(view);
    const S = window.OculizSound;
    if (!S) return;
    S.wirePage();
    const sw = document.getElementById("setSound"), lv = document.getElementById("setSoundLevel");
    if (!sw || !lv) return;
    const mark = () => {
      sw.checked = S.on();
      lv.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.value === S.level())));
      lv.closest(".set-row").setAttribute("aria-disabled", String(!S.on()));
    };
    sw.addEventListener("change", () => { S.set(sw.checked); mark(); });
    lv.addEventListener("click", (e) => { const b = e.target.closest("button[data-value]"); if (b) { S.setLevel(b.dataset.value); mark(); } });
    window.addEventListener("storage", mark);
    mark();
  });
})();
