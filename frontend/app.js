(function () {
"use strict";
const $ = (sel) => document.querySelector(sel);

function debugLog(event, data) {
  fetch("/api/debug/log", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source: "main", event, ...(data || {}) }),
  }).catch(() => {});
}
window.addEventListener("error", (e) => debugLog("window error", { message: e.message, file: e.filename, line: e.lineno }));
window.addEventListener("unhandledrejection", (e) => debugLog("unhandled rejection", { reason: String(e.reason) }));
document.addEventListener("pointerdown", (e) => {
  if (e.target.closest("#widgetStop, #widgetExit, #screenShareBtn")) {
    debugLog("pointerdown", { target: e.target.id || e.target.closest("button")?.id || e.target.tagName, x: e.clientX, y: e.clientY });
  }
}, true);

const els = {
  app: $("#app"),
  thread: $("#thread"),
  emptyState: $("#emptyState"),
  starterChips: $("#starterChips"),
  transcript: $("#transcript"),
  ctxPasted: $("#ctxPasted"),
  fileInput: $("#fileInput"),
  attachmentChips: $("#attachmentChips"),
  voiceSelect: $("#voiceSelect"),
  voiceRateSelect: $("#voiceRateSelect"),
  voiceTestBtn: $("#voiceTestBtn"),
  hotkeyRow: $(".hotkey-row"),
  hotkeyDisplay: $("#hotkeyDisplay"),
  hotkeyChangeBtn: $("#hotkeyChangeBtn"),
  hotkeyHint: $("#hotkeyHint"),
  hotkeyError: $("#hotkeyError"),
  toolOverride: $("#toolOverride"),
  modelOverride: $("#modelOverride"),
  dryRun: $("#dryRun"),
  sendBtn: $("#sendBtn"),
  contextToggle: $("#contextToggle"),
  tuneToggle: $("#tuneToggle"),
  composerChiprow: $("#composerChiprow"),
  composerAdvanced: $("#composerAdvanced"),
  connectedSummary: $("#connectedSummary"),
  settingsBtn: $("#settingsBtn"),
  backToChat: $("#backToChat"),
  chatView: $("#chatView"),
  settingsView: $("#settingsView"),
  screenShareBtn: $("#screenShareBtn"),
  activityBtn: $("#activityBtn"),
  activityOverlay: $("#activityOverlay"),
  closeActivity: $("#closeActivity"),
  logsList: $("#logsList"),
  providerList: $("#providerList"),
  proStatus: $("#proStatus"),
  appList: $("#appList"),
  authProviderList: $("#authProviderList"),
  authProviderAdvanced: $("#authProviderAdvanced"),
  accountStatus: $("#accountStatus"),
  authOverlay: $("#authOverlay"),
  closeAuth: $("#closeAuth"),
  authError: $("#authError"),
  authGoogleBtn: $("#authGoogleBtn"),
  authAppleBtn: $("#authAppleBtn"),
  authDivider: $("#authDivider"),
  authEmail: $("#authEmail"),
  authPassword: $("#authPassword"),
  authDisplayName: $("#authDisplayName"),
  authSubmit: $("#authSubmit"),
  authToggleText: $("#authToggleText"),
  authToggleLink: $("#authToggleLink"),
  micBtn: $("#micBtn"),
  voiceOverlay: $("#voiceOverlay"),
  voiceStatusText: $("#voiceStatusText"),
  voiceCancel: $("#voiceCancel"),
  brandHome: $("#brandHome"),
  sidebarBtn: $("#sidebarBtn"),
  sidebarOverlay: $("#sidebarOverlay"),
  closeSidebar: $("#closeSidebar"),
  newChatBtn: $("#newChatBtn"),
  conversationList: $("#conversationList"),
  widgetBar: $("#widgetBar"),
  widgetStop: $("#widgetStop"),
  widgetExit: $("#widgetExit"),
  widgetTool: $("#widgetTool"),
  widgetModel: $("#widgetModel"),
  widgetStatus: $("#widgetStatus"),
  widgetReviewChat: $("#widgetReviewChat"),
  widgetReviewShot: $("#widgetReviewShot"),
  widgetInput: $("#widgetInput"),
  widgetSend: $("#widgetSend"),
};

let capabilities = {};
let currentLogId = null;
let msgSeq = 0;
let currentConversationId = null;
let currentMessages = [];

const PROVIDER_LABELS = {
  openrouter: "OpenRouter",
  anthropic: "Anthropic (Claude)", openai: "OpenAI (GPT-4o)", perplexity: "Perplexity",
  google: "Google (Gemini)", mistral: "Mistral", deepseek: "DeepSeek", ollama: "Ollama (local)",
};

/* ---------------- View routing ---------------- */

function showView(name) {
  // Every screen is a .view section (chat, settings, and the hub's studios,
  // library, projects, activity...): exactly one is active.
  document.querySelectorAll(".views > .view").forEach((v) => {
    v.classList.toggle("view-active", v.id === name + "View");
  });
  window.oculizHub?.onView?.(name);
}

els.settingsBtn.addEventListener("click", () => {
  renderSettings();
  showView("settings");
});
els.backToChat.addEventListener("click", () => showView("chat"));
els.brandHome.addEventListener("click", () => startNewChat());

function setSettingsPanel(name) {
  document.querySelectorAll(".settings-nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.panel === name));
  document.querySelectorAll(".settings-panel").forEach((panel) => panel.classList.toggle("active", panel.dataset.panel === name));
  if (name !== "shortcuts") stopRecordingHotkey();
}
document.querySelectorAll(".settings-nav-item").forEach((btn) => {
  btn.addEventListener("click", () => setSettingsPanel(btn.dataset.panel));
});

/* ---------------- Live screen-share ("Gemini Live") ---------------- */
// The screen-share icon in the composer starts a live session: the window
// shrinks to a bottom-right widget, a top overlay bar appears, and Oculiz
// listens continuously — each time you speak it grabs the right screen
// context (intelligently, via the backend keyframe engine), routes to a
// vision model, and speaks the answer back. "Stop sharing" grows the widget
// to show the exchange + the screenshot that was shared.

let liveActive = false;
let liveStarting = false;
let liveAbort = null;          // AbortController for the in-flight turn
let liveMessages = [];         // {role, text, image?} — drives the review widget
let liveLastShotB64 = null;    // raw b64 of the last shared frame (for review follow-ups)

const isTauri = () => !!window.__TAURI__?.core?.invoke;
function invokeTauri(cmd, args) {
  if (!isTauri()) return Promise.resolve();
  return window.__TAURI__.core.invoke(cmd, args);
}

// Widget tool/model selectors mirror the main override controls.
function populateWidgetSelectors() {
  els.widgetTool.innerHTML = els.toolOverride.innerHTML;
  els.widgetTool.value = els.toolOverride.value;
  refreshWidgetModelOptions();
}
function refreshWidgetModelOptions() {
  const tool = els.widgetTool.value;
  if (!tool) { els.widgetModel.innerHTML = '<option value="">Auto</option>'; return; }
  const cap = capabilities[tool];
  els.widgetModel.innerHTML =
    '<option value="">Auto</option>' + (cap?.models || []).map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("");
  els.widgetModel.value = els.modelOverride.value && els.toolOverride.value === tool ? els.modelOverride.value : "";
}
els.widgetTool.addEventListener("change", () => {
  els.toolOverride.value = els.widgetTool.value;
  refreshModelOptions();
  refreshWidgetModelOptions();
});
els.widgetModel.addEventListener("change", () => { els.modelOverride.value = els.widgetModel.value; });

let lastWidgetLiveState = null;

function setLiveStatus(state, text) {
  // state: listening | thinking | answering
  els.widgetStatus.textContent = text;
  // Waveform (widget + overlay) animates ONLY while actually listening.
  els.app.classList.toggle("live-listening", state === "listening");
  if (state !== lastWidgetLiveState) {
    lastWidgetLiveState = state;
    // Same liquid "squeeze and spring back out" reaction as the overlay
    // bar, replayed every time the status actually changes — restart the
    // CSS animation by removing the class, forcing a reflow, then
    // re-adding it (re-adding an already-present class alone is a no-op).
    els.widgetBar.classList.remove("pulse");
    void els.widgetBar.offsetWidth;
    els.widgetBar.classList.add("pulse");
  }
  const overlayState = state === "listening" ? "listening" : state === "answering" ? "answering" : "thinking";
  const overlayText =
    state === "listening" ? "Oculiz is listening and watching your screen"
    : state === "answering" ? "Oculiz is answering…"
    : "Oculiz is thinking…";
  postVoiceStatus(overlayState, overlayText);
}

async function startLiveShare() {
  if (liveActive || liveStarting) return;
  liveStarting = true;
  liveActive = true;
  liveMessages = [];
  liveLastShotB64 = null;

  // Show the widget FIRST, before any Tauri call, so a click always produces
  // immediate visible feedback — even if a window op errors, the user sees
  // the widget appear (and any error lands in its status line) rather than
  // "nothing happening".
  els.screenShareBtn.classList.add("sharing");
  els.app.classList.remove("live-review");
  els.app.classList.add("live-active");
  els.widgetBar.hidden = false;
  populateWidgetSelectors();
  setLiveStatus("listening", "Listening…");

  try {
    const res = await fetch("/api/live/start", { method: "POST" });
    const started = await res.json().catch(() => ({ ok: true }));
    if (started.ok === false) {
      // The backend refused (e.g. macOS Screen Recording permission is off).
      // Say so in the chat and put the window back, rather than shrinking
      // into the widget and then answering without ever seeing the screen.
      liveStarting = false;
      await exitFloat();
      addAssistantMessage().setError("⚠ " + started.error);
      return;
    }
    await invokeTauri("set_float_mode", { enabled: true });   // shrink to the small widget
    await invokeTauri("set_overlay_visible", { visible: true }); // show the top bar
  } catch (err) {
    els.widgetStatus.textContent = "Start error: " + (err?.message || err);
  } finally {
    liveStarting = false;
  }
  liveLoop();
}

async function stopLiveShare() {
  debugLog("stopLiveShare called", { liveActive, liveMessagesCount: liveMessages.length });
  if (!liveActive) { debugLog("stopLiveShare EARLY RETURN — liveActive was already false", {}); return; }
  try {
    liveActive = false;
    els.app.classList.remove("live-listening");
    try { liveAbort?.abort(); } catch {}
    await fetch("/api/live/stop", { method: "POST" }).catch(() => {});
    await invokeTauri("set_overlay_visible", { visible: false });
    postVoiceStatus("idle", "");
    if (liveMessages.length) {
      // Grow the widget and show the exchange + the shared screen.
      renderReviewWidget();
      els.app.classList.remove("live-active");
      els.app.classList.add("live-review");
      await invokeTauri("resize_widget", { tall: true });
      debugLog("stopLiveShare -> review widget shown", {});
    } else {
      await exitFloat();
      debugLog("stopLiveShare -> exitFloat (no messages)", {});
    }
  } catch (e) {
    debugLog("stopLiveShare THREW", { message: String(e), stack: e?.stack });
  }
}

async function exitFloat() {
  debugLog("exitFloat called", { liveActive });
  try {
    liveActive = false;
    els.app.classList.remove("live-active", "live-review", "live-listening");
    els.widgetBar.hidden = true;
    els.screenShareBtn.classList.remove("sharing");
    await invokeTauri("set_overlay_visible", { visible: false });
    await invokeTauri("set_float_mode", { enabled: false });
    debugLog("exitFloat finished OK", {});
  } catch (e) {
    debugLog("exitFloat THREW", { message: String(e), stack: e?.stack });
  }
}

function renderReviewWidget() {
  const recent = liveMessages.slice(-8);
  els.widgetReviewChat.innerHTML = recent.map((m) => `
    <div class="wmsg wmsg-${m.role}">
      <div class="wmsg-label">${m.role === "user" ? "You" : "Oculiz"}</div>
      ${escapeHtml(m.text)}
    </div>`).join("");
  const lastShot = [...liveMessages].reverse().find((m) => m.image);
  if (lastShot) {
    els.widgetReviewShot.hidden = false;
    els.widgetReviewShot.innerHTML =
      `<img src="${lastShot.image}" alt="shared screen" /><div class="shot-label">Shared screen — attached</div>`;
  } else {
    els.widgetReviewShot.hidden = true;
  }
  els.widgetReviewChat.scrollTop = els.widgetReviewChat.scrollHeight;
}

// The continuous listen -> answer -> listen loop.
async function liveLoop() {
  while (liveActive) {
    const keepGoing = await runLiveTurn();
    if (!keepGoing) break;
    await new Promise((r) => setTimeout(r, 120)); // small breath between turns
  }
}

async function runLiveTurn() {
  liveAbort = new AbortController();
  const body = {
    context: {},
    history: historyForRequest(),
    user_override_tool: els.widgetTool.value || els.toolOverride.value || null,
    user_override_model: els.widgetModel.value || els.modelOverride.value || null,
    share_screen: true,
  };
  setLiveStatus("listening", "Listening…");

  let assistant = null;
  let userText = "";
  let userImageUrl = null;
  let assistantText = "";
  let assistantDecision = null;
  let sawToken = false;

  const ensureAssistant = () => {
    if (!assistant) {
      if (userText && !userImageUrl) addUserMessage(userText);
      assistant = addAssistantMessage();
    }
  };

  try {
    const res = await fetch("/api/live/turn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: liveAbort.signal,
    });
    if (!res.body) throw new Error("no stream");
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buffer.indexOf("\n\n")) !== -1) {
        const raw = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const { event, payload } = parseSSE(raw);
        if (event === "listening") {
          setLiveStatus("listening", "Listening…");
        } else if (event === "silence") {
          // no speech this window — loop and listen again
        } else if (event === "stopped") {
          return false;
        } else if (event === "transcribing") {
          setLiveStatus("thinking", "Got it…");
        } else if (event === "transcript") {
          userText = payload.text;
          setLiveStatus("thinking", "Thinking…");
          await ensureConversation();
          currentMessages.push({ role: "user", text: userText });
        } else if (event === "screenshot") {
          liveLastShotB64 = payload.image_b64;
          userImageUrl = "data:image/jpeg;base64," + payload.image_b64;
          addUserMessage(userText, userImageUrl);
        } else if (event === "route") {
          ensureAssistant();
          assistant.setRoute(payload);
          assistantDecision = payload;
          setLiveStatus("thinking", `Asking ${capabilities[payload.tool]?.label || payload.tool}…`);
        } else if (event === "token") {
          ensureAssistant();
          if (!sawToken) setLiveStatus("answering", "Speaking…");
          sawToken = true;
          assistantText += payload.text;
          assistant.appendToken(payload.text);
        } else if (event === "notice") {
          ensureAssistant();
          assistant.addNotice(payload.message);
        } else if (event === "error") {
          ensureAssistant();
          assistant.setError("⚠ " + payload.message);
          setLiveStatus("thinking", payload.message.slice(0, 60));
        }
      }
    }
  } catch (err) {
    if (err.name === "AbortError") return false;
    setLiveStatus("thinking", "That turn errored — still listening.");
  } finally {
    if (assistant) assistant.finish(null);
    if (userText) {
      liveMessages.push({ role: "user", text: userText, image: userImageUrl });
      if (sawToken) {
        liveMessages.push({ role: "assistant", text: assistantText });
        currentMessages.push({ role: "assistant", text: assistantText, decision: assistantDecision });
        persistConversation();
      }
    }
    loadLogs().catch(() => {});
  }
  return liveActive;
}

