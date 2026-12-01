/* Connect AI — pick an AI (search or browse), pick its model, paste a key,
 * Connect. The key is checked with the provider before it's saved, so the
 * screen says "Connected" only when it really works. "Get key" opens the
 * provider's own key page. Connected AIs are listed below with their model
 * (changeable), masked key, and Replace / Remove.
 */
(function () {
  "use strict";

  const esc = (s) => window.OcSelect.esc(s);
  const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const ICONS = {
    eye: '<svg viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
    eyeOff: '<svg viewBox="0 0 24 24"><path d="M3 3l18 18M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.8 8.4 2 12 2 12s3.6 7 10 7a9.6 9.6 0 0 0 4.4-1"/></svg>',
    ext: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/></svg>',
    check: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.2 4.2L19 7"/></svg>',
    search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>',
    chev: '<svg class="ocs-chev" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>',
  };

  let state = { providers: [], store: "", draft: null, modelsCache: {}, ollama: null };

  /* Real logos (frontend/assets/ai, LobeHub Icons, MIT). */
  const PROVIDER_ICON = {
    openrouter: "openrouter", openai: "openai", anthropic: "claude-color", google: "gemini-color", groq: "groq",
    xai: "grok", perplexity: "perplexity-color", mistral: "mistral-color", deepseek: "deepseek-color", ollama: "ollama",
  };
  // OpenRouter-style "vendor/model" prefixes.
  const VENDOR_ICON = {
    anthropic: "claude-color", openai: "openai", google: "gemini-color", "x-ai": "grok", xai: "grok",
    "meta-llama": "meta-color", meta: "meta-color", mistralai: "mistral-color", deepseek: "deepseek-color",
    qwen: "qwen-color", alibaba: "qwen-color", moonshotai: "kimi-color", cohere: "cohere-color", nvidia: "nvidia-color",
    microsoft: "microsoft-color", "z-ai": "zhipu-color", thudm: "zhipu-color", zhipu: "zhipu-color", minimax: "minimax-color",
    bytedance: "bytedance-color", baidu: "baidu-color", perplexity: "perplexity-color", ai21: "ai21",
    inflection: "inflection", nousresearch: "nousresearch", openrouter: "openrouter",
  };
  // Model-name keywords (direct keys, and Groq/Ollama-hosted open models).
  const NAME_ICON = [
    [/claude/, "claude-color"], [/(^|[^a-z])(gpt|o1|o3|o4|chatgpt|davinci)([^a-z]|$)|gpt-oss/, "openai"],
    [/gemini|gemma/, "gemini-color"], [/grok/, "grok"], [/llama/, "meta-color"], [/qwen|qwq/, "qwen-color"],
    [/kimi|moonshot/, "kimi-color"], [/deepseek/, "deepseek-color"], [/sonar|perplexity/, "perplexity-color"],
    [/mistral|mixtral|ministral|codestral|pixtral|magistral|devstral/, "mistral-color"], [/glm/, "zhipu-color"],
    [/minimax/, "minimax-color"], [/command/, "cohere-color"], [/nemotron/, "nvidia-color"], [/phi-?\d/, "microsoft-color"],
    [/hermes/, "nousresearch"],
  ];
  const iconUrl = (name) => `assets/ai/${name}.svg`;
  function modelIcon(providerId, model) {
    const id = String(model || "").toLowerCase();
    const vendor = id.includes("/") ? id.split("/")[0] : "";
    if (vendor && VENDOR_ICON[vendor]) return VENDOR_ICON[vendor];
    for (const [re, icon] of NAME_ICON) if (re.test(id)) return icon;
    return PROVIDER_ICON[providerId] || "";
  }
  const imgTile = (icon, size) => `<span class="cx-logo img${size ? " " + size : ""}"><img src="${esc(iconUrl(icon))}" alt="" draggable="false" /></span>`;
  const logo = (p, size) => (PROVIDER_ICON[p.id]
    ? imgTile(PROVIDER_ICON[p.id], size)
    : `<span class="cx-logo${size ? " " + size : ""}" style="--c:${esc(p.color)}">${esc(p.mark)}</span>`);
  const modelLogo = (providerId, model, size) => { const i = modelIcon(providerId, model); return i ? imgTile(i, size || "xs") : ""; };

  /** "anthropic/claude-haiku-5.5:free" -> "Claude Haiku 5.5"; ids stay searchable. */
  function prettyModel(model) {
    let s = String(model || "").split("/").pop().replace(/:free$|:beta$|:extended$/, "");
    const words = s.split(/[-_ ]+/).filter(Boolean);
    const out = [];
    for (let i = 0; i < words.length; i++) {
      const w = words[i];
      const lw = w.toLowerCase();
      if (lw === "gpt" && words[i + 1]) { out.push("GPT-" + words[++i]); continue; }
      if (/^o\d/.test(lw) || /^\d/.test(w) || /^v\d/.test(lw)) { out.push(w); continue; }
      if (["ai", "glm", "oss", "vl", "it", "r1", "v3", "4o", "mini"].includes(lw)) { out.push(lw === "mini" ? "Mini" : w.toUpperCase()); continue; }
      out.push(w.charAt(0).toUpperCase() + w.slice(1));
    }
    return out.join(" ")
      .replace(/\b\d{8}\b/, "")                      // drop date stamps
      .replace(/\b(\d) (\d)\b/g, "$1.$2")           // "4 5" -> "4.5"
      .replace(/\b(\d+(?:\.\d+)?)b\b/gi, "$1B")      // "70b" -> "70B"
      .replace(/GPT-oss/i, "GPT-OSS").replace(/\bDeepseek\b/g, "DeepSeek").replace(/\bQwq\b/g, "QwQ")
      .replace(/\s+/g, " ").trim() || model;
  }

  async function load() {
    try {
      const r = await fetch("/api/ai/catalog");
      const d = await r.json();
      state.providers = d.providers || [];
      state.store = d.store || "";
    } catch (e) { /* backend restarting */ }
    try {
      const caps = await (await fetch("/api/capabilities")).json();
      state.ollama = caps.ollama || null;
    } catch (e) { /* ignore */ }
  }

  function providerItems() {
    return state.providers.map((p) => ({
      value: p.id, label: p.name, desc: p.tagline, icon: logo(p, "sm"), keywords: p.aliases,
      badge: p.connected ? "Connected" : p.recommended ? "Recommended" : p.free ? "Free tier" : "",
      badgeKind: p.connected ? "ok" : p.free ? "free" : "rec",
      group: p.connected ? "Connected" : "Available",
    })).sort((a, b) => (a.group === b.group ? 0 : a.group === "Connected" ? -1 : 1));
  }

  async function modelsFor(id, force) {
    if (!force && state.modelsCache[id]) return state.modelsCache[id];
    try {
      const d = await (await fetch(`/api/ai/models/${encodeURIComponent(id)}`)).json();
      state.modelsCache[id] = d.models || [];
    } catch (e) {
      state.modelsCache[id] = [];
    }
    return state.modelsCache[id];
  }

  function modelItems(p, models) {
    const picks = new Set(p.models || []);
    return models.map((m) => ({
      value: m, label: prettyModel(m), desc: m, icon: modelLogo(p.id, m, "sm"),
      keywords: [m, prettyModel(m)], badge: /:free$/.test(m) ? "Free" : "", badgeKind: "free",
      group: picks.has(m) ? "Suggested" : "All models",
    }));
  }

  /* ------------------------------------------------------------ rendering */
  function render(root) {
    const connected = state.providers.filter((p) => p.connected);
    const d = state.draft;
    const p = d && state.providers.find((x) => x.id === d.id);
    const ollama = state.ollama;

    root.innerHTML = `
      <div class="cx-add">
        <div class="cx-add-head">
          <div><h4>Add an AI</h4><p>Search for your AI or pick from the list, paste its key, and connect.</p></div>
        </div>
        <button type="button" class="cx-picker" data-act="pick-provider">
          ${p ? logo(p) : `<span class="cx-logo ghost">${ICONS.search}</span>`}
          <span class="cx-picker-text">${p ? `<b>${esc(p.name)}</b><span>${esc(p.tagline)}</span>` : `<b>Choose an AI…</b><span>OpenRouter, OpenAI, Claude, Gemini, Groq, Grok, Perplexity…</span>`}</span>
          ${ICONS.chev}
        </button>
        ${p ? `
        <div class="cx-form">
          <label class="cx-field"><span>Model</span>
            <button type="button" class="cx-picker small" data-act="pick-model">
              ${d.model ? modelLogo(p.id, d.model) : ""}
              <span class="cx-picker-text"><b>${esc(d.model ? prettyModel(d.model) : "Choose a model")}</b></span>${ICONS.chev}
            </button>
          </label>
          <label class="cx-field"><span>API key</span>
            <div class="cx-key">
              <input type="${d.show ? "text" : "password"}" class="cx-key-input" placeholder="${esc(p.key_hint ? "Paste your key (" + p.key_hint + ")" : "Paste your key")}" value="${esc(d.key || "")}" spellcheck="false" autocomplete="off" />
              <button type="button" class="cx-icon" data-act="toggle-show" title="${d.show ? "Hide" : "Show"} key">${d.show ? ICONS.eyeOff : ICONS.eye}</button>
            </div>
          </label>
          <p class="cx-note ${p.free ? "free" : ""}">${esc(p.note)}</p>
          <div class="cx-actions">
            <button type="button" class="ghost-btn cx-getkey" data-act="get-key">${ICONS.ext} Get key</button>
            <button type="button" class="cx-connect${d.busy ? " busy" : ""}${d.done ? " done" : ""}" data-act="connect" ${d.busy ? "disabled" : ""}>
              <span class="lbl">${d.done ? "Connected" : d.busy ? "Checking key…" : p.connected ? "Replace key" : "Connect"}</span>${d.done ? ICONS.check : ""}
            </button>
          </div>
          ${d.error ? `<p class="cx-error">${esc(d.error)}</p>` : ""}
        </div>` : ""}
      </div>

      <div class="cx-list-head">
        <h4>Your AIs</h4>
        <span class="muted">${connected.length ? `${connected.length} connected · keys stay in ${esc(state.store)} on this PC` : "None connected yet"}</span>
      </div>
      <div class="cx-list">
        ${connected.map((c) => `
          <div class="cx-card" data-id="${esc(c.id)}">
            ${logo(c)}
            <div class="cx-card-main">
              <div class="cx-card-top"><b>${esc(c.name)}</b><span class="cx-dot"></span><span class="cx-mask">${esc(c.masked)}</span></div>
              <button type="button" class="cx-model" data-act="card-model">${c.model ? modelLogo(c.id, c.model, "xxs") : ""}${esc(c.model ? prettyModel(c.model) : "Default model")}${ICONS.chev}</button>
            </div>
            <div class="cx-card-actions">
              <button type="button" class="ghost-btn" data-act="replace">Replace key</button>
              <button type="button" class="ghost-btn danger" data-act="remove">Remove</button>
            </div>
          </div>`).join("")}
        ${ollama ? `
          <div class="cx-card local${ollama.connected ? "" : " off"}">
            ${imgTile("ollama")}
            <div class="cx-card-main">
              <div class="cx-card-top"><b>Ollama</b><span class="cx-pill">On this PC · free · offline</span></div>
              <span class="cx-sub">${ollama.connected ? `${(ollama.models || []).length} local model${(ollama.models || []).length === 1 ? "" : "s"} ready` : ollama.server_running ? "Running, but no models pulled yet" : "Not installed"}</span>
            </div>
            <div class="cx-card-actions">
              <button type="button" class="ghost-btn" data-act="ollama">${ollama.server_running ? "Browse models" : "Install"}</button>
            </div>
          </div>` : ""}
        ${!connected.length ? `<div class="cx-empty">Connect any one AI above and Oculiz is ready. Not sure which? <a href="#" data-act="choose-openrouter">OpenRouter</a> gives one key for almost every model, or <a href="#" data-act="choose-google">Gemini</a> and <a href="#" data-act="choose-groq">Groq</a> have free tiers.</div>` : ""}
      </div>`;
    wire(root);
  }

  function choose(id, root) {
    const p = state.providers.find((x) => x.id === id);
    state.draft = { id, model: p.model || (p.models || [])[0] || "", key: "", show: false };
    render(root);
    modelsFor(id).then((models) => {
      if (state.draft && state.draft.id === id && !state.draft.model && models.length) {
        state.draft.model = models[0];
        render(root);
      }
    });
    const input = root.querySelector(".cx-key-input");
    if (input) setTimeout(() => input.focus(), 60);
  }

  function wire(root) {
    root.querySelectorAll("[data-act]").forEach((el) => el.addEventListener("click", (e) => onAct(e, el, root)));
    const input = root.querySelector(".cx-key-input");
    if (input) {
      input.addEventListener("input", () => { state.draft.key = input.value; if (state.draft.error) { state.draft.error = ""; render(root); root.querySelector(".cx-key-input").focus(); } });
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); connect(root); } });
    }
  }

  async function onAct(e, el, root) {
    const act = el.dataset.act;
    e.preventDefault();
    const card = el.closest(".cx-card");
    const cardP = card && state.providers.find((x) => x.id === card.dataset.id);
    if (act === "pick-provider") {
      window.OcSelect.popover(el, {
        items: providerItems(), value: state.draft && state.draft.id, search: true, wide: true, minWidth: 380,
        placeholder: "Search AI (e.g. ChatGPT, Claude, Gemini)…", onPick: (v) => choose(v, root),
      });
    } else if (act === "pick-model") {
      const p = state.providers.find((x) => x.id === state.draft.id);
      const models = await modelsFor(p.id);
      window.OcSelect.popover(el, {
        items: modelItems(p, models.length ? models : p.models), value: state.draft.model, search: true, minWidth: 320,
        placeholder: "Search models…", onPick: (v) => { state.draft.model = v; render(root); },
      });
    } else if (act === "toggle-show") {
      state.draft.show = !state.draft.show;
      render(root);
      root.querySelector(".cx-key-input").focus();
    } else if (act === "get-key") {
      const p = state.providers.find((x) => x.id === state.draft.id);
      await post("/api/open-external", { url: p.key_url });
    } else if (act === "connect") {
      connect(root);
    } else if (act === "card-model" && cardP) {
      const models = await modelsFor(cardP.id, true);
      window.OcSelect.popover(el, {
        items: modelItems(cardP, models.length ? models : cardP.models), value: cardP.model, search: true, minWidth: 320,
        placeholder: "Search models…",
        onPick: async (v) => { await post("/api/ai/model", { provider: cardP.id, model: v }); await refresh(root); },
      });
    } else if (act === "replace" && cardP) {
      choose(cardP.id, root);
      root.querySelector(".cx-add").scrollIntoView({ behavior: "smooth", block: "nearest" });
    } else if (act === "remove" && cardP) {
      if (!(await window.oculizDialog.confirm({ title: `Remove your ${cardP.name} key?`, message: "Oculiz will stop using it. You can add it again any time.", confirmText: "Remove key", danger: true }))) return;
      await fetch(`/api/keys/${encodeURIComponent(cardP.id)}`, { method: "DELETE" });
      await refresh(root, true);
    } else if (act === "ollama") {
      await post("/api/open-external", { url: state.ollama && state.ollama.server_running ? "https://ollama.com/search" : "https://ollama.com/download" });
    } else if (act.startsWith("choose-")) {
      choose(act.slice(7), root);
    }
  }

  async function connect(root) {
    const d = state.draft;
    if (!d || d.busy) return;
    const p = state.providers.find((x) => x.id === d.id);
    if (!d.key || !d.key.trim()) { d.error = `Paste your ${p.name} key first — or click Get key to make one.`; render(root); return; }
    d.busy = true; d.error = ""; render(root);
    let res, body;
    try {
      res = await post("/api/ai/connect", { provider: d.id, api_key: d.key.trim(), model: d.model });
      body = await res.json().catch(() => ({}));
    } catch (err) {
      d.busy = false; d.error = "Couldn't reach Oculiz's backend. Is the app still running?"; render(root); return;
    }
    d.busy = false;
    if (!res.ok) {
      d.error = (body && (typeof body.detail === "string" ? body.detail : "")) || `Couldn't connect (HTTP ${res.status}).`;
      render(root);
      return;
    }
    state.modelsCache[d.id] = body.models || [];
    d.done = true; d.key = ""; render(root);
    setTimeout(async () => {
      state.draft = null;
      await refresh(root, true);
    }, 1200);
  }

  async function refresh(root, all) {
    await load();
    render(root);
    if (all && typeof window.oculizRefreshCapabilities === "function") window.oculizRefreshCapabilities();
  }

  window.OculizConnect = {
    async mount(root) {
      if (!root) return;
      if (!state.providers.length) root.innerHTML = '<div class="cx-loading">Loading…</div>';
      await load();
      render(root);
    },
  };
})();
