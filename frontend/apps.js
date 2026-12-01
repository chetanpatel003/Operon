/* Connect Apps — one Connect button per app.
 *
 * Connect opens the app's own sign-in page in the browser (hosted by
 * Composio, the service that keeps the sign-ins); this screen then waits and
 * flips to "Connected" by itself. Connected apps can be used by Oculiz's
 * jobs and companion; Oculiz always asks before sending or changing anything.
 */
(function () {
  "use strict";

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const SVG = {
    search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>',
    check: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.2 4.2L19 7"/></svg>',
    plug: '<svg viewBox="0 0 24 24"><path d="M9 2v5M15 2v5M6 7h12v4a6 6 0 0 1-12 0zM12 17v5"/></svg>',
    ext: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/></svg>',
    warn: '<svg viewBox="0 0 24 24"><path d="M12 3l10 18H2zM12 10v5M12 18h.01"/></svg>',
    x: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  };
  const WAIT_MS = 3 * 60 * 1000;

  const state = {
    root: null, mode: "none", apps: [], categories: [], error: "", filter: "All", query: "", more: [],
    pending: {}, errors: {}, setupOpen: false, setup: { key: "", busy: false, error: "" }, searching: false,
  };

  async function load(force) {
    try {
      const d = await (await fetch("/api/apps" + (force ? "?refresh=1" : ""))).json();
      state.mode = d.mode || "none";
      state.apps = d.apps || [];
      state.categories = d.categories || [];
      state.error = d.error || "";
    } catch (e) {
      state.error = "Couldn't reach Oculiz's backend.";
    }
  }

  /* ------------------------------------------------------------ rendering */
  function tile(a) {
    const pending = state.pending[a.slug];
    const err = state.errors[a.slug];
    let btn;
    if (pending) {
      btn = `<button type="button" class="ax-btn waiting" data-act="cancel" title="Stop waiting"><span class="ax-spin"></span>Waiting for sign-in…</button>`;
    } else if (a.needs_reconnect) {
      btn = `<button type="button" class="ax-btn warn" data-act="connect">${SVG.warn}Reconnect</button>`;
    } else if (a.connected) {
      btn = `<button type="button" class="ax-btn on" data-act="disconnect"><span class="lbl-on">${SVG.check}Connected</span><span class="lbl-off">Disconnect</span></button>`;
    } else if (state.mode === "pro") {
      btn = `<button type="button" class="ax-btn pro" data-act="connect" title="Part of Oculiz Pro">Pro</button>`;
    } else {
      btn = `<button type="button" class="ax-btn" data-act="connect">Connect</button>`;
    }
    return `<div class="ax-tile${a.connected ? " is-on" : ""}${pending ? " is-wait" : ""}" data-slug="${esc(a.slug)}">
      <span class="ax-logo">${a.logo ? `<img src="${esc(a.logo)}" alt="" loading="lazy" draggable="false" />` : esc((a.name || "?").slice(0, 1))}</span>
      <div class="ax-meta"><b>${esc(a.name)}</b><span>${esc(a.description || "")}</span>
        ${err ? `<em class="ax-err">${esc(err)}</em>` : ""}</div>
      ${btn}
    </div>`;
  }

  function visibleApps() {
    const q = state.query.trim().toLowerCase();
    return state.apps.filter((a) => (state.filter === "All" || (state.filter === "Connected" ? a.connected : a.category === state.filter))
      && (!q || [a.name, a.slug, a.description, a.category].some((t) => String(t || "").toLowerCase().includes(q))));
  }

  function proCard() {
    if (state.mode !== "pro") return "";
    return `<div class="ax-setup ax-pro${state.proFlash ? " flash" : ""}">
      <div class="ax-setup-head">
        <span class="ax-setup-icon">${SVG.plug}</span>
        <div><b>Connect Apps is part of Oculiz Pro</b>
          <span>Let Oculiz read, write and act in Gmail, Calendar, Slack, Notion and 80+ more apps. Pro is coming soon.</span></div>
        <span class="ax-pro-badge">Pro</span>
      </div>
    </div>`;
  }

  function setupCard() {
    if (state.mode !== "none") return "";
    const s = state.setup;
    return `<div class="ax-setup${state.setupOpen ? " open" : ""}">
      <div class="ax-setup-head">
        <span class="ax-setup-icon">${SVG.plug}</span>
        <div><b>App connections aren't switched on in this copy yet</b>
          <span>In the released Oculiz this just works. On a developer copy, add the app-connection key once.</span></div>
        <button type="button" class="ghost-btn" data-act="setup-toggle">${state.setupOpen ? "Close" : "Set up"}</button>
      </div>
      ${state.setupOpen ? `<div class="ax-setup-body">
        <p>Oculiz connects apps through <b>Composio</b> (the same service HeyClicky uses). Create a free account,
          copy your project's API key and paste it here. It's checked, then kept in Windows Credential Manager.</p>
        <div class="ax-setup-row">
          <input type="password" class="ax-key" placeholder="Composio API key" value="${esc(s.key)}" spellcheck="false" autocomplete="off" />
          <button type="button" class="ghost-btn" data-act="setup-getkey">${SVG.ext} Get key</button>
          <button type="button" class="cx-connect${s.busy ? " busy" : ""}" data-act="setup-save" ${s.busy ? "disabled" : ""}><span class="lbl">${s.busy ? "Checking…" : "Save"}</span></button>
        </div>
        ${s.error ? `<p class="cx-error">${esc(s.error)}</p>` : ""}
      </div>` : ""}
    </div>`;
  }

  function render() {
    const root = state.root;
    if (!root) return;
    const focused = document.activeElement && document.activeElement.classList.contains("ax-q");
    const caret = focused ? document.activeElement.selectionStart : null;
    const apps = visibleApps();
    const connected = state.apps.filter((a) => a.connected);
    const chips = ["All", ...(connected.length ? ["Connected"] : []), ...state.categories];
    const groups = [];
    if (state.filter === "All" && !state.query.trim()) {
      if (connected.length) groups.push(["Connected", connected]);
      for (const c of state.categories) {
        const list = apps.filter((a) => a.category === c && !a.connected);
        if (list.length) groups.push([c, list]);
      }
    } else {
      groups.push([state.query.trim() ? "Results" : state.filter, apps]);
    }
    if (state.more.length) groups.push(["More apps", state.more]);

    root.innerHTML = `
      ${proCard()}
      ${setupCard()}
      ${state.error ? `<div class="ax-banner">${SVG.warn}<span>${esc(state.error)}</span><button type="button" class="ghost-btn" data-act="retry">Try again</button></div>` : ""}
      <div class="ax-toolbar">
        <label class="ax-search">${SVG.search}<input type="text" class="ax-q" placeholder="Search apps (Gmail, Slack, Notion…)" value="${esc(state.query)}" spellcheck="false" />
          ${state.searching ? '<span class="ax-spin"></span>' : ""}</label>
        <span class="ax-count">${connected.length ? `<b>${connected.length}</b> connected` : `${state.apps.length} apps`}</span>
      </div>
      <div class="ax-chips">${chips.map((c) => `<button type="button" class="ax-chip${c === state.filter ? " on" : ""}" data-chip="${esc(c)}">${esc(c)}</button>`).join("")}</div>
      ${groups.map(([title, list]) => `
        <section class="ax-group">
          <h5>${esc(title)}${title === "More apps" ? ' <span class="muted">from the full catalogue</span>' : ""}</h5>
          <div class="ax-grid">${list.map(tile).join("")}</div>
        </section>`).join("")}
      ${!groups.some((g) => g[1].length) ? `<div class="ax-empty">No apps match “${esc(state.query)}”.${state.mode === "none" ? "" : " Try another name."}</div>` : ""}
      <p class="ax-foot">Sign-ins are handled by each app and kept by Composio — Oculiz never sees your passwords. Oculiz asks before it sends, posts or changes anything in your apps.</p>`;
    wire();
    if (focused) {
      const q = root.querySelector(".ax-q");
      q.focus();
      if (caret != null) q.setSelectionRange(caret, caret);
    }
  }

  /* ------------------------------------------------------------ actions */
  let searchTimer = 0;
  function wire() {
    const root = state.root;
    root.querySelectorAll("[data-act]").forEach((el) => el.addEventListener("click", (e) => onAct(e, el)));
    root.querySelectorAll("[data-chip]").forEach((el) => el.addEventListener("click", () => { state.filter = el.dataset.chip; render(); }));
    const q = root.querySelector(".ax-q");
    q.addEventListener("input", () => {
      state.query = q.value;
      state.more = [];
      render();
      clearTimeout(searchTimer);
      if (q.value.trim().length >= 2 && state.mode !== "none" && state.mode !== "pro") {
        searchTimer = setTimeout(() => searchMore(q.value.trim()), 400);
      }
    });
    const key = root.querySelector(".ax-key");
    if (key) {
      key.addEventListener("input", () => { state.setup.key = key.value; });
      key.addEventListener("keydown", (e) => { if (e.key === "Enter") saveSetup(); });
    }
  }

  async function searchMore(query) {
    state.searching = true;
    render();
    try {
      const d = await (await fetch("/api/apps/search?q=" + encodeURIComponent(query))).json();
      if (state.query.trim() === query) state.more = d.apps || [];
    } catch (e) { /* offline */ }
    state.searching = false;
    render();
  }

  function findApp(slug) {
    return state.apps.find((a) => a.slug === slug) || state.more.find((a) => a.slug === slug);
  }

  async function onAct(e, el) {
    e.preventDefault();
    const act = el.dataset.act;
    const slug = el.closest(".ax-tile") && el.closest(".ax-tile").dataset.slug;
    if (act === "connect") return connect(slug);
    if (act === "cancel") { delete state.pending[slug]; render(); return; }
    if (act === "disconnect") return disconnect(slug);
    if (act === "retry") { await load(true); render(); return; }
    if (act === "setup-toggle") { state.setupOpen = !state.setupOpen; render(); if (state.setupOpen) setTimeout(() => state.root.querySelector(".ax-key")?.focus(), 30); return; }
    if (act === "setup-getkey") { await post("/api/open-external", { url: "https://platform.composio.dev/" }); return; }
    if (act === "setup-save") return saveSetup();
  }

  async function connect(slug) {
    if (state.mode === "pro") {
      state.proFlash = true;
      render();
      state.root.querySelector(".ax-pro")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      setTimeout(() => { state.proFlash = false; render(); }, 900);
      return;
    }
    if (state.mode === "none") {
      state.setupOpen = true;
      render();
      state.root.querySelector(".ax-setup")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    delete state.errors[slug];
    state.pending[slug] = Date.now();
    render();
    let res, body;
    try {
      res = await post(`/api/apps/${encodeURIComponent(slug)}/connect`);
      body = await res.json().catch(() => ({}));
    } catch (err) {
      res = { ok: false };
      body = { detail: "Couldn't reach Oculiz's backend." };
    }
    if (!res.ok) {
      delete state.pending[slug];
      state.errors[slug] = (body && typeof body.detail === "string" && body.detail) || "Couldn't start the sign-in.";
      render();
      return;
    }
    poll();
  }

  let pollTimer = 0;
  function poll() {
    clearTimeout(pollTimer);
    if (!Object.keys(state.pending).length) return;
    pollTimer = setTimeout(async () => {
      await load(true);
      const now = Date.now();
      for (const slug of Object.keys(state.pending)) {
        const a = findApp(slug);
        if (a && a.connected) delete state.pending[slug];
        else if (now - state.pending[slug] > WAIT_MS) {
          delete state.pending[slug];
          state.errors[slug] = "Didn't see the sign-in finish. Try Connect again.";
        }
      }
      render();
      poll();
    }, 3000);
  }

  async function disconnect(slug) {
    const a = findApp(slug);
    if (!(await window.oculizDialog.confirm({ title: `Disconnect ${a ? a.name : "this app"}?`, message: "Oculiz will stop being able to use it. You can connect it again any time.", confirmText: "Disconnect", danger: true }))) return;
    const res = await post(`/api/apps/${encodeURIComponent(slug)}/disconnect`);
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      state.errors[slug] = (typeof body.detail === "string" && body.detail) || "Couldn't disconnect.";
    }
    await load(true);
    render();
  }

  async function saveSetup() {
    const s = state.setup;
    if (!s.key.trim()) { s.error = "Paste the key first."; render(); return; }
    s.busy = true; s.error = ""; render();
    const res = await post("/api/apps/setup", { api_key: s.key.trim() }).catch(() => null);
    const body = res ? await res.json().catch(() => ({})) : {};
    s.busy = false;
    if (!res || !res.ok) {
      s.error = (body && typeof body.detail === "string" && body.detail) || "Couldn't save the key.";
      render();
      return;
    }
    s.key = "";
    state.setupOpen = false;
    await load(true);
    render();
  }

  // Coming back from the browser after signing in: check right away.
  window.addEventListener("focus", () => {
    if (state.root && Object.keys(state.pending).length) { clearTimeout(pollTimer); pollTimer = setTimeout(poll, 0); }
  });

  window.OculizApps = {
    async mount(root) {
      if (!root) return;
      state.root = root;
      if (!state.apps.length) root.innerHTML = '<div class="cx-loading">Loading…</div>';
      await load(false);
      render();
    },
  };
})();