// Follow-up by text from the review widget — keeps the last shared screenshot
// attached so "and now rewrite that" still has the screen in context.
async function sendFromReview(text) {
  liveMessages.push({ role: "user", text });
  liveMessages.push({ role: "assistant", text: "…" });
  const idx = liveMessages.length - 1;
  renderReviewWidget();
  await ensureConversation();
  const history = historyForRequest();
  currentMessages.push({ role: "user", text });
  const body = {
    transcript: text,
    history,
    context: {},
    attached_image_b64: liveLastShotB64 || null,
    user_override_tool: els.widgetTool.value || els.toolOverride.value || null,
    user_override_model: els.widgetModel.value || els.modelOverride.value || null,
  };
  let acc = "";
  let decision = null;
  try {
    const res = await fetch("/api/query", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let i;
      while ((i = buffer.indexOf("\n\n")) !== -1) {
        const raw = buffer.slice(0, i);
        buffer = buffer.slice(i + 2);
        const { event, payload } = parseSSE(raw);
        if (event === "route") decision = payload;
        else if (event === "token") { acc += payload.text; liveMessages[idx].text = acc; renderReviewWidget(); }
        else if (event === "error") { liveMessages[idx].text = "⚠ " + payload.message; renderReviewWidget(); }
      }
    }
  } catch (e) {
    liveMessages[idx].text = "⚠ " + e.message;
    renderReviewWidget();
  }
  if (acc) { currentMessages.push({ role: "assistant", text: acc, decision }); persistConversation(); }
}

/* ---------------- Present your screen (through the companion) ----------------
   The screen button hands over to the on-screen companion: this window steps
   aside, the companion listens hands-free, looks at the screen for each
   question and points at things as it answers. "Stop presenting" brings this
   window back with the whole exchange added to the chat. */
let presenting = false;
async function startPresenting() {
  if (presenting) return;
  // Present mode is a free, everyday feature: it doesn't need the (Pro) companion.
  if (!isTauri()) return;
  presenting = true;
  els.screenShareBtn.classList.add("sharing");
  try {
    await window.__TAURI__.event.emit("oc:present", { on: true });
    await invokeTauri("hide_main_window");
  } catch (e) {
    presenting = false;
    els.screenShareBtn.classList.remove("sharing");
    debugLog("startPresenting failed", { message: String(e) });
  }
}
async function presentingDone(log) {
  presenting = false;
  els.screenShareBtn.classList.remove("sharing");
  await invokeTauri("show_main_window").catch(() => {});
  if (!Array.isArray(log) || !log.length) return;
  showView("chat");
  await ensureConversation();
  for (const ex of log) {
    if (ex.you) {
      const img = ex.shot ? `/api/library/${encodeURIComponent(ex.shot)}/file` : null;
      addUserMessage(ex.you, img, currentMessages.length, { locked: true });
      currentMessages.push({ role: "user", text: ex.you, image_lib_id: ex.shot || null, locked: true });
    }
    let text = (ex.say || []).join(" ").trim();
    for (const c of ex.cards || []) {
      text += "\n\n**" + c.title + "**\n" + (c.lines || []).map((l) => "- " + l).join("\n");
    }
    text = text.trim();
    if (text) {
      const a = addAssistantMessage();
      a.appendToken(text);
      a.finish(null);
      currentMessages.push({ role: "assistant", text });
    }
  }
  persistConversation();
}
if (isTauri()) {
  window.__TAURI__.event.listen("oc:present-done", (e) => presentingDone((e.payload || {}).log));
}
els.screenShareBtn.addEventListener("click", () => (presenting
  ? window.__TAURI__?.event.emit("oc:present", { on: false }).then(() => presentingDone([]))
  : startPresenting()));
els.widgetStop.addEventListener("click", () => { debugLog("widgetStop click handler fired", {}); stopLiveShare(); });
els.widgetExit.addEventListener("click", () => { debugLog("widgetExit click handler fired", {}); exitFloat(); });
els.widgetSend.addEventListener("click", () => {
  const text = els.widgetInput.value.trim();
  if (!text) return;
  els.widgetInput.value = "";
  sendFromReview(text);
});
els.widgetInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); els.widgetSend.click(); }
});

// The overlay window's own "Stop sharing" button lives in a separate webview.
// It POSTs /api/live/stop, which raises a one-shot flag we poll here so this
// window winds the session down too. Consumed-once trigger — never races our
// own state (see the earlier pin-button flicker post-mortem).
setInterval(async () => {
  if (!liveActive) return; // only the old floating live-share needs this
  try {
    const res = await fetch("/api/float-mode/stop/take", { method: "POST" });
    const data = await res.json();
    if (data.stop_requested) {
      debugLog("float-mode/stop poll saw stop_requested", { liveActive });
      if (liveActive) stopLiveShare();
    }
  } catch {
    // backend not reachable — ignore
  }
}, 700);

/* ---------------- Chat history sidebar ---------------- */

let _sidebarHideTimer = null;
els.sidebarBtn.addEventListener("click", async () => {
  if (window.oculizHub) { window.oculizHub.toggleSidebar(); return; }
  clearTimeout(_sidebarHideTimer);
  await renderConversationList();
  els.sidebarOverlay.hidden = false;
  requestAnimationFrame(() => els.sidebarOverlay.classList.add("open"));
});
function closeSidebar() {
  clearTimeout(_sidebarHideTimer);
  els.sidebarOverlay.classList.remove("open");
  _sidebarHideTimer = setTimeout(() => (els.sidebarOverlay.hidden = true), 420);
}
els.closeSidebar.addEventListener("click", closeSidebar);
els.sidebarOverlay.addEventListener("click", (e) => { if (e.target === els.sidebarOverlay) closeSidebar(); });

function resetThread() {
  [...els.thread.children].forEach((child) => { if (child.id !== "emptyState") child.remove(); });
  els.emptyState.hidden = false;
  els.emptyState.style.animation = "";
}

function startNewChat(opts) {
  currentConversationId = null;
  currentMessages = [];
  resetThread();
  closeSidebar();
  if (!(opts && opts.keepContext)) window.oculizHub?.clearChatContext?.();
  window.oculizHub?.refreshHome?.();
  showView("chat");
  renderConversationList().catch(() => {});
}

els.newChatBtn.addEventListener("click", startNewChat);

async function renderConversationList() {
  const res = await fetch("/api/conversations");
  const list = await res.json();
  els.conversationList.innerHTML = list.length
    ? list.map((c) => `
        <div class="conversation-item ${c.id === currentConversationId ? "active" : ""}" data-id="${c.id}">
          <div class="conv-title">${escapeHtml(c.title)}</div>
          <div class="conv-meta">${new Date(c.updated_at).toLocaleString()}</div>
        </div>`).join("")
    : `<div class="conversation-empty">No chats yet — start one from the composer.</div>`;
  els.conversationList.querySelectorAll(".conversation-item").forEach((el) => {
    el.addEventListener("click", () => loadConversation(el.dataset.id));
  });
  window.oculizHub?.onConversations?.(list);
}

async function loadConversation(id) {
  const res = await fetch(`/api/conversations/${id}`);
  if (!res.ok) return;
  const doc = await res.json();
  currentConversationId = doc.id;
  currentMessages = doc.messages || [];
  window.oculizHub?.onConversationOpened?.(doc.id);
  resetThread();
  for (const [i, m] of currentMessages.entries()) {
    if (m.role === "user") {
      addUserMessage(m.text, m.image_lib_id ? `/api/library/${encodeURIComponent(m.image_lib_id)}/file` : null, i,
        { locked: m.locked, files: m.files || [] });
    } else {
      const assistant = addAssistantMessage();
      if (m.decision) assistant.setRoute(m.decision);
      assistant.appendToken(m.text);
      assistant.finish(null);
    }
  }
  closeSidebar();
  showView("chat");
}

async function ensureConversation() {
  if (currentConversationId) return;
  const res = await fetch("/api/conversations", { method: "POST" });
  const doc = await res.json();
  currentConversationId = doc.id;
  window.oculizHub?.onConversationCreated?.(doc.id);
}

async function persistConversation() {
  if (!currentConversationId) return;
  try {
    await fetch(`/api/conversations/${currentConversationId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: currentMessages }),
    });
    renderConversationList().catch(() => {});
  } catch {
    // best-effort — losing local history persistence shouldn't break the chat
  }
}

let _activityHideTimer = null;
els.activityBtn.addEventListener("click", async () => {
  if (window.oculizHub) { window.oculizHub.open("activity"); return; }
  clearTimeout(_activityHideTimer);
  await loadLogs();
  els.activityOverlay.hidden = false;
  requestAnimationFrame(() => els.activityOverlay.classList.add("open"));
});
function closeActivity() {
  clearTimeout(_activityHideTimer);
  els.activityOverlay.classList.remove("open");
  _activityHideTimer = setTimeout(() => (els.activityOverlay.hidden = true), 420);
}
els.closeActivity.addEventListener("click", closeActivity);
els.activityOverlay.addEventListener("click", (e) => {
  if (e.target === els.activityOverlay) closeActivity();
});

/* ---------------- Attachments (files / images) ---------------- */
// Real file-picker attach, like Claude/ChatGPT's "+" button — not the old
// checkbox/text-field "context" row. Images are sent as an actual image to
// a vision-capable model; text-like files are read and folded into the
// prompt as pasted context.

let attachments = []; // {id, name, kind: "image"|"text", dataUrl?, content?}
let attachmentSeq = 0;
const TEXT_ATTACHMENT_MAX_CHARS = 60000; // backend/attachments.py MAX_CHARS

/* ---------------- Home: the composer sits centred while a chat is empty ---------------- */
function syncHome() {
  els.chatView.classList.toggle("is-home", !els.emptyState.hidden);
}
new MutationObserver(syncHome).observe(els.emptyState, { attributes: true, attributeFilter: ["hidden"] });
syncHome();

/* ---------------- The + menu: files, Library, connected apps ---------------- */
const plusMenu = $("#plusMenu");
const plusPanel = $("#plusPanel");
let chosenApp = null; // {slug, name, logo}: this message is a task in that connected app

function closePlus() {
  plusMenu.hidden = true;
  plusPanel.hidden = true;
  plusPanel.innerHTML = "";
  els.contextToggle.classList.remove("active");
}
function openPlusMenu() {
  plusPanel.hidden = true;
  const pro = !!window.oculizHub?.isPro?.();
  $("#plusAppsPro").hidden = pro;
  $("#plusAppsSub").textContent = pro ? "Gmail, Calendar, Slack, Notion…" : "Do things in Gmail, Slack, Notion and more";
  plusMenu.hidden = false;
  els.contextToggle.classList.add("active");
  plusMenu.querySelector("button")?.focus();
}
els.contextToggle.addEventListener("click", (e) => {
  e.stopPropagation();
  if (!plusMenu.hidden || !plusPanel.hidden) closePlus(); else openPlusMenu();
});
document.addEventListener("mousedown", (e) => {
  if (plusMenu.hidden && plusPanel.hidden) return;
  if (e.target.closest("#plusMenu, #plusPanel, #contextToggle")) return;
  closePlus();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && (!plusMenu.hidden || !plusPanel.hidden)) { e.preventDefault(); closePlus(); els.transcript.focus(); }
});
plusMenu.addEventListener("click", (e) => {
  const b = e.target.closest("[data-plus]");
  if (!b) return;
  const what = b.dataset.plus;
  plusMenu.hidden = true;
  if (what === "files") {
    closePlus();
    els.fileInput.click();
  } else if (what === "library") {
    openLibraryPicker();
  } else if (what === "apps") {
    openAppsPicker();
  }
});

function panel(title, { search = false, list = false } = {}) {
  plusPanel.innerHTML = `<div class="pp-head"><b></b>${search ? '<input type="search" placeholder="Search…" aria-label="Search" />' : '<span style="flex:1"></span>'}
    <button type="button" class="pp-close" aria-label="Close">×</button></div><div class="pp-body${list ? " list" : ""}"></div>`;
  plusPanel.querySelector(".pp-head b").textContent = title;
  plusPanel.querySelector(".pp-close").addEventListener("click", closePlus);
  plusPanel.hidden = false;
  return plusPanel.querySelector(".pp-body");
}

async function openLibraryPicker() {
  const body = panel("Add from Library", { search: true });
  const search = plusPanel.querySelector(".pp-head input");
  const picked = new Map();
  const foot = document.createElement("div");
  foot.className = "pp-foot";
  foot.innerHTML = '<button type="button" class="pp-btn" data-x>Cancel</button><button type="button" class="pp-btn primary" data-add disabled>Add</button>';
  plusPanel.appendChild(foot);
  foot.querySelector("[data-x]").addEventListener("click", closePlus);
  const addBtn = foot.querySelector("[data-add]");
  let items = [];
  try { items = (await (await fetch("/api/library")).json()).items || []; } catch { /* offline */ }
  const draw = () => {
    const q = (search.value || "").trim().toLowerCase();
    const shown = items.filter((it) => !q || it.name.toLowerCase().includes(q)).slice(0, 60);
    body.innerHTML = shown.length ? "" : `<div class="pp-empty">${items.length ? "Nothing matches." : "Your Library is empty. Files you send and things Oculiz makes for you show up here."}</div>`;
    for (const it of shown) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pp-item" + (picked.has(it.id) ? " on" : "");
      b.innerHTML = '<div class="pp-thumb"></div><div class="pp-name"></div>';
      const th = b.querySelector(".pp-thumb");
      if (it.kind === "image") oculizBlobUrl(`/api/library/${encodeURIComponent(it.id)}/file`).then((u) => { th.style.backgroundImage = `url("${u}")`; }).catch(() => {});
      else th.textContent = (it.name.split(".").pop() || "FILE").toUpperCase().slice(0, 5);
      b.querySelector(".pp-name").textContent = it.name;
      b.title = it.name;
      b.addEventListener("click", () => {
        if (picked.has(it.id)) picked.delete(it.id); else picked.set(it.id, it);
        b.classList.toggle("on");
        addBtn.disabled = !picked.size;
        addBtn.textContent = picked.size > 1 ? `Add ${picked.size}` : "Add";
      });
      body.appendChild(b);
    }
  };
  search.addEventListener("input", draw);
  draw();
  search.focus();
  addBtn.addEventListener("click", async () => {
    addBtn.disabled = true;
    for (const it of picked.values()) await attachFromLibrary(it);
    closePlus();
    renderAttachments();
    els.transcript.focus();
  });
}

async function attachFromLibrary(it) {
  try {
    const r = await fetch(`/api/library/${it.id}/file`);
    if (!r.ok) return;
    const id = "att" + ++attachmentSeq;
    if (it.kind === "image") {
      const blob = await r.blob();
      const dataUrl = await new Promise((resolve) => { const fr = new FileReader(); fr.onload = () => resolve(fr.result); fr.readAsDataURL(blob); });
      attachments.push({ id, name: it.name, kind: "image", dataUrl, libId: it.id });
    } else {
      const att = { id, name: it.name, kind: "text", content: "", libId: it.id };
      att.content = await libraryText(att);
      attachments.push(att);
    }
  } catch { /* skip that one */ }
}

async function openAppsPicker() {
  const body = panel("Use a connected app", { list: true });
  body.innerHTML = '<div class="pp-empty">Loading your apps…</div>';
  let apps = [];
  try { apps = ((await (await fetch("/api/apps")).json()).apps || []).filter((a) => a.connected); } catch { /* offline */ }
  if (!apps.length) {
    body.innerHTML = `<div class="pp-nudge"><b>No apps connected yet</b>
      <p>Connect Gmail, Calendar, Slack, Notion and more, then pick one here and just say what you need done.</p>
      <button type="button" class="pp-btn primary" data-connect>Connect apps</button></div>`;
    body.querySelector("[data-connect]").addEventListener("click", () => {
      closePlus();
      renderSettings?.();
      showView("settings");
      document.querySelector('.settings-nav-item[data-panel="apps"]')?.click();
    });
    return;
  }
  body.innerHTML = "";
  for (const a of apps) {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "pp-row";
    row.innerHTML = '<img alt="" /><span><b></b><small></small></span>';
    row.querySelector("img").src = a.logo;
    row.querySelector("b").textContent = a.name;
    row.querySelector("small").textContent = a.description || "";
    row.addEventListener("click", () => { chosenApp = { slug: a.slug, name: a.name, logo: a.logo }; closePlus(); renderAttachments(); els.transcript.focus(); });
    body.appendChild(row);
  }
}
els.ctxPasted.addEventListener("input", renderAttachments);

els.fileInput.addEventListener("change", async () => {
  const files = [...els.fileInput.files];
  els.fileInput.value = ""; // allow re-selecting the same file later
  for (const file of files) {
    const id = "att" + ++attachmentSeq;
    if (file.type.startsWith("image/")) {
      const original = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => resolve("");
        reader.readAsDataURL(file);
      });
      const dataUrl = await imageForAI(original);
      if (!dataUrl) {  // a picture this computer can't open (HEIC, say): its name goes, and the AI says so
        attachments.push({ id, name: file.name, kind: "text",
          content: `(The picture "${file.name}" couldn't be opened here. Ask the user to send it as a PNG or JPEG.)` });
        continue;
      }
      attachments.push({ id, name: file.name, kind: "image", dataUrl });
      saveToLibrary(attachments[attachments.length - 1], { data_b64: original });
    } else {
      // Live, 23 Dec: a PDF read here as text reached the AI as its raw bytes ("I can't summarise this"). The file
      // itself goes to the Library, and its words are read on the backend (PDF, Word, Excel, PowerPoint, text).
      const att = { id, name: file.name, kind: "text", content: "", reading: true };
      attachments.push(att);
      renderAttachments();
      const dataUrl = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => resolve("");
        reader.readAsDataURL(file);
      });
      await saveToLibrary(att, { data_b64: dataUrl });
      att.content = await libraryText(att);
      att.reading = false;
    }
  }
  renderAttachments();
});

