/* Main window: background jobs panel + companion settings. */
(function () {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ago = (t) => {
    const s = Math.max(0, Date.now() / 1000 - t);
    if (s < 60) return "just now";
    if (s < 3600) return Math.round(s / 60) + " min ago";
    if (s < 86400) return Math.round(s / 3600) + " h ago";
    return new Date(t * 1000).toLocaleDateString();
  };
  const size = (n) => (n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : n > 1024 ? Math.round(n / 1024) + " KB" : n + " B");

  // ------------------------------------------------------------ jobs panel
  const overlay = $("#jobsOverlay");
  const list = $("#jobsList");
  const badge = $("#jobsBadge");
  let jobs = [];
  let open = new Set();
  let details = {};
  let hideTimer = 0;

  const STATUS = {
    queued: ["Queued", "q"], running: ["Working", "run"], needs_you: ["Needs you", "ask"],
    done: ["Done", "ok"], failed: ["Didn't finish", "bad"], stopped: ["Stopped", "off"],
  };

  function openPanel(focusId) {
    clearTimeout(hideTimer);
    overlay.hidden = false;
    requestAnimationFrame(() => overlay.classList.add("open"));
    if (focusId) open.add(focusId);
    refresh().then(() => {
      if (focusId) {
        const el = list.querySelector(`[data-id="${focusId}"]`);
        if (el) el.scrollIntoView({ block: "nearest" });
      }
    });
  }
  function closePanel() {
    overlay.classList.remove("open");
    hideTimer = setTimeout(() => (overlay.hidden = true), 420);
  }
  $("#jobsBtn").addEventListener("click", () => openPanel());
  window.oculizJobs = { open: openPanel, refresh, list: [] };
  $("#closeJobs").addEventListener("click", closePanel);
  overlay.addEventListener("click", (e) => { if (e.target === overlay) closePanel(); });

  async function refresh() {
    try {
      const r = await fetch("/api/agents/jobs");
      jobs = await r.json();
    } catch (e) {
      return;
    }
    for (const id of open) {
      try {
        const r = await fetch("/api/agents/jobs/" + id);
        if (r.ok) details[id] = await r.json();
      } catch (e) { /* ignore */ }
    }
    render();
  }

  function render() {
    const active = jobs.filter((j) => ["running", "queued", "needs_you"].includes(j.status)).length;
    const needs = jobs.filter((j) => j.status === "needs_you").length;
    badge.hidden = !active;
    badge.textContent = needs ? "!" : String(active);
    badge.classList.toggle("ask", !!needs);
    // The same count on Activity in the sidebar (jobs live there now).
    const nb = document.getElementById("navJobsBadge");
    if (nb) { nb.hidden = !active; nb.textContent = needs ? "!" : String(active); nb.classList.toggle("ask", !!needs); }
    window.oculizJobs && (window.oculizJobs.list = jobs);
    if (overlay.hidden) return;
    if (!jobs.length) {
      list.innerHTML = `<div class="jobs-empty"><img src="assets/buddy-ring.png" alt="" /><b>No jobs yet</b>
        <span>Ask Oculiz for something bigger — a report, a deck, a website — and it works on it here while you carry on.</span></div>`;
      return;
    }
    list.innerHTML = jobs.map(renderJob).join("");
  }

  function renderJob(j) {
    const [label, cls] = STATUS[j.status] || [j.status, "q"];
    const d = details[j.id];
    const isOpen = open.has(j.id);
    const plan = (j.plan || []).map((s) => `<li class="${esc(s.status)}">${esc(s.text)}</li>`).join("");
    const files = (j.files || []).map((f) => `<button class="job-file" data-open="${esc(f.path)}" title="${esc(f.path)}">
        <svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>
        <span>${esc(f.name)}</span><small>${size(f.size)}</small></button>`).join("");
    // F40: the trust gate's Confirm card. The summary and lines are written by code
    // from the real arguments; the AI's own description is second and marked as such.
    // Only these buttons answer it (with the card's id); a typed reply never does.
    const c = j.status === "needs_you" && j.confirm ? j.confirm : null;
    const confirmCard = c ? `
      <div class="job-question job-confirm"><b>Oculiz needs your OK</b><p>${esc(c.summary || "")}</p>
        ${(c.lines || []).length ? `<ul class="jc-lines">${c.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : ""}
        ${c.note ? `<p class="jc-source">${esc(c.note)}</p>` : ""}
        ${c.ai_line ? `<p class="jc-ai">The AI's description (may be wrong): ${esc(c.ai_line)}</p>` : ""}
        <div class="job-actions"><button class="ghost-btn" data-cancel="${esc(c.id)}">Cancel</button>
          <button class="ghost-btn primary" data-confirm="${esc(c.id)}">Confirm</button></div></div>` : "";
    const question = c ? confirmCard : j.status === "needs_you" && j.question ? `
      <div class="job-question"><b>Oculiz needs you</b><p>${esc(j.question)}</p>
        <form class="job-reply" data-reply="${esc(j.id)}"><input placeholder="Your answer…" /><button class="ghost-btn">Send</button></form></div>` : "";
    const result = j.result ? `<div class="job-result">${esc(j.result).replace(/\n/g, "<br>")}</div>` : "";
    const error = j.error && j.status !== "done" ? `<div class="job-error">${esc(j.error)}</div>` : "";
    const log = isOpen && d && d.events ? `<ol class="job-log">${d.events.slice(-40).map((e) =>
      `<li class="k-${esc(e.kind)}"><span>${esc(e.text)}</span></li>`).join("")}</ol>` : "";
    const canFollow = ["done", "stopped", "failed"].includes(j.status);
    const actions = `<div class="job-actions">
        ${files || j.status === "done" ? `<button class="ghost-btn" data-folder="${esc(j.id)}">Open folder</button>` : ""}
        ${["running", "queued", "needs_you"].includes(j.status) ? `<button class="ghost-btn" data-stop="${esc(j.id)}">Stop</button>` : ""}
        <button class="ghost-btn subtle" data-toggle="${esc(j.id)}">${isOpen ? "Hide activity" : "Activity"}</button>
      </div>
      ${canFollow ? `<form class="job-reply follow" data-reply="${esc(j.id)}"><input placeholder="Ask for a change or carry on…" /><button class="ghost-btn">Send</button></form>` : ""}`;
    return `<article class="job s-${cls}" data-id="${esc(j.id)}">
      <header><span class="job-status">${label}</span><time>${ago(j.updated || j.created)}</time></header>
      <h4>${esc(j.title)}</h4>
      ${plan ? `<ol class="job-plan">${plan}</ol>` : ""}
      ${question}${result}${error}
      ${files ? `<div class="job-files">${files}</div>` : ""}
      ${actions}${log}
    </article>`;
  }

  list.addEventListener("click", async (e) => {
    const t = e.target.closest("button");
    if (!t) return;
    const id = t.closest(".job")?.dataset.id;
    if (t.dataset.open) {
      await fetch(`/api/agents/jobs/${id}/open`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: t.dataset.open }) });
    } else if (t.dataset.folder) {
      await fetch(`/api/agents/jobs/${id}/open`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    } else if (t.dataset.confirm || t.dataset.cancel) {
      const answer = t.dataset.confirm ? "confirm" : "cancel";
      await fetch(`/api/agents/jobs/${id}/confirm`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: t.dataset.confirm || t.dataset.cancel, answer }) });
      refresh();
    } else if (t.dataset.stop) {
      await fetch(`/api/agents/jobs/${id}/stop`, { method: "POST" });
      refresh();
    } else if (t.dataset.toggle) {
      if (open.has(id)) open.delete(id);
      else open.add(id);
      refresh();
    }
  });
  list.addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target.closest("form[data-reply]");
    if (!form) return;
    const input = form.querySelector("input");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    await fetch(`/api/agents/jobs/${form.dataset.reply}/reply`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    refresh();
  });

  $("#jobNew").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ta = $("#jobTask");
    const task = ta.value.trim();
    if (!task) return;
    const hint = $("#jobHint");
    const r = await fetch("/api/agents/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ task }) });
    if (!r.ok) {
      let msg = "Couldn't start that job.";
      try { msg = (await r.json()).detail || msg; } catch (err) { /* keep default */ }
      hint.textContent = msg;
      hint.classList.add("err");
      return;
    }
    hint.classList.remove("err");
    hint.textContent = "Started — it'll tell you when it's done.";
    ta.value = "";
    refresh();
  });
  $("#jobTask").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("#jobNew").requestSubmit();
    }
  });

  // Live updates.
  (function connect() {
    let es;
    try { es = new EventSource("/api/agents/stream"); } catch (e) { return; }
    let pending = 0;
    es.onmessage = (m) => {
      let ev;
      try { ev = JSON.parse(m.data); } catch (e) { return; }
      if (ev.type === "focus") openPanel(ev.id);
      clearTimeout(pending);
      pending = setTimeout(refresh, 250);
    };
    es.onerror = () => { es.close(); setTimeout(connect, 5000); };
  })();
  refresh();
  setInterval(() => { if (!overlay.hidden) refresh(); }, 15000);

  // ------------------------------------------------------------ companion settings
  const cmp = {
    enabled: $("#cmpEnabled"), provider: $("#cmpVoiceProvider"),
    voice: $("#cmpVoice"), lang: $("#cmpLanguage"), langNote: $("#cmpLanguageNote"), status: $("#cmpStatus"), note: $("#cmpVoiceNote"),
    wake: $("#cmpWake"), convo: $("#cmpConvo"), replies: $("#cmpReplies"), wakeStatus: $("#cmpWakeStatus"),
    orb: $("#cmpOrb"), orbRow: $("#cmpOrbRow"), orbOpen: $("#cmpOrbOpen"), orbReset: $("#cmpOrbReset"),
    background: $("#cmpBackground"), login: $("#cmpLogin"), loginNote: $("#cmpLoginNote"),
  };
  const tauriInvoke = (cmd, args) => {
    try { return window.__TAURI__?.core?.invoke(cmd, args || {}); } catch (e) { return null; }
  };
  const nudgeOverlays = () => {
    // Overlays re-read their config; nudge them now rather than on their next poll.
    try { window.__TAURI__?.event?.emit("oc:settings", {}); } catch (e) { /* not in the app */ }
  };
  const setSeg = (group, value) => group.querySelectorAll("button[data-value]").forEach((b) => {
    b.setAttribute("aria-checked", String(b.dataset.value === value));
  });
  const segValue = (group) => group.querySelector('button[aria-checked="true"]')?.dataset.value;

  function renderWake(c, s) {
    const w = c.wake || {};
    cmp.wakeStatus.classList.toggle("err", !!w.error);
    if (!c.set_up) cmp.wakeStatus.textContent = "Ready once setup is finished";
    else if (!s.wake_word_enabled || !c.enabled) cmp.wakeStatus.innerHTML = "";
    else if (w.error) cmp.wakeStatus.textContent = w.error;
    else if (w.note) cmp.wakeStatus.textContent = w.note;
    else if (w.running) cmp.wakeStatus.innerHTML = `<span class="dot on"></span>Listening`;
    else cmp.wakeStatus.innerHTML = '<span class="dot"></span>Starting…';
  }

  async function loadMics() {
    const sel = document.getElementById("cmpMic"), note = document.getElementById("cmpMicNote");
    if (!sel) return;
    try {
      const d = await (await fetch("/api/companion/mics")).json();
      sel.innerHTML = `<option value="auto">Automatic</option>` + d.items.map((m) =>
        `<option value="${esc(m.name)}">${esc(m.label || m.name)}${m.bluetooth ? " · Bluetooth" : ""}</option>`).join("");
      sel.value = d.items.some((m) => m.name === d.selected) ? d.selected : "auto";
      const bt = d.items.some((m) => m.bluetooth);
      note.textContent = sel.value === "auto"
        ? (d.reason === "avoid-bluetooth" ? `${d.talk_uses} to talk, ${d.wake_uses} for “Hey Oculiz”`
          : d.reason === "bluetooth-only" ? "“Hey Oculiz” is paused: Bluetooth earphones only" : `${d.talk_uses}`)
        : (d.items.find((m) => m.name === sel.value) || {}).bluetooth ? "Earphones drop to call quality while listening" : "";
    } catch (e) { /* backend restarting */ }
  }
  document.getElementById("cmpMic")?.addEventListener("change", async (e) => {
    await fetch("/api/companion/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mic_device: e.target.value }) });
    loadMics();
    setTimeout(loadCompanion, 1500);
  });

  // The languages come from the backend (hearing.choices); the browser knows each one's name.
  async function loadLanguages() {
    let d;
    try { d = await (await fetch("/api/companion/languages")).json(); } catch (e) { return; }  // backend restarting
    const name = (code) => { try { return new Intl.DisplayNames(["en"], { type: "language" }).of(code) || code; } catch (e) { return code; } };
    const label = (i) => i.label || name(i.value);
    const named = d.items.filter((i) => i.label);
    const rest = d.items.filter((i) => !i.label).sort((a, b) => label(a).localeCompare(label(b)));
    cmp.lang.innerHTML = [...named, ...rest].map((i) => `<option value="${esc(i.value)}">${esc(label(i))}</option>`).join("");
    cmp.lang.value = d.selected;
    const now = d.items.find((i) => i.value === d.selected);
    cmp.langNote.textContent = now ? now.hint.replace("{name}", name(now.value)) : "";
  }

  // A Mac asks the user to allow the companion twice: Accessibility (the talk
  // key, clicks, reading buttons) and Screen Recording (seeing the screen).
  // One permission's state: "allowed", "denied" (only the user can change it), "undecided" (macOS can be asked now), or
  // "unknown" for anything else: one Oculiz couldn't read is never shown as refused.
  function permState(v) {
    return v === true || v === "allowed" ? "allowed" : v === false || v === "denied" ? "denied"
      : v === "undecided" ? "undecided" : "unknown";
  }
  function permRow(p, key, title, why) {
    const s = permState(p[key]);
    const btn = s === "allowed" ? '<span class="mp-ok">Allowed</span>'
      : s === "undecided" ? '<button type="button" class="mp-btn" data-askmic="1">Ask macOS now</button>'
      : s === "denied" ? `<button type="button" class="mp-btn" data-pane="${key}">Open System Settings</button>`
      : '<span class="mp-unknown">Couldn\'t check</span>';
    return `<div class="mp-row ${s === "allowed" ? "ok" : s === "unknown" ? "unknown" : ""}"><span class="mp-dot"></span>
      <span class="mp-txt"><b>${title}</b><small>${why}</small></span>${btn}</div>`;
  }

  // A slim bar over the main window while Accessibility or Screen Recording is off, so a missing permission is never
  // silent (live, 20 Dec: Accessibility was off after a rebuild and nothing said so).
  function showPermBanner(p) {
    let bar = document.getElementById("macPermBar");
    const missing = [];
    const axOff = permState(p.accessibility) === "denied";
    if (axOff) missing.push("Accessibility");
    if (permState(p.screen_recording) === "denied") missing.push("Screen Recording");
    if (!missing.length || sessionStorage.getItem("macPermBarOff")) { if (bar) bar.remove(); return; }
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "macPermBar";
      bar.className = "mac-perm-bar";
      document.body.prepend(bar);
    }
    bar.innerHTML = `<span><b>Oculiz can't ${axOff ? "read or click in your apps" : "see your screen"} yet.</b>
      ${missing.join(" and ")} ${missing.length > 1 ? "are" : "is"} off. If Oculiz is already in the list, remove it and add it again.</span>
      <button type="button" class="mp-btn" id="macPermOpen">Open System Settings</button>
      <button type="button" class="mp-btn" id="macPermHide">Not now</button>`;
    bar.querySelector("#macPermOpen").addEventListener("click", async () => {
      await fetch("/api/companion/permissions/open", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pane: axOff ? "accessibility" : "screen_recording" }) });
      setTimeout(loadMacPermissions, 4000);
    });
    bar.querySelector("#macPermHide").addEventListener("click", () => { sessionStorage.setItem("macPermBarOff", "1"); bar.remove(); });
  }
  window.addEventListener("focus", () => { loadMacPermissions(); });
  setTimeout(loadMacPermissions, 800);

  async function loadMacPermissions() {
    const box = document.getElementById("cmpMacPerm");
    if (!box) return;
    let p;
    try { p = await (await fetch("/api/companion/permissions")).json(); } catch (e) { return; }
    if (!p || !p.needed) { box.hidden = true; return; }
    const states = [p.accessibility, p.screen_recording, p.microphone].map(permState);
    const off = states[0] === "denied" || states[1] === "denied";
    const all = states.every((s) => s === "allowed");
    showPermBanner(p);
    box.hidden = false;
    box.innerHTML = `<b class="mp-h">${all ? "macOS permissions: all set" : off ? "Two quick permissions for the companion" : "macOS permissions"}</b>
      ${permRow(p, "accessibility", "Accessibility", "Lets the companion hear Control+O, see your clicks and point at real buttons.")}
      ${permRow(p, "screen_recording", "Screen Recording", "Lets it see your screen when you ask about it. Nothing is recorded.")}
      ${permRow(p, "microphone", "Microphone", "For push-to-talk and “Hey Oculiz”. macOS asks once; the talk key itself needs Accessibility.")}
      ${!off ? "" : '<p class="mp-note">Turn Oculiz on in each list, then quit and reopen Oculiz (macOS applies it on the next start).</p>'}
      <p class="mp-note">After an update, macOS may need these again: if Oculiz stops seeing the screen or can't click, turn Oculiz off and on in each list, then reopen Oculiz.</p>`;
    box.querySelectorAll("[data-askmic]").forEach((b) => b.addEventListener("click", async () => {
      await fetch("/api/companion/permissions/microphone", { method: "POST" });
      setTimeout(loadMacPermissions, 3000);
    }));
    box.querySelectorAll("[data-pane]").forEach((b) => b.addEventListener("click", async () => {
      await fetch("/api/companion/permissions/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pane: b.dataset.pane }) });
      setTimeout(loadMacPermissions, 4000);
    }));
  }
  async function loadCompanion() {
    loadMacPermissions();
    let c, s;
    try {
      c = await (await fetch("/api/companion/config")).json();
      s = await (await fetch("/api/companion/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).json();
    } catch (e) {
      return;
    }
    cmp.enabled.checked = c.enabled_setting !== undefined ? c.enabled_setting : c.enabled;
    loadMics();
    cmp.provider.value = s.companion_voice_provider || "auto";
    loadLanguages();
    // The speaker list follows the voice actually in use.
    const vp = c.voice.provider;
    cmp.voice.dataset.kind = vp;
    if (vp === "openai") {
      cmp.voice.innerHTML = (c.voice.openai_voices || []).map((v) => `<option value="${esc(v)}">${esc(v[0].toUpperCase() + v.slice(1))}</option>`).join("");
      cmp.voice.value = s.companion_voice || "marin";
    } else if (vp === "natural") {
      cmp.voice.innerHTML = (c.voice.natural_voices || []).map((v) => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join("");
      cmp.voice.value = s.natural_voice || "af_heart";
    } else {
      cmp.voice.innerHTML = '<option value="">System default</option>';
    }
    cmp.voice.disabled = vp === "system";
    cmp.wake.checked = s.wake_word_enabled !== false;
    const replies = !!(c.voice && c.voice.replies);
    cmp.replies.checked = replies;
    cmp.convo.checked = s.companion_conversation !== false;
    // the user, 20 Dec: the conversation keeps going with answers on screen too, not only read out
    cmp.convo.disabled = false;
    document.getElementById("cmpConvoRow")?.removeAttribute("aria-disabled");
    cmp.orb.checked = !!(c.orb && c.orb.enabled);
    setSeg(cmp.orbOpen, (c.orb && c.orb.open_on) || "hover");
    cmp.orbRow.setAttribute("aria-disabled", String(!cmp.orb.checked));
    cmp.background.checked = s.run_in_background !== false;
    cmp.login.checked = s.start_at_login !== false;
    showLoginNote();
    renderWake(c, s);
    cmp.status.innerHTML = c.ai
      ? `<span class="dot on"></span>Ready, with <b>${esc(c.ai.tool === "oculiz_ai" ? "Oculiz AI" : c.ai.model)}</b>`
        + (c.ai.tool === "oculiz_ai" && window.oculizOwnKeys ? ` · <a href="#" id="cmpBoost">Add a free Google key</a>` : "")
      : window.oculizOwnKeys
        ? `<span class="dot"></span><a href="#" data-goto="ai">Connect an AI</a> to switch the companion on`
        : `<span class="dot"></span><a href="#" data-goto="account">Sign in</a> to switch the companion on`;
    document.getElementById("cmpBoost")?.addEventListener("click", (e) => { e.preventDefault(); window.OculizOnboarding?.boost(); });
    cmp.note.textContent = !replies ? "Replies are off" : vp === "openai" ? "OpenAI" : vp === "natural" ? "Works offline" : "";
  }
  async function saveCompanion(extra) {
    await fetch("/api/companion/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        companion_enabled: cmp.enabled.checked,
        companion_voice_provider: cmp.provider.value,
        ...(cmp.voice.dataset.kind === "openai" ? { companion_voice: cmp.voice.value } : {}),
        ...(cmp.voice.dataset.kind === "natural" ? { natural_voice: cmp.voice.value } : {}),
        ...(cmp.lang.value ? { companion_language: cmp.lang.value } : {}),  // empty: the list never loaded
        wake_word_enabled: cmp.wake.checked,
        companion_conversation: cmp.convo.checked,
        companion_voice_replies: cmp.replies.checked,
        orb_enabled: cmp.orb.checked, orb_open_on: segValue(cmp.orbOpen) || "hover",
        run_in_background: cmp.background.checked, start_at_login: cmp.login.checked,
        ...(extra || {}),
      }),
    });
    nudgeOverlays();
    await loadCompanion();
    // The wake listener takes a moment to open the mic: show its real state.
    if (cmp.wake.checked) setTimeout(loadCompanion, 1500);
  }
  [cmp.enabled, cmp.replies, cmp.provider, cmp.voice, cmp.lang, cmp.wake, cmp.convo, cmp.orb, cmp.background].forEach((el) => el.addEventListener("change", () => saveCompanion()));
  // F28: what macOS says about the login item (approval needed, too old).
  async function showLoginNote() {
    let status = null;
    try { status = await tauriInvoke("autostart_status"); } catch (e) { status = null; }
    const t = window.OculizLoginNote ? window.OculizLoginNote.text(status, cmp.login.checked) : "";
    cmp.loginNote.textContent = t;
    cmp.loginNote.hidden = !t;
  }
  cmp.login.addEventListener("change", async () => {
    await saveCompanion();
    try { await tauriInvoke("set_autostart", { enabled: cmp.login.checked }); } catch (e) { /* logged by the shell */ }
    showLoginNote();
  });
  [cmp.orbOpen].forEach((group) => group.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-value]");
    if (!b || b.getAttribute("aria-checked") === "true") return;
    setSeg(group, b.dataset.value);
    saveCompanion();
  }));
  cmp.orbReset.addEventListener("click", async () => {
    await fetch("/api/companion/orb/reset", { method: "POST" });
    nudgeOverlays();
    cmp.orbReset.textContent = "Done";
    setTimeout(() => { cmp.orbReset.textContent = "Reset position"; }, 1600);
  });
  cmp.status.addEventListener("click", (e) => {
    const a = e.target.closest("[data-goto]");
    if (!a) return;
    e.preventDefault();
    document.querySelector(`.settings-nav-item[data-panel="${a.dataset.goto}"]`)?.click();
  });
  document.querySelectorAll('.settings-nav-item:is([data-panel="companion"], [data-panel="voice"], [data-panel="appearance"])')
    .forEach((b) => b.addEventListener("click", loadCompanion));
  loadCompanion();
})();
