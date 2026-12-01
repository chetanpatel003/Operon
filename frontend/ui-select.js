/* Oculiz premium dropdowns.
 *
 * OcSelect.enhance(<select>) swaps a native <select> for a glassy button and
 * popover list: search when the list is long, full keyboard support, smooth
 * open/close. The native <select> stays in the DOM (hidden) as the source of
 * truth: its value is set and a "change" event fired on pick, and options
 * added later (e.g. a voice list that loads async) appear automatically.
 *
 * OcSelect.popover(anchor, {items, value, search, onPick, render}) is the
 * same popover for custom pickers (the Connect AI provider and model lists).
 *
 * Every <select> in the main window is enhanced automatically unless it has
 * data-native.
 */
(function () {
  "use strict";

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const CHEVRON = '<svg class="ocs-chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
  const CHECK = '<svg class="ocs-check" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.2 4.2L19 7"/></svg>';
  let openPop = null;

  function closeOpen() {
    if (openPop) openPop.close();
  }
  document.addEventListener("mousedown", (e) => {
    if (openPop && !openPop.el.contains(e.target) && !openPop.anchor.contains(e.target)) closeOpen();
  }, true);
  window.addEventListener("resize", closeOpen);
  document.addEventListener("scroll", (e) => {
    if (openPop && !openPop.el.contains(e.target)) openPop.place();
  }, true);

  /**
   * items: [{value, label, desc?, badge?, icon? (html), group?}]
   */
  function popover(anchor, opts) {
    closeOpen();
    const items = opts.items || [];
    const el = document.createElement("div");
    el.className = "ocs-pop" + (opts.wide ? " wide" : "");
    el.setAttribute("role", "listbox");
    const searchable = opts.search ?? items.length > 8;
    el.innerHTML = (searchable
      ? `<div class="ocs-search"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg><input type="text" placeholder="${esc(opts.placeholder || "Search…")}" spellcheck="false" /></div>`
      : "") + '<div class="ocs-list"></div><div class="ocs-empty" hidden>No matches</div>';
    document.body.appendChild(el);
    const list = el.querySelector(".ocs-list");
    const input = el.querySelector(".ocs-search input");
    const empty = el.querySelector(".ocs-empty");
    let shown = [];
    let active = -1;

    const render = (q) => {
      const query = (q || "").trim().toLowerCase();
      shown = items.filter((it) => !query || [it.label, it.desc, it.value, ...(it.keywords || [])]
        .filter(Boolean).some((t) => String(t).toLowerCase().includes(query)));
      let html = "";
      let lastGroup = null;
      shown.forEach((it, i) => {
        if (it.group && it.group !== lastGroup) {
          html += `<div class="ocs-group">${esc(it.group)}</div>`;
          lastGroup = it.group;
        }
        const sel = String(it.value) === String(opts.value);
        html += `<div class="ocs-item${sel ? " selected" : ""}${it.disabled ? " disabled" : ""}" role="option" data-i="${i}" aria-selected="${sel}">
          ${it.icon || ""}<div class="ocs-text"><b>${esc(it.label)}</b>${it.desc ? `<span>${esc(it.desc)}</span>` : ""}</div>
          ${it.badge ? `<em class="ocs-badge ${esc(it.badgeKind || "")}">${esc(it.badge)}</em>` : ""}${sel ? CHECK : ""}</div>`;
      });
      list.innerHTML = html;
      empty.hidden = shown.length > 0;
      active = Math.max(0, shown.findIndex((it) => String(it.value) === String(opts.value)));
      highlight(false);
    };
    const highlight = (scroll = true) => {
      list.querySelectorAll(".ocs-item").forEach((n) => n.classList.toggle("active", +n.dataset.i === active));
      const n = list.querySelector(`.ocs-item[data-i="${active}"]`);
      if (n && scroll) n.scrollIntoView({ block: "nearest" });
    };
    const pick = (i) => {
      const it = shown[i];
      if (!it || it.disabled) return;
      api.close();
      opts.onPick && opts.onPick(it.value, it);
    };
    const place = () => {
      const r = anchor.getBoundingClientRect();
      const w = Math.max(r.width, opts.minWidth || 220);
      el.style.width = w + "px";
      const h = el.offsetHeight;
      const below = window.innerHeight - r.bottom;
      const up = below < Math.min(h, 320) + 16 && r.top > below;
      el.style.left = Math.min(Math.max(8, r.left), window.innerWidth - w - 8) + "px";
      el.style.top = (up ? Math.max(8, r.top - h - 6) : r.bottom + 6) + "px";
      el.classList.toggle("up", up);
    };

    list.addEventListener("mousemove", (e) => {
      const n = e.target.closest(".ocs-item");
      if (n && +n.dataset.i !== active) { active = +n.dataset.i; highlight(false); }
    });
    list.addEventListener("click", (e) => {
      const n = e.target.closest(".ocs-item");
      if (n) pick(+n.dataset.i);
    });
    el.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); active = Math.min(shown.length - 1, active + 1); highlight(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); active = Math.max(0, active - 1); highlight(); }
      else if (e.key === "Enter") { e.preventDefault(); pick(active); }
      else if (e.key === "Escape") { e.preventDefault(); api.close(); anchor.focus && anchor.focus(); }
    });
    if (input) input.addEventListener("input", () => render(input.value));

    const api = {
      el, anchor, place,
      close() {
        if (openPop === api) openPop = null;
        anchor.classList.remove("ocs-open");
        el.classList.add("closing");
        setTimeout(() => el.remove(), 140);
      },
    };
    render("");
    place();
    anchor.classList.add("ocs-open");
    requestAnimationFrame(() => el.classList.add("in"));
    openPop = api;
    (input || el).focus({ preventScroll: true });
    if (!input) el.tabIndex = -1;
    return api;
  }

  function optionItems(select) {
    let group = null;
    const out = [];
    Array.from(select.children).forEach((node) => {
      const opts = node.tagName === "OPTGROUP" ? Array.from(node.children) : [node];
      group = node.tagName === "OPTGROUP" ? node.label : null;
      opts.forEach((o) => {
        if (o.tagName !== "OPTION") return;
        out.push({ value: o.value, label: o.textContent.trim(), desc: o.dataset.desc || "", group, disabled: o.disabled,
          badge: o.dataset.badge || "" });
      });
    });
    return out;
  }

  function enhance(select) {
    if (!select || select.dataset.ocs || select.hasAttribute("data-native")) return;
    select.dataset.ocs = "1";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ocs-btn " + (select.dataset.ocsClass || "");
    btn.setAttribute("aria-haspopup", "listbox");
    select.classList.add("ocs-native");
    select.insertAdjacentElement("afterend", btn);
    const sync = () => {
      const o = select.options[select.selectedIndex];
      btn.innerHTML = `<span class="ocs-val">${esc(o ? o.textContent.trim() : "")}</span>${CHEVRON}`;
      btn.disabled = select.disabled;
      btn.title = o ? o.textContent.trim() : "";
    };
    sync();
    select.addEventListener("change", sync);
    new MutationObserver(sync).observe(select, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"] });
    // Programmatic value changes (select.value = x) don't fire events: watch for them cheaply.
    let last = select.value;
    setInterval(() => { if (select.value !== last) { last = select.value; sync(); } }, 400);
    btn.addEventListener("click", () => {
      if (btn.classList.contains("ocs-open")) { closeOpen(); return; }
      popover(btn, {
        items: optionItems(select), value: select.value, search: select.options.length > 9 ? true : undefined,
        placeholder: select.dataset.searchPlaceholder || "Search…",
        onPick: (v) => {
          if (select.value !== String(v)) {
            select.value = v;
            last = select.value;
            select.dispatchEvent(new Event("change", { bubbles: true }));
            select.dispatchEvent(new Event("input", { bubbles: true }));
          }
          sync();
          btn.focus();
        },
      });
    });
    btn.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); btn.click(); }
    });
  }

  function enhanceAll(root) {
    (root || document).querySelectorAll("select:not([data-ocs]):not([data-native])").forEach(enhance);
  }

  window.OcSelect = { enhance, enhanceAll, popover, close: closeOpen, esc };
  const start = () => {
    enhanceAll(document);
    new MutationObserver((muts) => {
      for (const m of muts) m.addedNodes.forEach((n) => {
        if (n.nodeType !== 1) return;
        if (n.tagName === "SELECT") enhance(n);
        else if (n.querySelectorAll) enhanceAll(n);
      });
    }).observe(document.body, { childList: true, subtree: true });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