/** A picture as the AI takes it: PNG, JPEG, GIF or WebP, at most IMAGE_MAX_SIDE pixels a side (other kinds, like
 * BMP or SVG, and very large photos are redrawn). "" when it can't be opened. */
const IMAGE_MAX_SIDE = 2000;
async function imageForAI(dataUrl) {
  if (!dataUrl) return "";
  const img = await new Promise((resolve) => {
    const im = new Image();
    im.onload = () => resolve(im);
    im.onerror = () => resolve(null);
    im.src = dataUrl;
  });
  if (!img || !img.naturalWidth) return "";
  const ok = /^data:image\/(png|jpeg|gif|webp);/.test(dataUrl);
  const side = Math.max(img.naturalWidth, img.naturalHeight);
  if (ok && side <= IMAGE_MAX_SIDE && dataUrl.length < 5_000_000) return dataUrl;
  const k = Math.min(1, IMAGE_MAX_SIDE / side);
  const c = document.createElement("canvas");
  c.width = Math.round(img.naturalWidth * k);
  c.height = Math.round(img.naturalHeight * k);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return /^data:image\/(png|gif)/.test(dataUrl) ? c.toDataURL("image/png") : c.toDataURL("image/jpeg", 0.9);
}

/** An uploaded file's words, read by the backend (/api/library/<id>/text): never its raw bytes. When it has none
 * (a scanned PDF, a damaged file) the AI is told why, so it says so instead of guessing. */
async function libraryText(att) {
  if (!att.libId) return `(The file "${att.name}" couldn't be saved, so it couldn't be read.)`;
  try {
    const r = await fetch(`/api/library/${att.libId}/text`);
    if (!r.ok) return `(The file "${att.name}" couldn't be read.)`;
    const j = await r.json();
    // a scanned PDF: its pages come as pictures, sent to the AI with the message
    att.images = (j.images || []).map((b64) => `data:${b64.startsWith("iVBOR") ? "image/png" : "image/jpeg"};base64,${b64}`);
    if (!j.text) return `[${att.name}] (${j.note || "The file has no text to read."})`;
    return j.text.slice(0, TEXT_ATTACHMENT_MAX_CHARS) + (j.truncated || j.text.length > TEXT_ATTACHMENT_MAX_CHARS
      ? "\n\n(Only the first part of this file was read: it is long.)" : "");
  } catch {
    return `(The file "${att.name}" couldn't be read.)`;
  }
}

/** Every file sent to Oculiz is also kept in the Library (like other AI
 * apps), so it can be found and reused later. */
async function saveToLibrary(att, payload) {
  try {
    const r = await fetch("/api/library", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: att.name, source: "upload", origin: "chat",
        conversation_id: currentConversationId || "", ...payload }),
    });
    if (r.ok) att.libId = (await r.json()).id;
  } catch { /* the chat still works without it */ }
}

