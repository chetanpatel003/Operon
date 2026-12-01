/* Oculiz model picker: Auto, the ten Oculiz AI models (what each is good at,
 * how strong it is, what it costs) and the user's own connected AIs.
 * Shared by the chat composer; the reply label uses the same details. */
(function () {
  "use strict";

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const LOGO = { claude: "claude-color.svg", gpt4o: "openai.svg", gemini: "gemini-color.svg", grok: "grok.svg", groq: "groq.svg",
    openrouter: "openrouter.svg", ollama: "ollama.svg", perplexity: "perplexity-color.svg", oculiz_pro: "openrouter.svg" };
  const LEVEL_N = { lite: 1, fast: 2, balanced: 3, strong: 4, strongest: 5 };
  const LEVEL_TXT = { lite: "Lite", fast: "Fast", balanced: "Balanced", strong: "Strong", strongest: "Strongest" };
  let catalog = null, byKey = {};

  async function load() {
    if (catalog) return catalog;
    try {
      catalog = await (await fetch("/api/models/catalog")).json();
      byKey = Object.fromEntries((catalog.models || []).map((m) => [m.key, m]));
      // Warm the logos so the first open shows them at once.
      [...new Set((catalog.models || []).map((m) => m.logo).filter(Boolean).concat(Object.values(LOGO)))].forEach((f) => { const i = new Image(); i.src = "assets/ai/" + f; });
    } catch (e) { catalog = { models: [] }; }
    return catalog;
  }
  load();

  const logoImg = (file, cls = "") => file
    ? `<img class="ml-logo ${cls}" src="assets/ai/${esc(file)}" alt="" />`
    : `<span class="ml-logo ml-mark ${cls}">IBM</span>`;
  const meter = (level) => `<span class="ml-meter" title="${esc(LEVEL_TXT[level] || "")}">${[1, 2, 3, 4, 5].map((i) => `<i class="${i <= (LEVEL_N[level] || 0) ? "on" : ""}"></i>`).join("")}</span>`;

  /** How a (tool, model) shows up: name, maker, logo file. */
  function info(tool, model, label) {
    if (tool === "oculiz_ai" && byKey[model]) {
      const m = byKey[model];
      return { name: m.name, maker: m.maker, logo: m.logo, level: m.level, credits: m.credits, model: m, oculiz: true };
    }
    if (tool === "oculiz_ai") return { name: "Oculiz AI", maker: "Oculiz", logo: null, oculiz: true };
    return { name: label || tool, maker: model || "", logo: LOGO[tool] || null, own: true };
  }
  /** A compact logo + name chip (reply labels, the composer pill). */
  function chip(tool, model, label) {
    const i = info(tool, model, label);
    const logo = i.logo ? logoImg(i.logo) : (tool === "oculiz_ai" ? `<img class="ml-logo oc-ring" src="assets/logo-ring-t.png" alt="" />` : "");
    return `${logo}<span class="ml-name">${esc(i.name)}</span>`;
  }

  let open = null;
  function close() {
    if (!open) return;
    const { pop, onKey, onDown } = open;
    open = null;
    pop.classList.remove("in");
    document.removeEventListener("keydown", onKey, true);
    document.removeEventListener("mousedown", onDown, true);
    setTimeout(() => pop.remove(), 160);
  }

  /** The picker, anchored to a button. opts: {current:{tool,model}, connected:[{tool,label}], onPick(tool, model)} */
  async function openPicker(anchor, opts) {
    if (open) { close(); return; }
    catalog = null;
    await load();
    const cur = opts.current || {};
    const curId = !cur.tool ? "auto" : cur.tool === "oculiz_ai" && byKey[cur.model] ? "oculiz_ai:" + cur.model : cur.tool;
    const rows = [];
    rows.push({ id: "auto", tool: "", model: "", html: `<span class="ml-auto"><img class="oc-ring" src="assets/logo-ring-t.png" alt="" /></span>
      <span class="ml-main"><span class="ml-top"><b>Auto</b><em class="ml-tag rec">Recommended</em></span>
      <small>${esc(catalog.auto?.best || "Oculiz picks the right model for each question")}</small></span>`, q: "auto recommended" });
    const WHY = { off: "Not switched on yet", daily_limit: "Resting until tomorrow: today's allowance is used up" };
    (catalog.models || []).forEach((m) => rows.push({ id: "oculiz_ai:" + m.key, tool: "oculiz_ai", model: m.key, weak: m.level === "lite",
      off: m.available === false, offWhy: WHY[m.why] || "Not available right now",
      q: (m.name + " " + m.maker + " " + m.tags.join(" ") + " " + m.best).toLowerCase(),
      html: `${logoImg(m.logo)}<span class="ml-main"><span class="ml-top"><b>${esc(m.name)}</b><span class="ml-maker">${esc(m.maker)}</span>
        ${meter(m.level)}<em class="ml-cr" title="Credits per message">${m.credits}×</em></span>
        <small>${esc(m.best)}</small>
        <span class="ml-tags">${m.tags.map((t) => `<em class="ml-tag">${esc(t)}</em>`).join("")}${m.vision ? "" : ""}</span>
        <small class="ml-note ${m.level === "lite" ? "warn" : ""}">${esc(m.note)}</small>
        ${m.available === false ? `<small class="ml-off">${esc(WHY[m.why] || "Not available right now")}</small>` : ""}</span>` }));
    const own = (opts.connected || []).filter((c) => c.tool !== "oculiz_ai");
    own.forEach((c) => rows.push({ id: c.tool, tool: c.tool, model: "", group: "yours", q: (c.label + " " + c.tool).toLowerCase(),
      html: `${LOGO[c.tool] ? logoImg(LOGO[c.tool]) : '<span class="ml-logo ml-mark">AI</span>'}<span class="ml-main"><span class="ml-top"><b>${esc(c.label)}</b>
        <em class="ml-tag free">No credits</em></span><small>Your own key: your account's models and limits</small></span>` }));

    const pop = document.createElement("div");
    pop.className = "ml-pop";
    pop.setAttribute("role", "listbox");
    pop.innerHTML = `<div class="ml-head"><b>Choose your AI</b><span>Every reply shows which model answered.</span></div>
      <label class="ml-search"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg><input type="text" placeholder="Search models: code, fast, sees screens…" spellcheck="false" /></label>
      <div class="ml-list"></div>`;
    const list = pop.querySelector(".ml-list");
    const draw = (q) => {
      const show = rows.filter((r) => !q || r.q.includes(q));
      let html = "", lastGroup = "";
      show.forEach((r) => {
        const g = r.id === "auto" ? "" : r.group === "yours" ? "Your connected AIs" : "Oculiz models · all plans";
        if (g && g !== lastGroup) { html += `<div class="ml-group">${g}</div>`; lastGroup = g; }
        html += `<button type="button" class="ml-row ${r.id === curId ? "on" : ""} ${r.weak ? "weak" : ""} ${r.off ? "off" : ""}" data-id="${esc(r.id)}" role="option" aria-selected="${r.id === curId}" ${r.off ? `aria-disabled="true" title="${esc(r.offWhy)}"` : ""}>${r.html}${r.id === curId ? '<span class="ml-check">✓</span>' : ""}</button>`;
      });
      list.innerHTML = html || `<div class="ml-empty">No model matches.</div>`;
    };
    draw("");
    document.body.appendChild(pop);
    // Above the anchor when there's room (the composer sits low), else below.
    // Opens on whichever side of the button has more room, and never runs off screen.
    const a = anchor.getBoundingClientRect(), w = Math.min(440, window.innerWidth - 24);
    const roomAbove = a.top - 20, roomBelow = window.innerHeight - a.bottom - 20, above = roomAbove >= Math.min(560, roomBelow);
    pop.style.width = w + "px";
    pop.style.maxHeight = Math.max(240, Math.min(560, above ? roomAbove : roomBelow)) + "px";
    pop.style.left = Math.max(12, Math.min(a.right - w, window.innerWidth - w - 12)) + "px";
    if (above) pop.style.bottom = (window.innerHeight - a.top + 8) + "px";
    else pop.style.top = (a.bottom + 8) + "px";
    requestAnimationFrame(() => pop.classList.add("in"));
    const input = pop.querySelector("input");
    setTimeout(() => input.focus(), 30);
    input.addEventListener("input", () => draw(input.value.trim().toLowerCase()));
    const pick = (id) => {
      const r = rows.find((x) => x.id === id);
      if (!r || r.off) return;
      close();
      opts.onPick && opts.onPick(r.tool, r.model);
    };
    list.addEventListener("click", (e) => { const b = e.target.closest(".ml-row"); if (b) pick(b.dataset.id); });
    const onKey = (e) => {
      const btns = [...list.querySelectorAll(".ml-row")];
      let i = btns.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); anchor.focus(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); (btns[i + 1] || btns[0])?.focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); if (i <= 0) input.focus(); else btns[i - 1].focus(); }
      else if (e.key === "Enter" && document.activeElement === input) { e.preventDefault(); const b = btns.find((x) => !x.classList.contains("off")); if (b) pick(b.dataset.id); }
    };
    const onDown = (e) => { if (!pop.contains(e.target) && !anchor.contains(e.target)) close(); };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown, true);
    open = { pop, onKey, onDown };
  }

  window.OculizModels = { load, info, chip, openPicker, close, meter, logoImg, get catalog() { return catalog; } };
})();