function renderAttachments() {
  const hasAny = attachments.length > 0 || !!chosenApp;
  els.composerChiprow.classList.toggle("open", hasAny || els.ctxPasted.value.trim() !== "");
  els.attachmentChips.innerHTML = (chosenApp ? `<span class="app-chip"><img src="${escapeHtml(chosenApp.logo)}" alt="" />${escapeHtml(chosenApp.name)}<button type="button" class="app-chip-x" aria-label="Don't use ${escapeHtml(chosenApp.name)}">×</button></span>` : "")
    + attachments.map((a) => `
    <div class="attachment-chip" data-id="${a.id}">
      ${a.kind === "image"
        ? `<img src="${a.dataUrl}" alt="" />`
        : `<span class="file-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg></span>`}
      <span class="name" title="${escapeHtml(a.name)}">${escapeHtml(a.name)}</span>
      <button class="remove" data-id="${a.id}" title="Remove" aria-label="Remove ${escapeHtml(a.name)}">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg>
      </button>
    </div>`).join("");
  els.attachmentChips.querySelector(".app-chip-x")?.addEventListener("click", () => { chosenApp = null; renderAttachments(); });
  els.attachmentChips.querySelectorAll(".remove").forEach((btn) => {
    btn.addEventListener("click", () => {
      attachments = attachments.filter((a) => a.id !== btn.dataset.id);
      renderAttachments();
    });
  });
}

function buildContext() {
  const textParts = attachments
    .filter((a) => a.kind === "text")
    .map((a) => `[Attached file: ${a.name}]\n${a.content}`);
  const pasted = els.ctxPasted.value.trim();
  if (pasted) textParts.push(pasted);
  // every picture goes: the ones uploaded, and the pages of a scanned PDF
  const images = attachments.flatMap((a) => (a.kind === "image" ? [a.dataUrl] : (a.images || [])))
    .map((u) => u.split(",")[1]).filter(Boolean);
  return {
    context: {
      app: null,
      pasted_text: textParts.join("\n\n") || null,
      file_name: attachments[0]?.name || null,
    },
    attached_image_b64: images[0] || null,
    attached_images_b64: images.length > 1 ? images : null,
  };
}

function clearAttachments() {
  attachments = [];
  chosenApp = null;
  els.ctxPasted.value = "";
  renderAttachments();
}
/* ---------------- Model picker (Oculiz AI or your own connected AIs) ---------------- */
const MODEL_PICK_KEY = "oculiz.model";
let modelPick = (() => { try { return JSON.parse(localStorage.getItem(MODEL_PICK_KEY)) || { tool: "", model: "" }; } catch { return { tool: "", model: "" }; } })();
// Two kinds of AI only: Oculiz AI (no tool) or the user's own. An older pick of one Oculiz model means Oculiz AI.
if (modelPick.tool === "oculiz_ai") modelPick = { tool: "", model: "" };
function applyModelPick() {
  const { tool, model } = modelPick;
  if (tool && ![...els.toolOverride.options].some((o) => o.value === tool)) {
    const o = document.createElement("option"); o.value = tool; o.textContent = tool; els.toolOverride.appendChild(o);
  }
  els.toolOverride.value = tool || "";
  els.modelOverride.innerHTML = '<option value="">Auto</option>' + (model ? `<option value="${escapeHtml(model)}">${escapeHtml(model)}</option>` : "");
  els.modelOverride.value = model || "";
  els.modelOverride.disabled = !tool;
  const label = tool ? (capabilities[tool]?.label || tool) : "";
  els.tuneToggle.querySelector(".mp-in").innerHTML = tool
    ? window.OculizModels.chip(tool, model, label)
    : '<img class="ml-logo oc-ring" src="assets/logo-ring-t.png" alt="" /><span class="ml-name">Oculiz AI</span>';
  els.tuneToggle.title = tool ? `Answering with ${els.tuneToggle.textContent.trim()}. Click to change.` : "Oculiz AI: Oculiz picks the right model for each request. Click to choose.";
}
els.tuneToggle.addEventListener("click", () => {
  const connected = Object.entries(capabilities).filter(([, c]) => c.connected).map(([tool, c]) => ({ tool, label: c.label }));
  window.OculizModels.openPicker(els.tuneToggle, {
    current: modelPick, connected,
    onPick(tool, model) {
      modelPick = { tool: tool || "", model: model || "" };
      try { localStorage.setItem(MODEL_PICK_KEY, JSON.stringify(modelPick)); } catch { /* private mode */ }
      applyModelPick();
    },
  });
});
window.OculizModels.load().then(() => applyModelPick());

els.transcript.addEventListener("input", () => {
  els.transcript.style.height = "auto";
  els.transcript.style.height = Math.min(els.transcript.scrollHeight, 140) + "px";
});

els.starterChips.addEventListener("click", (e) => {
  if (!e.target.classList.contains("starter-chip")) return;
  els.transcript.value = e.target.textContent;
  els.transcript.focus();
  els.transcript.dispatchEvent(new Event("input"));
});

/* ---------------- Capabilities / status ---------------- */

// Settings is made of the rows in settings-ui.js: a name, a control, and an "i" for anything longer.
const setGroup = (box, title) => {
  if (title) box.appendChild(OcSet.el("h4", "set-h", title));
  const g = OcSet.el("div", "set-group");
  box.appendChild(g);
  return g;
};
/* A row that opens: its name and a count or state, with the details inside. */
const setFold = (host, icon, title, state) => {
  const d = OcSet.el("details", "set-fold");
  d.appendChild(OcSet.row({ tag: "summary", icon, title, control: OcSet.el("span", "set-value", state || "") }));
  const body = OcSet.el("div", "set-fold-body");
  d.appendChild(body);
  host.appendChild(d);
  return body;
};

async function loadPolicies() {
  const box = document.getElementById("cmpPolicies");
  if (!box) return;
  let d;
  try { d = await (await fetch("/api/companion/profiles")).json(); } catch (e) { return; }
  box.textContent = "";
  const body = setFold(setGroup(box), "eye", "What each part sends", "");
  for (const p of d.profiles || []) {
    const row = OcSet.el("p", "set-line");
    row.appendChild(OcSet.el("b", "", p.label));
    row.appendChild(OcSet.el("span", "", (p.sends || []).join(", ")));
    body.appendChild(row);
  }
}

// Phase 7.2 (h): Settings → Permissions: what "Always allow" lets the companion do, each with Remove.
async function loadGrants() {
  const box = document.getElementById("cmpGrants");
  if (!box) return;
  let d;
  try { d = await (await fetch("/api/companion/grants")).json(); } catch (e) { return; }
  box.textContent = "";
  const g = setGroup(box, "Always allowed");
  const grants = d.grants || [];
  if (!grants.length) {
    g.appendChild(OcSet.row({ icon: "shield", title: "Nothing. Oculiz asks each time" }));
    return;
  }
  for (const it of grants) {
    g.appendChild(OcSet.row({ icon: "check", title: String(it.what || it.kind),
      tip: "Oculiz still asks before anything it can't undo, anything outside the folder, or more than " + (d.files_max || 50) + " files at once.",
      control: OcSet.button("Remove", async (rm) => {
        rm.disabled = true;
        await fetch("/api/companion/grants/remove", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: it.kind, folder: it.folder || "" }),
        }).catch(() => {});
        loadGrants();
      }) }));
  }
}

// Phase 8 (step i): the Settings-only routes take this window's key (the shell gives it to the main window alone).
let settingsKeyP = null;
async function settingsHeaders(extra) {
  if (!settingsKeyP) settingsKeyP = isTauri() ? invokeTauri("settings_key").catch(() => "") : Promise.resolve("");
  const key = await settingsKeyP;
  return Object.assign({}, extra || {}, key ? { "X-Oculiz-Settings-Key": key } : {});
}

// Step i: Settings → What Oculiz can do. One switch per pack; only this click changes one.
// Each pack's own icon, by what its name says.
const PACK_ICON = [[/inside/i, "eye"], [/app/i, "window"], [/storage|clean/i, "trash"], [/health/i, "wave"], [/setting|power/i, "power"],
  [/internet/i, "globe"], [/media|device/i, "speaker"], [/backup|secur/i, "shield"], [/automation/i, "clock"], [/script/i, "terminal"]];
async function loadPacks() {
  const box = document.getElementById("cmpPacks");
  if (!box) return;
  let d;
  try { d = await (await fetch("/api/companion/files/packs", { headers: await settingsHeaders() })).json(); }
  catch (e) { return; }
  if (!d.packs) return;
  box.textContent = "";
  const g = setGroup(box, "What it can do");
  box.firstChild.id = "settings-packs";
  for (const p of d.packs || []) {
    g.appendChild(OcSet.toggle({
      icon: (PACK_ICON.find(([re]) => re.test(p.title || "")) || [0, "file"])[1], title: String(p.title || p.id), tip: String(p.line || ""), on: p.on, cls: "cmp-pack",
      hint: p.locked ? "Not available yet" : p.asks ? "Asks first" : "",
      disabled: p.locked,  // F112: scripts stay off until a sandbox design is approved
      onChange: async (on) => {
        await fetch("/api/companion/files/packs", {
          method: "POST", headers: await settingsHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ id: p.id, on }),
        }).catch(() => {});
        loadPacks();
      },
    }));
  }
}

// UIX-A: the two click-only switches of the UI executor (both off by default). Only this click changes either.
async function loadAutopilot() {
  const box = document.getElementById("cmpAutopilot");
  if (!box) return;
  let d;
  try { d = await (await fetch("/api/companion/autopilot/settings", { headers: await settingsHeaders() })).json(); }
  catch (e) { return; }
  box.textContent = "";
  const g = setGroup(box);
  for (const id of ["autopilot", "profile"]) {
    const p = d[id];
    if (!p) continue;
    g.appendChild(OcSet.toggle({
      icon: id === "profile" ? "keyboard" : "cursor", title: String(p.title || id), tip: String(p.line || ""), on: p.on, cls: "cmp-pack",
      hint: p.available === false ? "Not available yet" : "", disabled: p.available === false,  // connected later
      onChange: async (on) => {
        await fetch("/api/companion/autopilot/settings", {
          method: "POST", headers: await settingsHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ id, on }),
        }).catch(() => {});
        loadAutopilot();
      },
    }));
  }
}

// Settings → Oculiz (Jarvis): what leaves your computer (read first: until then the engine sends nothing), the AI model,
// and plain switches (mouse and keyboard: off by default; teach me; keep going; live talk; steady pointer), Private mode,
// and under More the old companion, MCP and the doctor.
// Only these clicks change any of it. Every line shown is written by the backend's code and set as text.
async function engineRequest(path, body) {
  const opts = body === undefined ? { headers: await settingsHeaders() }
    : { method: "POST", headers: await settingsHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) };
  return (await fetch(path, opts)).json();
}

async function loadEngine() {
  const box = document.getElementById("cmpEngine"), leaves = document.getElementById("cmpLeaves");
  const live = document.getElementById("cmpLive"), more = document.getElementById("cmpEngineMore");
  if (!box || !leaves || !live || !more) return;
  let d;
  try { d = await engineRequest("/api/companion/engine/settings"); } catch (e) { return; }
  if (!d || !d.disclosure) return;  // refused or starting: never an "I've read this" with nothing to read
  [box, leaves, live, more].forEach((b) => { b.textContent = ""; });
  const el = OcSet.el;
  const setting = (body) => engineRequest("/api/companion/engine/settings", body).catch(() => {});
  // Jarvis: plain switches. Every one is a click on its own row (the backend's settings_only routes).
  const toggle = (title, o) => OcSet.toggle(Object.assign({ title }, o, {
    onChange: async (on) => { await o.onChange(on); loadEngine(); } }));

  // Privacy: what leaves your computer. Until it has been read, the engine sends nothing.
  const disc = d.disclosure || {};
  const body = setFold(setGroup(leaves), "send", disc.title || "What leaves your computer", d.disclosure_seen ? "Read" : "Please read");
  (disc.items || []).forEach((it) => {
    const line = el("p", "set-line");
    line.appendChild(el("b", "", it.title));
    line.appendChild(el("span", "", it.text || ""));
    body.appendChild(line);
  });
  if (disc.stop) body.appendChild(el("p", "set-line only", disc.stop));
  if (!d.disclosure_seen) {
    body.parentNode.open = true;
    body.appendChild(OcSet.button("I've read this", async (ok) => {
      ok.disabled = true;
      await engineRequest("/api/companion/engine/disclosure", {}).catch(() => {});
      loadEngine();
    }, "primary"));
    setGroup(box).appendChild(OcSet.row({ icon: "send", title: "What leaves your computer", hint: "Read this once to start", cls: "attention",
      control: OcSet.button("Open", () => setSettingsPanel("privacy"), "primary") }));
  }

  // The AI that answers: the same choice as the orb's menu and "use Claude" by voice.
  const asel = el("select", "eng-select");
  asel.setAttribute("aria-label", "AI model");
  const ai = OcSet.row({ icon: "spark", title: "AI model", hint: " ", control: asel });
  const anote = ai.querySelector(".set-hint");
  setGroup(box).appendChild(ai);
  (async () => {
    let m = null;
    try { m = await (await fetch("/api/companion/models")).json(); } catch (e) {}
    if (!m) { anote.textContent = "Couldn't load the list"; return; }
    const groups = { oculiz: el("optgroup"), yours: el("optgroup") };
    groups.oculiz.label = "Oculiz"; groups.yours.label = "Your connected AI";
    (m.choices || []).forEach((c) => {
      const o = el("option", "", c.label + (c.available === false ? " (resting)" : ""));
      o.value = c.id;
      (groups[c.group] || groups.oculiz).appendChild(o);
    });
    asel.appendChild(groups.oculiz);
    if (groups.yours.children.length) asel.appendChild(groups.yours);
    asel.value = m.choice || "auto";
    anote.textContent = String(m.label || "Oculiz AI");
    asel.addEventListener("change", async () => {
      asel.disabled = true;
      try {
        const r = await (await fetch("/api/companion/model", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: "companion", choice: asel.value }) })).json();
        anote.textContent = String(r.label || "Oculiz AI");
      } catch (e) {}
      asel.disabled = false;
    });
  })();

  const drives = d.effective === "drive";
  const work = setGroup(box, "How it works for you");
  work.appendChild(toggle("Let Oculiz use my mouse and keyboard", { icon: "cursor",
    tip: "When you ask, it clicks and types for you. Off: it only shows its plan. Esc twice, or moving your mouse, stops it.",
    on: drives || (d.chosen === "drive" && !!(d.consent || {}).drive), onChange: (on) => setting({ id: "control", on }) }));
  work.appendChild(toggle("Teach me instead", { icon: "teach", tip: "Shows you where to click, step by step.",
    on: d.chosen === "guide", onChange: (on) => setting({ id: "teach", on }) }));
  work.appendChild(toggle("Keep going until it's done", { icon: "loop",
    tip: "Watches the screen and carries on as it changes. Stops after 2 minutes with no change.",
    on: !!d.live, onChange: (on) => setting({ id: "live", on }) }));
  work.appendChild(toggle("Steady pointer", { icon: "steady", tip: "For a head pointer, eye tracker or a shaky hand: small movements don't stop Oculiz.",
    on: d.tolerance === "assistive", onChange: (on) => setting({ id: "tolerance", value: on ? "assistive" : "normal" }) }));
  if (!d.own_keys_built_in) {
    work.appendChild(toggle("Use my own AI keys", { icon: "key", on: !!d.own_keys,
      onChange: async (on) => { await setting({ id: "own_keys", on }); if (typeof loadEdition === "function") await loadEdition(); } }));
  }

  // Private mode: one app only (a picker, since it names the app). The open apps are read when "Choose app" is pressed.
  const psel = el("select", "eng-select");
  psel.setAttribute("aria-label", "Private mode");
  const off = el("option", "", "Off");
  off.value = "";
  psel.appendChild(off);
  const cur = d.private || null;
  if (cur) { const o = el("option", "", cur.name); o.value = cur.id; o.dataset.name = cur.name; psel.appendChild(o); }
  psel.value = cur ? cur.id : "";
  const pick = el("span", "set-pick");
  pick.appendChild(psel);
  pick.hidden = !cur;
  const fill = OcSet.button("Choose app", async () => {
    fill.disabled = true;
    let r = { apps: [] };
    try { r = await engineRequest("/api/companion/engine/apps"); } catch (e) {}
    (r.apps || []).forEach((a) => {
      if ([...psel.options].some((o) => o.value === a.id)) return;
      const o = el("option", "", a.name);
      o.value = a.id; o.dataset.name = a.name;
      psel.appendChild(o);
    });
    fill.hidden = true;
    pick.hidden = false;
    setTimeout(() => pick.querySelector("button")?.click(), 30);  // straight to the list
  });
  psel.addEventListener("change", async () => {
    psel.disabled = true;
    const o = psel.options[psel.selectedIndex];
    await setting({ id: "private", value: psel.value, name: (o && o.dataset.name) || "" });
    loadEngine();
  });
  work.appendChild(OcSet.row({ icon: "shield", title: "Private mode", hint: cur ? "Only this app is shared" : "",
    tip: "Share one app only: Oculiz reads and pictures that app alone, and blacks out everything else.", control: [pick, fill] }));

  const talk = setGroup(live, "Live talk");
  talk.appendChild(toggle("Talk live", { icon: "mic", hint: "Streams your voice to Oculiz AI and Google",
    tip: "A two-way conversation: talk while it works, and interrupt it.", on: !!d.live_talk, onChange: (on) => setting({ id: "live_talk", on }) }));
  if (d.live_talk && d.disclosure_seen) {
    const start = OcSet.row({ icon: "wave", title: "Start a conversation", hint: " ", control: OcSet.button("Start", async (go) => {
      go.disabled = true;
      const said = start.querySelector(".set-hint");
      try { const r = await (await fetch("/api/companion/engine/talk/start", { method: "POST" })).json(); said.textContent = String(r.line || ""); }
      catch (e) { said.textContent = "Couldn't start live talk."; }
      go.disabled = false;
    }, "primary") });
    talk.appendChild(start);
  }

  const adv = setGroup(more);
  adv.appendChild(toggle("Let other apps use Oculiz", { icon: "plug",
    tip: "For apps that speak MCP. They start it themselves, nothing opens a port, and they can only plan for now."
      + (d.mcp ? " Command: oculiz-backend --mcp" : ""), on: !!d.mcp, onChange: (on) => setting({ id: "mcp", on }) }));
  const out = el("pre", "eng-doctor");
  out.hidden = true;
  adv.appendChild(OcSet.row({ icon: "gear", title: "Check this computer", control: OcSet.button("Run check", async (doc) => {
    doc.disabled = true;
    try { const r = await engineRequest("/api/companion/engine/doctor"); out.textContent = String(r.text || ""); }
    catch (e) { out.textContent = "Couldn't run the check."; }
    out.hidden = false;
    doc.disabled = false;
  }) }));
  adv.appendChild(out);
}

// PR I: the debug log's row (on before release; off before the first release tag). Only this click changes it.
async function loadDebugTrace() {
  const box = document.getElementById("cmpDebugTrace");
  if (!box) return;
  let d;
  try { d = await (await fetch("/api/companion/debug-trace/settings", { headers: await settingsHeaders() })).json(); }
  catch (e) { return; }
  box.textContent = "";
  setGroup(box).appendChild(OcSet.toggle({
    icon: "bug", title: String(d.title || "Debug log"), tip: String(d.line || ""), on: d.on,
    onChange: async (on) => {
      await fetch("/api/companion/debug-trace/settings", {
        method: "POST", headers: await settingsHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ on }),
      }).catch(() => {});
      loadDebugTrace();
    },
  }));
}

// Step i: What Oculiz did: one line per change, newest first, by day and task, Undo where it still can.
async function loadDid() {
  const box = document.getElementById("cmpDid");
  if (!box) return;
  let d;
  try { d = await (await fetch("/api/companion/files/did", { headers: await settingsHeaders() })).json(); }
  catch (e) { return; }
  box.textContent = "";
  const days = d.days || [];
  const count = days.reduce((n, day) => n + (day.tasks || []).reduce((m, t) => m + (t.lines || []).length, 0), 0);
  const body = setFold(setGroup(box), "clock", "What Oculiz did", count ? String(count) : "Nothing yet");
  if (!count) {
    body.appendChild(OcSet.el("p", "set-line only", "Changes to your files are listed here for 30 days, on this computer only."));
    return;
  }
  for (const day of days) {
    body.appendChild(OcSet.el("h5", "", String(day.day || "")));
    for (const task of day.tasks || []) {
      for (const ln of task.lines || []) {
        const row = OcSet.el("p", "set-line cmp-did");
        row.title = "trace " + String(ln.trace_id || "");
        row.appendChild(OcSet.el("b", "", String(ln.time || "")));
        row.appendChild(OcSet.el("span", "", String(ln.line || "") + (ln.undone ? " (undone)" : "")));
        if (ln.can_undo) {
          row.appendChild(OcSet.button("Undo", async (u) => {
            u.disabled = true;
            await fetch("/api/companion/files/did/undo", {
              method: "POST", headers: await settingsHeaders({ "Content-Type": "application/json" }),
              body: JSON.stringify({ id: ln.id }),
            }).catch(() => {});
            loadDid();
          }));
        }
        body.appendChild(row);
      }
    }
  }
}

// F81: Settings → Oculiz's trash: its size and Empty (which asks here first: it can't be undone).
function trashSize(n) {
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let v = Number(n) || 0, i = 0;
  while (v >= 1000 && i < units.length - 1) { v /= 1000; i++; }
  return i === 0 ? v + " bytes" : (v < 10 ? v.toFixed(1) : Math.round(v)) + " " + units[i];
}
async function loadTrash() {
  const box = document.getElementById("cmpTrash");
  if (!box) return;
  let d;
  try { d = await (await fetch("/api/companion/files/trash")).json(); } catch (e) { return; }
  box.textContent = "";
  const g = setGroup(box, "Files");
  const tip = "Files that Oculiz deletes wait here, so Undo can put them back. Oculiz never empties it by itself.";
  if (!d.files) {
    g.appendChild(OcSet.row({ icon: "trash", title: "Oculiz's trash", tip, control: OcSet.el("span", "set-value", "Empty") }));
    return;
  }
  const size = trashSize(d.bytes);
  const row = OcSet.row({ icon: "trash", title: "Oculiz's trash", hint: size + " in " + d.files + (d.files === 1 ? " file" : " files"), tip,
    control: OcSet.button("Empty…", () => {
      // Asks first: the words are this page's own, the size the backend's.
      row.querySelector(".set-hint").textContent = "Delete " + size + " for good? This can't be undone.";
      const ctl = row.querySelector(".set-ctl");
      ctl.textContent = "";
      const no = OcSet.button("Cancel", () => loadTrash());
      const yes = OcSet.button("Empty", async () => {
        yes.disabled = no.disabled = true;
        await fetch("/api/companion/files/trash/empty", {
          method: "POST", headers: await settingsHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ confirm: true }),
        }).catch(() => {});
        loadTrash();
      }, "danger");
      ctl.appendChild(no);
      ctl.appendChild(yes);
    }) });
  g.appendChild(row);
}

// F51: v1 builds offer Oculiz AI only: no "Connect AI" (own keys) in Settings.
let ownKeys = false;
async function loadEdition() {
  try { ownKeys = !!(await (await fetch("/api/edition")).json()).own_keys; } catch (e) { ownKeys = false; }
  window.oculizOwnKeys = ownKeys;  // F57: other scripts word own-key hints only when this is on
  document.querySelectorAll('.settings-nav-item[data-panel="ai"], .settings-panel[data-panel="ai"]')
    .forEach((el) => { el.hidden = !ownKeys; });
}

async function loadCapabilities() {
  await loadEdition();
  const res = await fetch("/api/capabilities");
  capabilities = await res.json();

  els.toolOverride.innerHTML = '<option value="">Auto</option>';
  for (const [key, cap] of Object.entries(capabilities)) {
    const opt = document.createElement("option");
    opt.value = key;
    opt.textContent = cap.label + (cap.connected ? "" : " (not connected)");
    els.toolOverride.appendChild(opt);
  }
  applyModelPick();
}

function refreshModelOptions() {
  const tool = els.toolOverride.value;
  if (!tool) {
    els.modelOverride.innerHTML = '<option value="">Auto</option>';
    els.modelOverride.disabled = true;
    return;
  }
  els.modelOverride.disabled = false;
  const cap = capabilities[tool];
  if (tool === "openrouter" && cap.catalogue?.length) {
    // Hundreds of entries — grouped, with the free image-capable ones first,
    // since those are the ones that make screen questions cost nothing.
    const groups = [
      ["Free · can read images", cap.catalogue.filter((m) => m.free && m.vision)],
      ["Free", cap.catalogue.filter((m) => m.free && !m.vision)],
      ["Paid · can read images", cap.catalogue.filter((m) => !m.free && m.vision)],
      ["Paid", cap.catalogue.filter((m) => !m.free && !m.vision)],
    ];
    els.modelOverride.innerHTML =
      '<option value="">Auto</option>' +
      groups
        .filter(([, list]) => list.length)
        .map(([label, list]) =>
          `<optgroup label="${label}">` +
          list.map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.id)}</option>`).join("") +
          "</optgroup>")
        .join("");
    return;
  }
  els.modelOverride.innerHTML =
    '<option value="">Auto</option>' + cap.models.map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("");
}
els.toolOverride.addEventListener("change", refreshModelOptions);

async function loadStatus() {
  const res = await fetch("/api/status");
  const status = await res.json();
  const connected = Object.entries(status.connected_tools).filter(([, v]) => v).map(([k]) => PROVIDER_LABELS[k]);
  els.connectedSummary.textContent = connected.length
    ? `Connected: ${connected.join(", ")} · Routing: ${status.router_mode === "smart" ? "smart" : "instant"}`
    : "No AI tools connected yet — open Settings, or route in demo mode.";
}

function modelTier(tool, model) {
  const cap = capabilities[tool];
  if (!cap || !cap.models || cap.models.length < 2) return null;
  const idx = cap.models.indexOf(model);
  if (idx === -1) return null;
  if (idx === 0) return "Fast";
  if (idx === cap.models.length - 1) return "Max";
  return "Balanced";
}

/* ---------------- Chat thread rendering ---------------- */

function ensureThreadStarted() {
  if (!els.emptyState.hidden) {
    els.emptyState.style.animation = "rise-in " + "220ms" + " ease-in reverse";
    setTimeout(() => (els.emptyState.hidden = true), 200);
  }
}

// Links in answers open in the user's browser.
els.thread.addEventListener("click", (e) => {
  const a = e.target.closest(".msg-text a[href]");
  if (!a) return;
  e.preventDefault();
  fetch("/api/open-link", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: a.href }) });
});

let _scrollQueued = false;
let _stickToBottom = true;
els.thread.addEventListener("scroll", () => {
  // Reading further up? Don't yank them down while an answer streams in.
  _stickToBottom = els.thread.scrollHeight - els.thread.scrollTop - els.thread.clientHeight < 80;
}, { passive: true });
function scrollThreadToBottom(force) {
  if (force) _stickToBottom = true;
  if (!_stickToBottom || _scrollQueued) return;
  _scrollQueued = true;
  requestAnimationFrame(() => {
    _scrollQueued = false;
    els.thread.scrollTop = els.thread.scrollHeight;
  });
}

/* Small, safe Markdown for answers: headings, bold/italic, code blocks,
 * inline code, lists, quotes and links. Everything is escaped first. */
function renderMarkdown(src) {
  const blocks = [];
  let text = String(src || "").replace(/```([\w+-]*)\n?([\s\S]*?)(```|$)/g, (_m, lang, code) => {
    blocks.push(`<pre class="md-code"><div class="md-code-head"><span>${escapeHtml(lang || "code")}</span><button type="button" class="md-copy">Copy</button></div><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
    return `\u0000${blocks.length - 1}\u0000`;
  });
  text = escapeHtml(text);
  const inline = (t) => t
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  const out = [];
  let list = null;
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  for (const raw of text.split("\n")) {
    const line = raw.trimEnd();
    let m;
    if (/^\u0000\d+\u0000$/.test(line.trim())) { closeList(); out.push(line.trim()); continue; }
    if ((m = line.match(/^(#{1,4})\s+(.*)$/))) { closeList(); out.push(`<h${m[1].length + 2}>${inline(m[2])}</h${m[1].length + 2}>`); continue; }
    if ((m = line.match(/^\s*[-*•]\s+(.*)$/))) { if (list !== "ul") { closeList(); out.push("<ul>"); list = "ul"; } out.push(`<li>${inline(m[1])}</li>`); continue; }
    if ((m = line.match(/^\s*\d+[.)]\s+(.*)$/))) { if (list !== "ol") { closeList(); out.push("<ol>"); list = "ol"; } out.push(`<li>${inline(m[1])}</li>`); continue; }
    if ((m = line.match(/^&gt;\s?(.*)$/))) { closeList(); out.push(`<blockquote>${inline(m[1])}</blockquote>`); continue; }
    closeList();
    out.push(line.trim() ? `<p>${inline(line)}</p>` : "");
  }
  closeList();
  return out.join("").replace(/\u0000(\d+)\u0000/g, (_m, i) => blocks[+i]);
}

function addUserMessage(text, imageUrl, idx, opts) {
  const locked = !!(opts && opts.locked);
  ensureThreadStarted();
  const el = document.createElement("div");
  el.className = "msg msg-user";
  el.dataset.idx = idx != null ? idx : currentMessages.length;
  if (imageUrl) {
    el.innerHTML = `<div class="msg-shot"><img alt="shared screen" /></div><div class="msg-bubble"></div>`;
    const shot = el.querySelector(".msg-shot img");
    if (String(imageUrl).startsWith("/api/")) oculizLoad(shot, imageUrl);  // F39: fetched with the header, shown as a blob
    else shot.src = imageUrl;
  } else {
    el.innerHTML = `<div class="msg-bubble"></div>`;
  }
  const files = (opts && opts.files) || [];
  if (files.length) el.insertBefore(sentFiles(files), el.querySelector(".msg-bubble"));
  el.querySelector(".msg-bubble").textContent = text;
  const acts = document.createElement("div");
  acts.className = "msg-user-actions";
  acts.innerHTML = `
    ${locked ? "" : '<button class="act-edit" title="Edit and resend"><svg viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg></button>'}
    <button class="act-copy" title="Copy"><svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg></button>`;
  el.appendChild(acts);
  acts.querySelector(".act-copy").addEventListener("click", () => navigator.clipboard.writeText(text));
  acts.querySelector(".act-edit")?.addEventListener("click", () => startEdit(el, text));
  if (locked) el.classList.add("msg-presented");
  els.thread.appendChild(el);
  scrollThreadToBottom(true);
}

/** The files that went with a message, shown above it as in other AI chats: pictures as thumbnails, documents as
 * a chip with their name. Each opens from the Library when clicked. */
function sentFiles(files) {
  const row = document.createElement("div");
  row.className = "msg-files";
  for (const f of files) {
    const item = document.createElement(f.lib_id ? "button" : "div");
    if (f.lib_id) item.type = "button";
    item.title = f.name || "";
    if (f.kind === "image") {
      item.className = "msg-file msg-file-img";
      const img = document.createElement("img");
      img.alt = f.name || "picture";
      if (f.dataUrl) img.src = f.dataUrl;
      else if (f.lib_id) oculizLoad(img, `/api/library/${encodeURIComponent(f.lib_id)}/file`);
      item.appendChild(img);
    } else {
      item.className = "msg-file msg-file-doc";
      item.innerHTML = `<span class="file-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg></span><span class="name"></span>`;
      item.querySelector(".name").textContent = f.name || "file";
    }
    if (f.lib_id) item.addEventListener("click", () => openLibraryFile(f.lib_id));
    row.appendChild(item);
  }
  return row;
}

async function openLibraryFile(libId) {
  try {
    window.open(await window.oculizTicketUrl(`/api/library/${encodeURIComponent(libId)}/file`), "_blank");
  } catch { /* nothing to open */ }
}

/** Edit a sent message: everything after it is replaced by the new answer. */
function startEdit(el, text) {
  if (sending || el.classList.contains("editing")) return;
  el.classList.add("editing");
  const bubble = el.querySelector(".msg-bubble");
  const box = document.createElement("div");
  box.className = "msg-edit";
  box.innerHTML = `<textarea rows="3"></textarea><div class="msg-edit-actions"><button type="button" class="ghost-btn" data-a="cancel">Cancel</button><button type="button" class="send-pill" data-a="send">Send</button></div>`;
  const ta = box.querySelector("textarea");
  ta.value = text;
  bubble.hidden = true;
  el.appendChild(box);
  ta.focus();
  ta.setSelectionRange(ta.value.length, ta.value.length);
  const done = () => { box.remove(); bubble.hidden = false; el.classList.remove("editing"); };
  box.querySelector('[data-a="cancel"]').addEventListener("click", done);
  const go = () => {
    const t = ta.value.trim();
    if (!t) return;
    const idx = +el.dataset.idx;
    truncateFrom(el, idx);
    els.transcript.value = t;
    send();
  };
  box.querySelector('[data-a="send"]').addEventListener("click", go);
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); go(); }
    if (e.key === "Escape") { e.preventDefault(); done(); }
  });
}

/** Drop a message (and everything after it) from the screen and the history. */
function truncateFrom(el, idx) {
  let n = el;
  while (n) { const next = n.nextElementSibling; n.remove(); n = next; }
  if (Number.isFinite(idx)) currentMessages = currentMessages.slice(0, idx);
}

function addAssistantMessage() {
  const id = "m" + ++msgSeq;
  const el = document.createElement("div");
  el.className = "msg msg-assistant";
  el.dataset.id = id;
  el.innerHTML = `
    <div class="thinking"><span></span><span></span><span></span></div>
    <div class="msg-bubble" hidden><span class="msg-text"></span><span class="cursor"></span></div>
    <div class="notices"></div>
    <div class="route-pill" hidden>
      <span class="dot"></span>
      <span class="route-label"></span>
      <span class="tier-badge" hidden></span>
      <svg class="chev" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>
    </div>
    <div class="route-details"><div><div class="route-details-inner"></div></div></div>
    <div class="msg-actions" hidden>
      <button class="act-copy" title="Copy"><svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg></button>
      <button class="act-retry" title="Try again"><svg viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg></button>
      <button class="act-up" title="Helpful"><svg viewBox="0 0 24 24"><path d="M7 10v12M15 5.88 14 10h6.29a2 2 0 0 1 1.94 2.5l-2.36 9A2 2 0 0 1 17.93 23H4a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2h0a3.13 3.13 0 0 1 3 3.88Z"/></svg></button>
      <button class="act-down" title="Not helpful"><svg viewBox="0 0 24 24"><path d="M17 14V2M9 18.12 10 14H3.71a2 2 0 0 1-1.94-2.5l2.36-9A2 2 0 0 1 6.07 1H20a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L13 22h0a3.13 3.13 0 0 1-3-3.88Z"/></svg></button>
    </div>`;
  els.thread.appendChild(el);
  scrollThreadToBottom();

  const textEl = el.querySelector(".msg-text");
  const cursorEl = el.querySelector(".cursor");
  const bubbleEl = el.querySelector(".msg-bubble");
  const thinkingEl = el.querySelector(".thinking");
  const noticesEl = el.querySelector(".notices");
  const pillEl = el.querySelector(".route-pill");
  const detailsEl = el.querySelector(".route-details");
  const detailsInnerEl = el.querySelector(".route-details-inner");
  const actionsEl = el.querySelector(".msg-actions");

  pillEl.addEventListener("click", () => {
    const expanded = pillEl.classList.toggle("expanded");
    detailsEl.classList.toggle("expanded", expanded);
  });

  let rawText = "";
  let renderQueued = false;
  const paint = () => {
    renderQueued = false;
    textEl.innerHTML = renderMarkdown(rawText);
    textEl.querySelectorAll(".md-copy").forEach((b) => b.addEventListener("click", () => {
      navigator.clipboard.writeText(b.closest("pre").querySelector("code").textContent);
      b.textContent = "Copied";
    }));
    scrollThreadToBottom();
  };
  el.querySelector(".act-copy").addEventListener("click", () => navigator.clipboard.writeText(rawText || textEl.textContent));
  el.querySelector(".act-retry").addEventListener("click", () => retryAnswer(el));
  el.querySelector(".act-up").addEventListener("click", (e) => sendFeedback("helpful", e.currentTarget));
  el.querySelector(".act-down").addEventListener("click", (e) => sendFeedback("not_helpful", e.currentTarget));

  return {
    appendToken(text) {
      if (bubbleEl.hidden) bubbleEl.hidden = false;
      thinkingEl.hidden = true;
      rawText += text;
      // Re-render at most once per frame: smooth even for fast streams.
      if (!renderQueued) { renderQueued = true; requestAnimationFrame(paint); }
    },
    stopped() {
      thinkingEl.hidden = true;
      const note = document.createElement("div");
      note.className = "notice-inline stopped";
      note.textContent = "Stopped";
      noticesEl.appendChild(note);
    },
    setRoute(decision) {
      thinkingEl.hidden = true;
      pillEl.hidden = false;
      const M = window.OculizModels;
      const i = M ? M.info(decision.tool, decision.model, capabilities[decision.tool]?.label) : null;
      const labelEl = pillEl.querySelector(".route-label");
      const tierBadge = pillEl.querySelector(".tier-badge");
      if (i && i.model) {
        // An Oculiz model: logo, name, maker, how strong, what it costs.
        labelEl.innerHTML = `${M.chip(decision.tool, decision.model)}<span class="rl-maker">${escapeHtml(i.maker)}</span>${M.meter(i.level)}`;
        tierBadge.hidden = false;
        tierBadge.textContent = `${i.credits}× credits`;
        detailsInnerEl.innerHTML = `
          <div><b>Why this model:</b> ${escapeHtml(decision.reason)}</div>
          <div><b>Best for:</b> ${escapeHtml(i.model.best)}</div>
          <div class="rd-note">${escapeHtml(i.model.note)}</div>`;
      } else {
        // Oculiz's own AI is just "Oculiz AI" (never "built in" or the model behind it); a user's own AI keeps its name
        const label = /^oculiz_/.test(decision.tool || "") ? "Oculiz AI"
          : (capabilities[decision.tool]?.label || decision.tool) + (decision.model && decision.model !== "oculiz-ai" ? " · " + decision.model : "");
        labelEl.innerHTML = i && i.logo ? `${M.logoImg(i.logo)}<span class="ml-name">${escapeHtml(label)}</span>` : escapeHtml(label);
        const tier = modelTier(decision.tool, decision.model);
        if (tier) { tierBadge.hidden = false; tierBadge.textContent = tier; } else { tierBadge.hidden = true; }
        detailsInnerEl.innerHTML = `
          <div><b>Why:</b> ${escapeHtml(decision.reason)}</div>
          <div><b>Source:</b> ${escapeHtml((decision.source || "").replace("_", " "))}</div>`;
      }
    },
    addNotice(message) {
      const div = document.createElement("div");
      div.className = "notice-inline";
      div.textContent = "⚠ " + message;
      noticesEl.appendChild(div);
      scrollThreadToBottom();
    },
    setError(message) {
      thinkingEl.hidden = true;
      bubbleEl.hidden = false;
      bubbleEl.classList.add("is-error");
      textEl.textContent = message;
      cursorEl.remove();
    },
    finish(logId) {
      if (rawText) paint();
      cursorEl.remove();
      if (!textEl.textContent && !bubbleEl.classList.contains("is-error")) {
        bubbleEl.hidden = true;
      } else {
        actionsEl.hidden = false;
      }
      el.dataset.logId = logId;
    },
  };
}

function escapeHtml(s) {
  return (s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/** Ask again: the question before this answer, answered afresh. */
function retryAnswer(assistantEl) {
  if (sending) return;
  let prev = assistantEl.previousElementSibling;
  while (prev && !prev.classList.contains("msg-user")) prev = prev.previousElementSibling;
  if (!prev) return;
  const text = prev.querySelector(".msg-bubble").textContent;
  truncateFrom(prev, +prev.dataset.idx);
  els.transcript.value = text;
  send();
}

/* ---------------- Sending ---------------- */

// The whole current thread, oldest first, as the backend's ConversationMessage
// shape — the model sees the conversation, not just the latest message.
// Snapshot it BEFORE pushing the turn being sent.
function historyForRequest() {
  return currentMessages.map(({ role, text }) => ({ role, text }));
}

function buildRequestBody(transcript) {
  const extra = window.oculizHub?.chatContext?.() || {};
  return {
    transcript,
    history: historyForRequest(),
    ...buildContext(),
    library_ids: attachments.map((a) => a.libId).filter(Boolean),
    expert_id: extra.expert_id || null,
    project_id: extra.project_id || null,
    app_slug: chosenApp ? chosenApp.slug : null,
    user_override_tool: els.toolOverride.value || null,
    user_override_model: els.modelOverride.value || null,
    dry_run: els.dryRun.checked,
  };
}

let sending = false;
let sendAbort = null;
const SEND_ICON = els.sendBtn.innerHTML;
const STOP_ICON = '<svg viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none"/></svg>';
function setSending(on) {
  // The answer is complete (only worth a sound when it took a moment).
  if (on) setSending.at = performance.now();
  else if (sending && performance.now() - (setSending.at || 0) > 1500) window.OculizSound?.play("card");
  sending = on;
  els.sendBtn.classList.toggle("is-stop", on);
  els.sendBtn.innerHTML = on ? STOP_ICON : SEND_ICON;
  els.sendBtn.title = on ? "Stop" : "Send";
  els.sendBtn.disabled = false;
}

async function send() {
  if (sending) { sendAbort?.abort("user"); return; }  // the send button is "Stop" while answering
  const transcript = els.transcript.value.trim();
  if (!transcript) return;

  setSending(true);
  // a file still being read (a long PDF) goes with its words, never empty
  for (let i = 0; i < 600 && attachments.some((a) => a.reading); i++) await new Promise((r) => setTimeout(r, 100));
  sendAbort = new AbortController();
  const timeoutTimer = setTimeout(() => sendAbort?.abort("timeout"), RESPONSE_TIMEOUT_MS);
  const pastedNow = els.ctxPasted.value.trim();
  if (pastedNow) {
    const att = { name: `Pasted text ${new Date().toLocaleString().replace(/[/:]/g, "-")}.txt` };
    await saveToLibrary(att, { text: pastedNow, source: "pasted" });
    if (att.libId) attachments.push({ id: "paste", name: att.name, kind: "pasted", libId: att.libId });
  }
  const body = buildRequestBody(transcript);
  const sent = attachments.filter((a) => a.kind === "image" || a.kind === "text")
    .map((a) => ({ name: a.name, kind: a.kind === "image" ? "image" : "file", lib_id: a.libId || "", dataUrl: a.dataUrl }));
  addUserMessage(transcript, null, currentMessages.length, { files: sent });
  els.transcript.value = "";
  els.transcript.dispatchEvent(new Event("input"));
  clearAttachments();

  const assistant = addAssistantMessage();
  let sawToken = false;
  let logId = null;
  let assistantText = "";
  let assistantDecision = null;

  if (!body.dry_run) {
    await ensureConversation();
    const files = sent.filter((f) => f.lib_id).map(({ name, kind, lib_id }) => ({ name, kind, lib_id }));
    currentMessages.push({ role: "user", text: transcript, ...(files.length ? { files } : {}) });
    persistConversation();  // titled and listed right away, even if the answer fails
  }

  try {
    const res = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: sendAbort.signal,
    });
    if (!res.body) throw new Error("Streaming not supported by this browser.");

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buffer.indexOf("\n\n")) !== -1) {
        const raw = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const { event, payload } = parseSSE(raw);
        if (event === "route") {
          assistant.setRoute(payload);
          assistantDecision = payload;
        } else if (event === "token") {
          sawToken = true;
          assistantText += payload.text;
          assistant.appendToken(payload.text);
        } else if (event === "job") {
          window.oculizHub?.toast?.("Started in Background jobs");
        } else if (event === "notice") {
          assistant.addNotice(payload.message);
        } else if (event === "error") {
          assistant.setError("⚠ " + payload.message);
        }
      }
    }
    if (!sawToken && !body.dry_run) {
      assistant.setError("(no response — an error may have occurred, or this was route-only)");
    }
  } catch (err) {
    const why = sendAbort && sendAbort.signal.reason;
    if (why === "user") {
      assistant.stopped();
    } else if (why === "timeout" || err.name === "TimeoutError") {
      assistant.setError("⚠ Took too long to respond. Try again, or pick another AI with the sliders button.");
    } else {
      assistant.setError("Error: " + err.message);
    }
  } finally {
    clearTimeout(timeoutTimer);
    assistant.finish(logId);
    setSending(false);
    sendAbort = null;
    els.transcript.focus();
    if (!body.dry_run && sawToken) {
      currentMessages.push({ role: "assistant", text: assistantText, decision: assistantDecision });
      persistConversation();
    }
  }
}

/* ---------------- Voice (ongoing conversation mode) ---------------- */

// Fire-and-forget: lets the separate always-on-top overlay window (its own
// webview, polling GET /api/voice/status) mirror what's happening in here
// without relying on Tauri's event bridge, which proved unreliable earlier.
function postVoiceStatus(state, text) {
  fetch("/api/voice/status", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ state, text }),
  }).catch(() => {});
}

function setVoiceState(state, text) {
  els.voiceOverlay.dataset.state = state;
  els.voiceStatusText.textContent = text;
  postVoiceStatus(state, text);
}

let _voiceHideTimer = null;
function openVoiceOverlay() {
  clearTimeout(_voiceHideTimer);
  els.voiceOverlay.hidden = false;
  els.micBtn.classList.add("mic-live");
  els.micBtn.title = "End conversation";
  els.micBtn.setAttribute("aria-label", "End conversation");
  requestAnimationFrame(() => els.voiceOverlay.classList.add("open"));
}

function closeVoiceOverlay() {
  clearTimeout(_voiceHideTimer);
  els.voiceOverlay.classList.remove("open");
  els.micBtn.classList.remove("mic-live");
  els.micBtn.title = "Start a conversation with Oculiz (or hold Ctrl+O anywhere)";
  els.micBtn.setAttribute("aria-label", "Start conversation");
  _voiceHideTimer = setTimeout(() => (els.voiceOverlay.hidden = true), 320);
  postVoiceStatus("idle", "");
}

const RESPONSE_TIMEOUT_MS = 120000; // generous — local CPU models can be slow, but the UI must never hang forever

/* ---------------- Conversation mode (ongoing, Gemini/ChatGPT-style) ----------------
   Replaces the old one-shot push-to-talk: the mic button now toggles an
   ongoing back-and-forth that keeps listening -> answering -> listening
   again on its own, until the user explicitly ends it. Built on the exact
   same continuous turn loop the screen-share feature already uses
   (/api/live/turn), just with share_screen:false so no screen capture ever
   starts — this is audio-only. */

let conversationActive = false;
let conversationAbortController = null;

async function startConversation() {
  debugLog("startConversation called", { conversationActive });
  if (conversationActive) return;
  conversationActive = true;
  openVoiceOverlay();
  setVoiceState("listening", "Listening…");
  conversationLoop();
}

async function stopConversation() {
  debugLog("stopConversation called", { conversationActive, stack: new Error().stack });
  if (!conversationActive) return;
  conversationActive = false;
  try { conversationAbortController?.abort(); } catch {}
  await fetch("/api/conversation/stop", { method: "POST" }).catch(() => {});
  closeVoiceOverlay();
}

async function conversationLoop() {
  debugLog("conversationLoop started", {});
  let turnNum = 0;
  while (conversationActive) {
    turnNum++;
    debugLog("conversationLoop -> starting turn", { turnNum });
    const keepGoing = await runConversationTurn();
    debugLog("conversationLoop <- turn finished", { turnNum, keepGoing, conversationActive });
    if (!keepGoing) break;
    await new Promise((r) => setTimeout(r, 120)); // small breath between turns
  }
  debugLog("conversationLoop exiting", { turnNum, conversationActive });
  conversationActive = false;
  closeVoiceOverlay();
}

async function runConversationTurn() {
  conversationAbortController = new AbortController();
  const timeoutSignal = AbortSignal.timeout(RESPONSE_TIMEOUT_MS);
  const combinedSignal = AbortSignal.any([conversationAbortController.signal, timeoutSignal]);

  const body = {
    context: buildContext().context,
    history: historyForRequest(),
    user_override_tool: els.toolOverride.value || null,
    user_override_model: els.modelOverride.value || null,
    share_screen: false,
  };

  let assistant = null;
  let sawToken = false;
  let userText = "";
  let assistantText = "";
  let assistantDecision = null;
  let stoppedOrAborted = false;

  try {
    const res = await fetch("/api/live/turn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: combinedSignal,
    });
    if (!res.body) throw new Error("Streaming not supported by this browser.");

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buffer.indexOf("\n\n")) !== -1) {
        const raw = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const { event, payload } = parseSSE(raw);

        debugLog("conversation SSE event", { event });
        if (event === "listening") {
          setVoiceState("listening", "Listening…");
        } else if (event === "stopped") {
          stoppedOrAborted = true;
          debugLog("conversation got 'stopped' event", {});
        } else if (event === "silence") {
          // No speech this window — loop straight back to listening,
          // exactly the "still here, waiting for you" idle state a real
          // ongoing conversation needs.
        } else if (event === "transcribing") {
          setVoiceState("transcribing", "Transcribing…");
        } else if (event === "transcript") {
          userText = payload.text;
          setVoiceState("thinking", "Thinking…");
          await ensureConversation();
          currentMessages.push({ role: "user", text: userText });
          addUserMessage(userText);
          assistant = addAssistantMessage();
        } else if (event === "route") {
          assistant?.setRoute(payload);
          assistantDecision = payload;
          const toolLabel = capabilities[payload.tool]?.label || payload.tool;
          setVoiceState("thinking", `Asking ${toolLabel}…`);
        } else if (event === "token") {
          if (!sawToken) setVoiceState("answering", "Speaking…");
          sawToken = true;
          assistantText += payload.text;
          assistant?.appendToken(payload.text);
        } else if (event === "notice") {
          assistant?.addNotice(payload.message);
        } else if (event === "error") {
          assistant?.setError("⚠ " + payload.message);
        }
      }
    }
  } catch (err) {
    debugLog("conversation turn THREW", { name: err?.name, message: String(err) });
    if (err.name === "AbortError") {
      stoppedOrAborted = true;
    } else {
      // Transient turn error (network hiccup, a model timing out) —
      // surface it briefly but keep the conversation itself alive rather
      // than silently ending it out from under the user.
      setVoiceState("thinking", "That turn errored — still listening.");
    }
  } finally {
    if (assistant) assistant.finish(null);
    if (assistant && sawToken) {
      currentMessages.push({ role: "assistant", text: assistantText, decision: assistantDecision });
      persistConversation();
    }
    loadLogs().catch(() => {});
  }
  debugLog("runConversationTurn returning", { conversationActive, stoppedOrAborted });
  return conversationActive && !stoppedOrAborted;
}

els.micBtn.addEventListener("click", () => (conversationActive ? stopConversation() : startConversation()));
els.voiceCancel.addEventListener("click", () => stopConversation());

function parseSSE(raw) {
  const lines = raw.split("\n");
  let event = "message";
  let data = "{}";
  for (const line of lines) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    if (line.startsWith("data:")) data = line.slice(5).trim();
  }
  return { event, payload: JSON.parse(data) };
}

els.sendBtn.addEventListener("click", send);
els.transcript.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!sending) send(); }
});

/* ---------------- Feedback + activity log ---------------- */

async function sendFeedback(feedback, btn) {
  const msgEl = btn.closest(".msg");
  const logId = msgEl?.dataset.logId;
  btn.parentElement.querySelectorAll(".act-up, .act-down").forEach((b) => b.classList.remove("active-up", "active-down"));
  btn.classList.add(feedback === "helpful" ? "active-up" : "active-down");
  if (!logId) return;
  await fetch(`/api/logs/${logId}/feedback?feedback=${feedback}`, { method: "POST" });
}

async function loadLogs() {
  const res = await fetch("/api/logs?limit=30");
  const entries = await res.json();
  els.logsList.innerHTML = entries.map((e) => {
    const d = e.decision;
    return `<div class="log-entry">
      <div class="log-top"><span>${new Date(e.timestamp).toLocaleTimeString()}</span><span>${e.status}${e.latency_ms ? " · " + Math.round(e.latency_ms) + "ms" : ""}</span></div>
      <div>"${escapeHtml(e.transcript).slice(0, 80)}"</div>
      <div class="log-route">→ ${d.tool} / ${d.model} <span class="muted">(${d.source})</span></div>
    </div>`;
  }).join("") || `<p class="muted" style="padding:8px">No activity yet.</p>`;
}

/* ---------------- Settings / Accounts ---------------- */

const PROVIDER_KEY_FOR_TOOL = {
  openrouter: "openrouter",
  gemini: "google", claude: "anthropic", gpt4o: "openai", perplexity: "perplexity",
  mistral: "mistral", deepseek: "deepseek",
};
const PROVIDER_CONNECT_INFO = {
  openrouter: {
    url: "https://openrouter.ai/settings/keys",
    note: "One key, every major lab — and the only way Oculiz can read your screen for free.",
    free: false,
  },
  gemini: { url: "https://aistudio.google.com/apikey", note: "Free, no credit card — click Create API key, then paste it below.", free: true },
  claude: { url: "https://console.anthropic.com/settings/keys", note: "Separate from Claude Pro — a small prepaid API balance is required.", free: false },
  gpt4o: { url: "https://platform.openai.com/api-keys", note: "Separate from ChatGPT Plus — a small prepaid API balance is required.", free: false },
  perplexity: { url: "https://www.perplexity.ai/settings/api", note: "Separate from Perplexity Pro — a small prepaid API balance is required.", free: false },
  mistral: { url: "https://console.mistral.ai/api-keys/", note: "Has a limited free-tier quota, then a small prepaid API balance.", free: false },
  deepseek: { url: "https://platform.deepseek.com/api_keys", note: "Very low-cost prepaid API balance.", free: false },
};
const SETUP_ORDER = ["openrouter", "ollama", "gemini", "claude", "gpt4o", "mistral", "deepseek", "perplexity"];

async function openExternal(url) {
  await fetch("/api/open-external", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }),
  });
}

// {store, keys: {provider: {connected, masked, added_at}}} from GET /api/keys.
// Metadata only — the backend never sends a key back out.
let keyMeta = { store: "the system keyring", keys: {} };

async function loadKeyMetadata() {
  try {
    const res = await fetch("/api/keys");
    keyMeta = await res.json();
  } catch {
    keyMeta = { store: "the system keyring", keys: {} };
  }
}

function showKeyError(row, message) {
  let el = row.querySelector(".key-error");
  if (!el) {
    el = document.createElement("p");
    el.className = "key-error";
    row.appendChild(el);
  }
  el.textContent = "⚠ " + message;
}


function formatAdded(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d)) return "";
  return `Added ${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
}

// The "· 446 models · 14 free with vision" line that makes OpenRouter's
// pitch concrete. Counts come from its live catalogue, so they stay true.
function openrouterFacts(cap) {
  if (!cap || !cap.total_models) return "";
  const parts = [`${cap.total_models} models`];
  if (cap.free_vision_models) parts.push(`${cap.free_vision_models} free ones can read images`);
  return parts.join(" · ");
}

function renderOllamaRow(cap) {
  const models = cap.models || [];
  const status = !cap.server_running
    ? "Not detected. Install it (free), then reopen this screen."
    : models.length
      ? `Running — ${models.length} model${models.length > 1 ? "s" : ""} available: ${models.join(", ")}`
      : 'Running, but no models pulled yet — run e.g. "ollama pull mistral" in a terminal, then click Re-check.';
  return `<div class="provider-row" data-tool="ollama">
    <div class="provider-row-top">
      <span class="status-dot ${cap.connected ? "connected" : ""}"></span>
      <span class="p-label">Ollama (local)</span>
      <span class="free-badge">No API key</span>
      <button class="ghost-btn get-key-link ollama-install-link" style="margin-left:auto">${cap.server_running ? "Browse models ↗" : "Install ↗"}</button>
    </div>
    <p class="provider-note">Runs entirely on this PC — completely free, private, works offline. Can run Mistral,
      DeepSeek-R1, Llama, Qwen, and more, whatever you pull. ${status}</p>
    <div class="provider-row-input"><button class="ghost-btn refresh-ollama">Re-check</button></div>
  </div>`;
}

function renderKeyedRow(toolKey, cap) {
  const info = PROVIDER_CONNECT_INFO[toolKey];
  const provider = PROVIDER_KEY_FOR_TOOL[toolKey];
  const meta = keyMeta.keys?.[provider] || {};
  const featured = toolKey === "openrouter";
  const facts = featured ? openrouterFacts(cap) : "";

  // Connected providers collapse to one line (masked key + when it was
  // added) with the paste field hidden behind "Replace" — the state you're
  // in most of the time is "already set up", and that shouldn't look like
  // an empty form.
  const detail = cap.connected
    ? `<span class="key-mask" title="last four characters">${meta.masked || "key set"}</span>
       ${meta.added_at ? `<span class="key-added">${formatAdded(meta.added_at)}</span>` : ""}`
    : "";
  // Facts ride on the note line: the top line has to stay one row at any
  // window width, and it already carries the mask, date and buttons.
  const note = facts ? `${info.note} <span class="key-facts">${facts}</span>` : info.note;

  return `<div class="provider-row key-row${featured ? " key-row-featured" : ""}" data-provider="${provider}">
    <div class="provider-row-top">
      <span class="status-dot ${cap.connected ? "connected" : ""}"></span>
      <span class="p-label">${cap.label}</span>
      ${featured ? '<span class="free-badge">One key · many models</span>' : ""}
      ${info.free ? '<span class="free-badge">Free</span>' : ""}
      <span class="key-detail">${detail}</span>
      <span class="key-actions">
        ${cap.connected
          ? '<button class="ghost-btn replace-key">Replace</button><button class="ghost-btn remove-key">Remove</button>'
          : `<button class="ghost-btn get-key-link" data-url="${info.url}">Create key ↗</button>`}
      </span>
    </div>
    <p class="provider-note">${note}</p>
    <div class="provider-row-input"${cap.connected ? ' hidden' : ""}>
      <input type="password" placeholder="Paste API key" />
      <button class="ghost-btn save-key">Save</button>
    </div>
  </div>`;
}

let voicesLoaded = false;

async function loadVoiceSettings() {
  try {
    const res = await fetch("/api/voice/voices");
    const data = await res.json();
    els.voiceSelect.innerHTML =
      `<option value="">System default</option>` +
      data.voices.map((v) => {
        const genderTag = v.gender !== "unknown" ? ` (${v.gender})` : "";
        return `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)}${genderTag}</option>`;
      }).join("");
    els.voiceSelect.value = data.selected || "";
    els.voiceRateSelect.value = String(data.rate || 185);
    voicesLoaded = true;
  } catch {
    els.voiceSelect.innerHTML = `<option value="">Couldn't load voices</option>`;
  }
}

async function saveVoiceSelection() {
  await fetch("/api/voice/voices/select", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ voice_id: els.voiceSelect.value, rate: Number(els.voiceRateSelect.value) }),
  });
}

els.voiceSelect.addEventListener("change", saveVoiceSelection);
els.voiceRateSelect.addEventListener("change", saveVoiceSelection);
els.voiceTestBtn.addEventListener("click", () => fetch("/api/voice/test", { method: "POST" }));

/* ---------------- Global hotkey (quick-access panel) ---------------- */
// The binding is stored/parsed on the Rust side as e.g. "Ctrl+Shift+KeyO" —
// the exact spelling of the DOM's KeyboardEvent.code, so what's captured
// here can be sent straight through with no separate mapping table to keep
// in sync (see main.rs's code_from_spec).

function humanizeHotkeyToken(token) {
  if (token.startsWith("Key")) return token.slice(3);
  if (token.startsWith("Digit")) return token.slice(5);
  return token; // Space, F1-F12, Tab, Escape already read fine as-is
}
function humanizeHotkey(binding) {
  return binding.split("+").map(humanizeHotkeyToken).join("+");
}

async function loadHotkeyDisplay() {
  const invoke = window.__TAURI__?.core?.invoke;
  if (!invoke) return; // dev-mode-in-a-browser, no Tauri bridge — leave the placeholder
  try {
    const binding = await invoke("get_global_hotkey");
    els.hotkeyDisplay.textContent = humanizeHotkey(binding);
  } catch {
    // leave whatever was last shown
  }
}

const SUPPORTED_HOTKEY_CODES = new Set([
  ...Array.from({ length: 26 }, (_, i) => "Key" + String.fromCharCode(65 + i)),
  ...Array.from({ length: 10 }, (_, i) => "Digit" + i),
  ...Array.from({ length: 12 }, (_, i) => "F" + (i + 1)),
  "Space", "Tab", "Escape",
]);

let recordingHotkey = false;

function stopRecordingHotkey() {
  if (!recordingHotkey) return;
  recordingHotkey = false;
  els.hotkeyRow.classList.remove("recording");
  els.hotkeyHint.hidden = true;
}

els.hotkeyChangeBtn.addEventListener("click", () => {
  recordingHotkey = true;
  els.hotkeyRow.classList.add("recording");
  els.hotkeyHint.hidden = false;
  els.hotkeyError.hidden = true;
  els.hotkeyDisplay.textContent = "Press keys…";
});

document.addEventListener("keydown", async (e) => {
  if (!recordingHotkey) return;
  e.preventDefault();
  if (e.key === "Escape") {
    stopRecordingHotkey();
    loadHotkeyDisplay();
    return;
  }
  if (!SUPPORTED_HOTKEY_CODES.has(e.code)) return; // a bare modifier on its own — keep waiting for the real key

  const parts = [];
  if (e.ctrlKey) parts.push("Ctrl");
  if (e.shiftKey) parts.push("Shift");
  if (e.altKey) parts.push("Alt");
  if (e.metaKey) parts.push("Meta");
  if (parts.length === 0) {
    els.hotkeyError.textContent = "Include at least one modifier (Ctrl, Alt, or Shift).";
    els.hotkeyError.hidden = false;
    return;
  }
  parts.push(e.code);
  const binding = parts.join("+");
  stopRecordingHotkey();

  const invoke = window.__TAURI__?.core?.invoke;
  try {
    await invoke("set_global_hotkey", { binding });
    els.hotkeyDisplay.textContent = humanizeHotkey(binding);
    els.hotkeyError.hidden = true;
  } catch (err) {
    els.hotkeyError.textContent = String(err?.message || err || "Couldn't set that shortcut — it may already be in use.");
    els.hotkeyError.hidden = false;
    loadHotkeyDisplay();
  }
});

/* ---------------- Account (sign in / sign out) ---------------- */

const AUTH_TOKEN_KEY = "oculiz_session_token";
let currentUser = null;
let authMode = "login"; // "login" | "register"

function authToken() {
  try { return localStorage.getItem(AUTH_TOKEN_KEY); } catch { return null; }
}
function setAuthToken(token) {
  try { token ? localStorage.setItem(AUTH_TOKEN_KEY, token) : localStorage.removeItem(AUTH_TOKEN_KEY); } catch {}
}
function authHeaders() {
  const token = authToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function loadAccount() {
  const token = authToken();
  if (!token) { currentUser = null; renderAccountStatus(); return; }
  try {
    const res = await fetch("/api/auth/me", { headers: authHeaders() });
    const data = await res.json();
    currentUser = data.user || null;
    if (!currentUser) setAuthToken(null); // session expired server-side
  } catch {
    currentUser = null;
  }
  renderAccountStatus();
}

function renderAccountStatus() {
  if (!els.accountStatus) return;
  if (currentUser) {
    const initial = (currentUser.display_name || currentUser.email || "?").trim()[0]?.toUpperCase() || "?";
    els.accountStatus.innerHTML = `
      <div class="account-card">
        <span class="account-avatar">${currentUser.avatar_url ? `<img src="${escapeHtml(currentUser.avatar_url)}" alt="" />` : initial}</span>
        <div class="account-info">
          <div class="account-name">${escapeHtml(currentUser.display_name || currentUser.email)}</div>
          <div class="account-email">${escapeHtml(currentUser.email)}</div>
        </div>
        <button class="ghost-btn" id="accountSignOutBtn">Sign out</button>
      </div>`;
    $("#accountSignOutBtn")?.addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST", headers: authHeaders() });
      setAuthToken(null);
      currentUser = null;
      renderAccountStatus();
    });
  } else {
    els.accountStatus.innerHTML = `
      <div class="account-card">
        <span class="account-signed-out">Not signed in</span>
        <button class="ghost-btn" id="accountSignInBtn" style="margin-left:auto">Sign in</button>
      </div>`;
    $("#accountSignInBtn")?.addEventListener("click", openAuthModal);
  }
}

async function openAuthModal() {
  els.authError.hidden = true;
  els.authOverlay.hidden = false;
  requestAnimationFrame(() => els.authOverlay.classList.add("open"));

  // Only show an OAuth button if it can actually complete — either Oculiz
  // has its own registered app for it, or the user already pasted their own
  // developer credentials in Settings. Otherwise it's a guaranteed error.
  els.authGoogleBtn.hidden = true;
  els.authAppleBtn.hidden = true;
  try {
    const providers = await (await fetch("/api/auth/providers")).json();
    if (providers.google?.oculiz_managed || providers.google?.configured) els.authGoogleBtn.hidden = false;
    if (providers.apple?.oculiz_managed || providers.apple?.configured) els.authAppleBtn.hidden = false;
  } catch { /* leave both hidden — email/password still works */ }
  els.authDivider.hidden = els.authGoogleBtn.hidden && els.authAppleBtn.hidden;
}
let _authHideTimer = null;
function closeAuthModal() {
  clearTimeout(_authHideTimer);
  els.authOverlay.classList.remove("open");
  _authHideTimer = setTimeout(() => (els.authOverlay.hidden = true), 320);
}
els.closeAuth.addEventListener("click", closeAuthModal);
els.authOverlay.addEventListener("click", (e) => { if (e.target === els.authOverlay) closeAuthModal(); });

function setAuthMode(mode) {
  authMode = mode;
  els.authSubmit.textContent = mode === "login" ? "Sign in" : "Create account";
  els.authDisplayName.hidden = mode === "login";
  els.authToggleText.textContent = mode === "login" ? "Don't have an account?" : "Already have an account?";
  els.authToggleLink.textContent = mode === "login" ? "Create one" : "Sign in";
}
els.authToggleLink.addEventListener("click", (e) => { e.preventDefault(); setAuthMode(authMode === "login" ? "register" : "login"); });

function showAuthError(msg) {
  els.authError.textContent = msg;
  els.authError.hidden = false;
}

async function applySession(session) {
  setAuthToken(session.token);
  currentUser = session.user;
  renderAccountStatus();
  closeAuthModal();
}

els.authSubmit.addEventListener("click", async () => {
  const email = els.authEmail.value.trim();
  const password = els.authPassword.value;
  if (!email || !password) { showAuthError("Enter your email and password."); return; }
  const path = authMode === "login" ? "/api/auth/login" : "/api/auth/register";
  const body = authMode === "login"
    ? { email, password }
    : { email, password, display_name: els.authDisplayName.value.trim() || null };
  try {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await res.json();
    if (!res.ok) { showAuthError(data.detail || "Something went wrong."); return; }
    await applySession(data);
  } catch {
    showAuthError("Couldn't reach Oculiz's backend.");
  }
});

async function pollAuthPending(tries = 30) {
  for (let i = 0; i < tries; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    try {
      const res = await fetch("/api/auth/pending", { method: "POST" });
      const data = await res.json();
      if (data.session) { await applySession(data.session); return; }
      if (data.error) { showAuthError(String(data.error)); return; }
    } catch { /* keep polling */ }
  }
}

els.authGoogleBtn.addEventListener("click", async () => {
  els.authError.hidden = true;
  try {
    const res = await fetch("/api/auth/oauth/google/start", { method: "POST" });
    const data = await res.json();
    if (!res.ok) { showAuthError(data.detail || "Google sign-in isn't set up yet — add its credentials in Settings."); return; }
    pollAuthPending();
  } catch { showAuthError("Couldn't start Google sign-in."); }
});
els.authAppleBtn.addEventListener("click", async () => {
  els.authError.hidden = true;
  try {
    const res = await fetch("/api/auth/oauth/apple/start", { method: "POST" });
    const data = await res.json();
    if (!res.ok) { showAuthError(data.detail || "Apple sign-in isn't set up yet — add its credentials in Settings."); return; }
    pollAuthPending();
  } catch { showAuthError("Couldn't start Apple sign-in."); }
});

/* ---------------- Connect Apps + sign-in provider credentials ---------------- */

// Connect Apps lives in apps.js (window.OculizApps): one Connect button per app.
async function renderAppList() {
  if (window.OculizApps) await window.OculizApps.mount(els.appList);
}

function renderAuthProviderRow(id, provider) {
  if (provider.oculiz_managed) {
    return `<div class="provider-row" data-authprovider="${id}">
      <div class="provider-row-top">
        <span class="status-dot connected"></span>
        <span class="p-label">${escapeHtml(provider.label)}</span>
        <span class="managed-badge" style="margin-left:auto">via Oculiz</span>
      </div>
      <p class="provider-note">Ready to use — no setup needed. Click "Continue with ${escapeHtml(provider.label)}" above.</p>
    </div>`;
  }
  const appleExtra = id === "apple" ? `
    <input type="text" class="ap-apple-team" placeholder="Team ID" />
    <input type="text" class="ap-apple-key" placeholder="Key ID" />
    <input type="password" class="ap-apple-pk" placeholder="Private key (.p8 contents)" />` : "";
  return `<div class="provider-row" data-authprovider="${id}">
    <div class="provider-row-top">
      <span class="status-dot ${provider.configured ? "connected" : ""}"></span>
      <span class="p-label">${escapeHtml(provider.label)}</span>
      <button class="ghost-btn get-key-link" data-url="${provider.docs_url}" style="margin-left:auto">Get credentials ↗</button>
    </div>
    <div class="provider-row-input stacked">
      <input type="text" class="ap-client-id" placeholder="Client ID" />
      ${id !== "apple" ? '<input type="password" class="ap-client-secret" placeholder="Client Secret" />' : ""}
      ${appleExtra}
    </div>
    <div class="provider-row-connect"><button class="ghost-btn ap-save">Save credentials</button></div>
  </div>`;
}

async function renderAuthProviderList() {
  let providers = {};
  try { providers = await (await fetch("/api/auth/providers")).json(); } catch {}
  // Oculiz-managed providers need zero configuration — nothing to show for
  // them here. Only surface the ones a user could actually do something
  // about by pasting in their own developer app credentials.
  const needsSetup = Object.entries(providers).filter(([, p]) => !p.oculiz_managed);
  els.authProviderAdvanced.hidden = needsSetup.length === 0;
  els.authProviderList.innerHTML = needsSetup.map(([id, p]) => renderAuthProviderRow(id, p)).join("");

  els.authProviderList.querySelectorAll(".get-key-link").forEach((btn) => btn.addEventListener("click", () => openExternal(btn.dataset.url)));
  els.authProviderList.querySelectorAll(".ap-save").forEach((btn) => btn.addEventListener("click", async (e) => {
    const row = e.target.closest(".provider-row");
    const id = row.dataset.authprovider;
    const clientId = row.querySelector(".ap-client-id").value.trim();
    if (!clientId) return;
    const body = { client_id: clientId };
    const secretInput = row.querySelector(".ap-client-secret");
    if (secretInput) body.client_secret = secretInput.value.trim() || null;
    if (id === "apple") {
      body.apple_team_id = row.querySelector(".ap-apple-team").value.trim() || null;
      body.apple_key_id = row.querySelector(".ap-apple-key").value.trim() || null;
      body.apple_private_key = row.querySelector(".ap-apple-pk").value.trim() || null;
    }
    await fetch(`/api/auth/providers/${id}/credentials`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    await renderAuthProviderList();
  }));
}

function formatUsd(n) {
  return "$" + (Number(n) || 0).toFixed(2);
}

async function renderProStatus() {
  let status;
  try {
    status = await (await fetch("/api/pro/status")).json();
  } catch {
    els.proStatus.innerHTML = `<p class="muted">Couldn't reach Oculiz Pro right now.</p>`;
    return;
  }

  if (!status.configured) {
    els.proStatus.innerHTML = `<div class="pro-card"><div class="pro-card-title">Coming soon</div>
      <p class="muted">Stronger models and more credits.</p></div>`;
    return;
  }

  if (!status.connected) {
    els.proStatus.innerHTML = `
      <div class="pro-card">
        <div class="pro-card-title">Free plan</div>
        <p class="muted">Pro includes Claude, GPT, Gemini, Grok and more.</p>
        <button id="proUpgradeBtn" class="ghost-btn pro-upgrade-btn">Upgrade to Oculiz Pro</button>
      </div>`;
    $("#proUpgradeBtn").addEventListener("click", async () => {
      const btn = $("#proUpgradeBtn");
      btn.disabled = true;
      btn.textContent = "Opening checkout…";
      try {
        const res = await fetch("/api/pro/checkout/start", { method: "POST" });
        if (!res.ok) throw new Error((await res.json()).detail || "Couldn't start checkout");
        btn.textContent = "Complete payment in your browser…";
        pollProCheckout();
      } catch (e) {
        btn.disabled = false;
        btn.textContent = "Upgrade to Oculiz Pro";
        els.proStatus.insertAdjacentHTML("beforeend", `<p class="hotkey-error">${escapeHtml(String(e.message || e))}</p>`);
      }
    });
    return;
  }

  const usage = status.usage_this_period || {};
  const allowance = status.monthly_allowance_usd || 0;
  const spent = usage.cost_usd || 0;
  const pct = allowance ? Math.min(100, Math.round((spent / allowance) * 100)) : 0;
  const renews = status.current_period_end
    ? new Date(status.current_period_end * 1000).toLocaleDateString()
    : "—";

  els.proStatus.innerHTML = `
    <div class="pro-card">
      <div class="pro-card-title">${status.active ? "Oculiz Pro" : `Oculiz Pro · ${escapeHtml(status.status || "inactive")}`}</div>
      ${status.active ? `
        <div class="pro-usage-row">
          <div class="pro-usage-bar"><div class="pro-usage-fill" style="width:${pct}%"></div></div>
          <span class="muted">${formatUsd(spent)} of ${formatUsd(allowance)} used this period</span>
        </div>
        <p class="muted">${usage.requests || 0} requests · renews ${renews}</p>
      ` : `
        <p class="muted">Not active. Check your payment method.</p>
      `}
      <button id="proDisconnectBtn" class="ghost-btn">Disconnect this device</button>
      <p class="muted pro-disconnect-note">Your subscription continues. Cancel it with Stripe.</p>
    </div>`;
  $("#proDisconnectBtn").addEventListener("click", async () => {
    await fetch("/api/pro/disconnect", { method: "POST" });
    await loadCapabilities();
    renderProStatus();
  });
}

let _proCheckoutPoll = null;
function pollProCheckout(tries = 60) {
  clearInterval(_proCheckoutPoll);
  _proCheckoutPoll = setInterval(async () => {
    tries -= 1;
    const res = await fetch("/api/pro/status").catch(() => null);
    const status = res && res.ok ? await res.json() : null;
    if (status && status.connected) {
      clearInterval(_proCheckoutPoll);
      await loadCapabilities();
      renderProStatus();
    } else if (tries <= 0) {
      clearInterval(_proCheckoutPoll);
      renderProStatus();
    }
  }, 2000);
}

function renderSettings() {
  if (!voicesLoaded) loadVoiceSettings();
  loadHotkeyDisplay();
  renderAccountStatus();
  renderProStatus();
  renderAppList();
  renderAuthProviderList();
  // Key metadata (masked key, added date) arrives async; re-render once it
  // lands rather than blocking the whole Settings screen on it.
  if (!keyMeta.loaded) {
    loadKeyMetadata().then(() => { keyMeta.loaded = true; renderSettings(); });
  }

  // Phase 7: what each companion profile sends (Files: names, sizes, dates; text only when needed).
  loadPolicies();
  loadGrants();
  loadTrash();
  loadPacks();
  loadDid();
  loadAutopilot();
  loadEngine();
  loadDebugTrace();

  // Connect AI: the searchable provider picker, model choice, key check and
  // connected list live in connect.js.
  if (window.OculizConnect) window.OculizConnect.mount(els.providerList);
}

window.oculizRefreshCapabilities = async () => { await loadCapabilities(); await loadStatus(); };

// For hub.js (sidebar, studios, library...) and onboarding.js.
window.oculizApp = {
  showView,
  startNewChat,
  loadConversation,
  renderConversationList,
  renderSettings,
  openSettings(panel) { renderSettings(); showView("settings"); if (panel) setSettingsPanel(panel); },
  get conversationId() { return currentConversationId; },
  setComposer(text, send) {
    showView("chat");
    els.transcript.value = text;
    els.transcript.dispatchEvent(new Event("input"));
    els.transcript.focus();
    if (send) els.sendBtn.click();
  },
};

/* ---------------- Init ---------------- */

(async function init() {
  // History first, and never blocked: a failing status check must not hide the user's chats.
  renderConversationList().catch(() => {});
  try { await loadCapabilities(); } catch (e) { debugLog("init: capabilities failed", { message: String(e) }); }
  try { await loadStatus(); } catch (e) { debugLog("init: status failed", { message: String(e) }); }
  try { loadAccount(); } catch (e) { /* account card retries on its own */ }
  const anyConnected = Object.values(capabilities).some((c) => c.connected);
  if (!anyConnected && !window.oculizHub) {
    renderSettings();
    showView("settings");
  }
})();
})();
