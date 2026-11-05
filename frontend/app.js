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
  widgetMic: $("#widgetMic"),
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
  els.chatView.classList.toggle("view-active", name === "chat");
  els.settingsView.classList.toggle("view-active", name === "settings");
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
    '<option value="">Auto</option>' + (cap?.models || []).map((m) => `<option value="${m}">${m}</option>`).join("");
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
    guideActive = false;
    els.app.classList.remove("live-active", "live-review", "live-listening", "guide-active");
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
  els.widgetReviewChat.innerHTML = recent.map((m) => {
    const chip = m.role === "user" && m.screen !== undefined
      ? `<span class="wmsg-chip${m.screen ? "" : " off"}">${m.screen ? "📷 screen" : "no screen"}</span>`
      : "";
    const notices = (m.notices || []).map((n) => `<div class="wmsg-notice">${escapeHtml(n)}</div>`).join("");
    return `
    <div class="wmsg wmsg-${m.role}">
      <div class="wmsg-label">${m.role === "user" ? "You" : "Oculiz"}${chip}</div>
      ${notices}${escapeHtml(m.text)}
    </div>`;
  }).join("");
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


/* ---------------- Guide mode (screen-aware typed chat) ---------------- */
// The screen-share button starts Guide mode: Oculiz shrinks to the floating
// widget beside the user's app, and every message they type there carries
// one fresh screenshot of the screen under their cursor, taken at the moment
// they send — never in the background. Oculiz hides its own windows for that
// instant so the widget never covers what they're asking about. Answers come
// back as short, screen-grounded steps (backend GUIDE_INSTRUCTIONS). The mic
// button in the widget switches to the voice live loop instead.
let guideActive = false;
let guideBusy = false;
const CAPTURE_FAILED = "Couldn't capture your screen — answering from your message only.";

async function startGuide() {
  if (guideActive || liveActive || liveStarting) return;
  let status = { permitted: true };
  try { status = await (await fetch("/api/screen/status")).json(); } catch {}
  if (!status.permitted) {
    addAssistantMessage().setError("⚠ " + status.help);
    return;
  }
  guideActive = true;
  liveMessages = [];
  liveLastShotB64 = null;
  els.screenShareBtn.classList.add("sharing");
  els.app.classList.remove("live-active", "live-review");
  els.app.classList.add("guide-active");
  els.widgetBar.hidden = false;
  els.widgetInput.placeholder = "Ask about your screen…";
  populateWidgetSelectors();
  renderReviewWidget();
  postVoiceStatus("guide", "Oculiz sees your screen when you send a message");
  try {
    await invokeTauri("set_float_mode", { enabled: true });
    await invokeTauri("set_overlay_visible", { visible: true });
    await invokeTauri("resize_widget", { tall: true }); // also refocuses the widget
  } catch (err) {
    debugLog("startGuide window op failed", { message: String(err) });
  }
  els.widgetInput.focus();
}

async function stopGuide() {
  if (!guideActive) return;
  guideActive = false;
  els.app.classList.remove("guide-active");
  els.widgetInput.placeholder = "Reply or ask more…";
  postVoiceStatus("idle", "");
  await invokeTauri("set_overlay_visible", { visible: false }).catch(() => {});
  if (liveMessages.length) {
    els.app.classList.add("live-review");
    renderReviewWidget();
    await invokeTauri("resize_widget", { tall: true }).catch(() => {});
  } else {
    await exitFloat();
  }
}

// One screenshot, with Oculiz's own windows hidden for the instant it's
// taken. Always restores them, even if the capture call throws.
async function captureForGuide() {
  try {
    await invokeTauri("hide_for_capture", { hidden: true });
    await new Promise((r) => setTimeout(r, 150)); // let the window server repaint without us
    const res = await fetch("/api/screen/capture", { method: "POST" });
    return await res.json();
  } catch {
    return { ok: false, error: CAPTURE_FAILED };
  } finally {
    await invokeTauri("hide_for_capture", { hidden: false }).catch(() => {});
  }
}

async function sendGuideMessage(text) {
  if (guideBusy) return;
  guideBusy = true;
  els.widgetSend.disabled = true;
  const userMsg = { role: "user", text, screen: true };
  const reply = { role: "assistant", text: "Looking at your screen…", notices: [] };
  liveMessages.push(userMsg, reply);
  renderReviewWidget();

  const shot = await captureForGuide();
  if (shot.ok) {
    liveLastShotB64 = shot.image_b64;
    userMsg.image = "data:image/jpeg;base64," + shot.image_b64;
  } else {
    userMsg.screen = false;
    reply.notices.push(shot.error || CAPTURE_FAILED);
  }
  reply.text = "…";
  renderReviewWidget();

  await ensureConversation();
  const history = historyForRequest();
  currentMessages.push({ role: "user", text, screen_attached: !!shot.ok });
  const body = {
    transcript: text,
    history,
    context: {},
    guide_mode: true,
    attached_images_b64: shot.ok ? [shot.image_b64] : null,
    image_labels: shot.ok ? [`now: ${shot.label || "screen"}`] : null,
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
        else if (event === "token") { acc += payload.text; reply.text = acc; renderReviewWidget(); }
        else if (event === "notice") { reply.notices.push(payload.message); renderReviewWidget(); }
        else if (event === "error") { reply.text = "⚠ " + payload.message; renderReviewWidget(); }
      }
    }
  } catch (e) {
    reply.text = "⚠ " + e.message;
    renderReviewWidget();
  } finally {
    guideBusy = false;
    els.widgetSend.disabled = false;
    els.widgetInput.focus();
  }
  if (acc) currentMessages.push({ role: "assistant", text: acc, decision });
  persistConversation();
  loadLogs().catch(() => {});
}

els.widgetMic.addEventListener("click", async () => {
  // Switch from typed guidance to talking: same floating widget, voice loop.
  guideActive = false;
  els.app.classList.remove("guide-active");
  els.widgetInput.placeholder = "Reply or ask more…";
  await startLiveShare();
});

els.screenShareBtn.addEventListener("click", () => {
  if (liveActive) return stopLiveShare();
  if (guideActive) return stopGuide();
  return startGuide();
});
els.widgetStop.addEventListener("click", () => { debugLog("widgetStop click handler fired", {}); stopLiveShare(); });
els.widgetExit.addEventListener("click", () => {
  debugLog("widgetExit click handler fired", { guideActive });
  if (guideActive) stopGuide(); else exitFloat();
});
els.widgetSend.addEventListener("click", () => {
  const text = els.widgetInput.value.trim();
  if (!text) return;
  els.widgetInput.value = "";
  if (guideActive) sendGuideMessage(text); else sendFromReview(text);
});
els.widgetInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); els.widgetSend.click(); }
});

// The overlay window's own "Stop sharing" button lives in a separate webview.
// It POSTs /api/live/stop, which raises a one-shot flag we poll here so this
// window winds the session down too. Consumed-once trigger — never races our
// own state (see the earlier pin-button flicker post-mortem).
setInterval(async () => {
  try {
    const res = await fetch("/api/float-mode/stop");
    const data = await res.json();
    if (data.stop_requested) {
      debugLog("float-mode/stop poll saw stop_requested", { liveActive });
      if (liveActive) stopLiveShare();
      else if (guideActive) stopGuide();
    }
  } catch {
    // backend not reachable — ignore
  }
}, 700);

/* ---------------- Chat history sidebar ---------------- */

let _sidebarHideTimer = null;
els.sidebarBtn.addEventListener("click", async () => {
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

function startNewChat() {
  currentConversationId = null;
  currentMessages = [];
  resetThread();
  closeSidebar();
  showView("chat");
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
}

async function loadConversation(id) {
  const res = await fetch(`/api/conversations/${id}`);
  if (!res.ok) return;
  const doc = await res.json();
  currentConversationId = doc.id;
  currentMessages = doc.messages || [];
  resetThread();
  for (const m of currentMessages) {
    if (m.role === "user") {
      addUserMessage(m.text);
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
}

async function persistConversation() {
  if (!currentConversationId) return;
  try {
    await fetch(`/api/conversations/${currentConversationId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: currentMessages }),
    });
  } catch {
    // best-effort — losing local history persistence shouldn't break the chat
  }
}

let _activityHideTimer = null;
els.activityBtn.addEventListener("click", async () => {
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
const TEXT_ATTACHMENT_MAX_CHARS = 12000;

els.contextToggle.addEventListener("click", () => {
  els.fileInput.click();
  // Also reveal the paste-text field / attachment chips underneath — the
  // "+" button is now the only way to open this row, since its own job is
  // opening the native file picker rather than toggling a menu.
  els.composerChiprow.classList.add("open");
});
els.ctxPasted.addEventListener("input", renderAttachments);

els.fileInput.addEventListener("change", async () => {
  const files = [...els.fileInput.files];
  els.fileInput.value = ""; // allow re-selecting the same file later
  for (const file of files) {
    const id = "att" + ++attachmentSeq;
    if (file.type.startsWith("image/")) {
      const dataUrl = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.readAsDataURL(file);
      });
      attachments.push({ id, name: file.name, kind: "image", dataUrl });
    } else {
      const content = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => resolve("");
        reader.readAsText(file);
      });
      attachments.push({ id, name: file.name, kind: "text", content: content.slice(0, TEXT_ATTACHMENT_MAX_CHARS) });
    }
  }
  renderAttachments();
});

function renderAttachments() {
  const hasAny = attachments.length > 0;
  els.composerChiprow.classList.toggle("open", hasAny || els.ctxPasted.value.trim() !== "");
  els.attachmentChips.innerHTML = attachments.map((a) => `
    <div class="attachment-chip" data-id="${a.id}">
      ${a.kind === "image"
        ? `<img src="${a.dataUrl}" alt="" />`
        : `<span class="file-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg></span>`}
      <span class="name" title="${escapeHtml(a.name)}">${escapeHtml(a.name)}</span>
      <button class="remove" data-id="${a.id}" title="Remove" aria-label="Remove ${escapeHtml(a.name)}">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg>
      </button>
    </div>`).join("");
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
  const image = attachments.find((a) => a.kind === "image");
  return {
    context: {
      app: null,
      pasted_text: textParts.join("\n\n") || null,
      file_name: attachments[0]?.name || null,
    },
    attached_image_b64: image ? image.dataUrl.split(",")[1] : null,
  };
}

function clearAttachments() {
  attachments = [];
  els.ctxPasted.value = "";
  renderAttachments();
}
els.tuneToggle.addEventListener("click", () => {
  const open = els.composerAdvanced.classList.toggle("open");
  els.tuneToggle.classList.toggle("active", open);
});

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

async function loadCapabilities() {
  const res = await fetch("/api/capabilities");
  capabilities = await res.json();

  els.toolOverride.innerHTML = '<option value="">Auto</option>';
  for (const [key, cap] of Object.entries(capabilities)) {
    const opt = document.createElement("option");
    opt.value = key;
    opt.textContent = cap.label + (cap.connected ? "" : " (not connected)");
    els.toolOverride.appendChild(opt);
  }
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
    '<option value="">Auto</option>' + cap.models.map((m) => `<option value="${m}">${m}</option>`).join("");
}
els.toolOverride.addEventListener("change", refreshModelOptions);

async function loadStatus() {
  const res = await fetch("/api/status");
  const status = await res.json();
  const connected = Object.entries(status.connected_tools).filter(([, v]) => v).map(([k]) => PROVIDER_LABELS[k]);
  els.connectedSummary.textContent = connected.length
    ? `Connected: ${connected.join(", ")} · Router: ${status.router_mode === "llm" ? "LLM-based" : "rule-based"}`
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

function scrollThreadToBottom() {
  els.thread.scrollTo({ top: els.thread.scrollHeight, behavior: "smooth" });
}

function addUserMessage(text, imageUrl) {
  ensureThreadStarted();
  const el = document.createElement("div");
  el.className = "msg msg-user";
  if (imageUrl) {
    el.innerHTML = `<div class="msg-shot"><img alt="shared screen" /></div><div class="msg-bubble"></div>`;
    el.querySelector(".msg-shot img").src = imageUrl;
  } else {
    el.innerHTML = `<div class="msg-bubble"></div>`;
  }
  el.querySelector(".msg-bubble").textContent = text;
  els.thread.appendChild(el);
  scrollThreadToBottom();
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

  el.querySelector(".act-copy").addEventListener("click", () => navigator.clipboard.writeText(textEl.textContent));
  el.querySelector(".act-up").addEventListener("click", (e) => sendFeedback("helpful", e.currentTarget));
  el.querySelector(".act-down").addEventListener("click", (e) => sendFeedback("not_helpful", e.currentTarget));

  return {
    appendToken(text) {
      if (bubbleEl.hidden) bubbleEl.hidden = false;
      textEl.textContent += text;
      scrollThreadToBottom();
    },
    setRoute(decision) {
      thinkingEl.hidden = true;
      pillEl.hidden = false;
      const label = (capabilities[decision.tool]?.label || decision.tool) + " · " + (decision.model || "auto");
      pillEl.querySelector(".route-label").textContent = label;
      const tier = modelTier(decision.tool, decision.model);
      const tierBadge = pillEl.querySelector(".tier-badge");
      if (tier) { tierBadge.hidden = false; tierBadge.textContent = tier; } else { tierBadge.hidden = true; }
      detailsInnerEl.innerHTML = `
        <div><b>Why:</b> ${escapeHtml(decision.reason)}</div>
        <div><b>Source:</b> ${decision.source.replace("_", " ")}</div>`;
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

/* ---------------- Sending ---------------- */

// The whole current thread, oldest first, as the backend's ConversationMessage
// shape — the model sees the conversation, not just the latest message.
// Snapshot it BEFORE pushing the turn being sent.
function historyForRequest() {
  return currentMessages.map(({ role, text }) => ({ role, text }));
}

function buildRequestBody(transcript) {
  return {
    transcript,
    history: historyForRequest(),
    ...buildContext(),
    user_override_tool: els.toolOverride.value || null,
    user_override_model: els.modelOverride.value || null,
    dry_run: els.dryRun.checked,
  };
}

async function send() {
  const transcript = els.transcript.value.trim();
  if (!transcript) return;

  els.sendBtn.disabled = true;
  const body = buildRequestBody(transcript);
  addUserMessage(transcript);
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
    currentMessages.push({ role: "user", text: transcript });
  }

  try {
    const res = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(RESPONSE_TIMEOUT_MS),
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
    if (err.name === "TimeoutError") {
      assistant.setError("⚠ Took too long to respond — try again, or check a connected local model isn't stuck.");
    } else {
      assistant.setError("Error: " + err.message);
    }
  } finally {
    assistant.finish(logId);
    els.sendBtn.disabled = false;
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
  els.micBtn.title = "Start a conversation with Oculiz (Ctrl+Shift+O)";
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
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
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
      const res = await fetch("/api/auth/pending");
      const data = await res.json();
      if (data.session) { await applySession(data.session); return; }
      if (data.error) { showAuthError(String(data.error)); return; }
    } catch { /* keep polling */ }
  }
}

els.authGoogleBtn.addEventListener("click", async () => {
  els.authError.hidden = true;
  try {
    const res = await fetch("/api/auth/oauth/google/start");
    const data = await res.json();
    if (!res.ok) { showAuthError(data.detail || "Google sign-in isn't set up yet — add its credentials in Settings."); return; }
    pollAuthPending();
  } catch { showAuthError("Couldn't start Google sign-in."); }
});
els.authAppleBtn.addEventListener("click", async () => {
  els.authError.hidden = true;
  try {
    const res = await fetch("/api/auth/oauth/apple/start");
    const data = await res.json();
    if (!res.ok) { showAuthError(data.detail || "Apple sign-in isn't set up yet — add its credentials in Settings."); return; }
    pollAuthPending();
  } catch { showAuthError("Couldn't start Apple sign-in."); }
});

/* ---------------- Connect Apps + sign-in provider credentials ---------------- */

function renderAppRow(id, app) {
  if (app.oculiz_managed) {
    // Oculiz has its own registered app for this one — no credentials to
    // paste, just connect. See cloud/README.md's "Registering each
    // provider" for which ones this applies to.
    return `<div class="provider-row" data-app="${id}">
      <div class="provider-row-top">
        <span class="status-dot ${app.connected ? "connected" : ""}"></span>
        <span class="p-label">${escapeHtml(app.label)}</span>
        <span class="managed-badge" style="margin-left:auto">via Oculiz</span>
      </div>
      <p class="provider-note">${escapeHtml(app.unlocks)}</p>
      <div class="provider-row-connect">
        <button class="ghost-btn app-connect">${app.connected ? "Reconnect" : "Connect"}</button>
        ${app.connected ? '<button class="ghost-btn app-disconnect">Disconnect</button>' : ""}
      </div>
    </div>`;
  }
  return `<div class="provider-row" data-app="${id}">
    <div class="provider-row-top">
      <span class="status-dot ${app.connected ? "connected" : ""}"></span>
      <span class="p-label">${escapeHtml(app.label)}</span>
      <button class="ghost-btn get-key-link" data-url="${app.docs_url}" style="margin-left:auto">Get credentials ↗</button>
    </div>
    <p class="provider-note">${escapeHtml(app.unlocks)}</p>
    <div class="provider-row-input stacked">
      <input type="text" class="app-client-id" placeholder="Client ID" />
      <input type="password" class="app-client-secret" placeholder="Client Secret (if it gave you one)" />
    </div>
    <div class="provider-row-connect">
      <button class="ghost-btn app-save">Save credentials</button>
      <button class="ghost-btn app-connect" ${app.configured ? "" : "disabled"}>${app.connected ? "Reconnect" : "Connect"}</button>
      ${app.connected ? '<button class="ghost-btn app-disconnect">Disconnect</button>' : ""}
    </div>
  </div>`;
}

async function loadApps() {
  try {
    const res = await fetch("/api/apps");
    return await res.json();
  } catch { return {}; }
}

async function renderAppList() {
  const apps = await loadApps();
  els.appList.innerHTML = Object.entries(apps).map(([id, app]) => renderAppRow(id, app)).join("");

  els.appList.querySelectorAll(".get-key-link").forEach((btn) => btn.addEventListener("click", () => openExternal(btn.dataset.url)));
  els.appList.querySelectorAll(".app-save").forEach((btn) => btn.addEventListener("click", async (e) => {
    const row = e.target.closest(".provider-row");
    const id = row.dataset.app;
    const clientId = row.querySelector(".app-client-id").value.trim();
    const clientSecret = row.querySelector(".app-client-secret").value.trim();
    if (!clientId) return;
    await fetch(`/api/apps/${id}/credentials`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_id: clientId, client_secret: clientSecret || null }),
    });
    await renderAppList();
  }));
  els.appList.querySelectorAll(".app-connect").forEach((btn) => btn.addEventListener("click", async (e) => {
    const id = e.target.closest(".provider-row").dataset.app;
    await fetch(`/api/apps/${id}/connect`);
    setTimeout(renderAppList, 4000); // give the browser flow a moment before refreshing status
  }));
  els.appList.querySelectorAll(".app-disconnect").forEach((btn) => btn.addEventListener("click", async (e) => {
    const id = e.target.closest(".provider-row").dataset.app;
    await fetch(`/api/apps/${id}/disconnect`, { method: "POST" });
    await renderAppList();
  }));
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
    els.proStatus.innerHTML = `<p class="muted">Oculiz Pro isn't available in this build yet — no cloud
      service is configured. Your own connected keys under "Connect AI" work as normal.</p>`;
    return;
  }

  if (!status.connected) {
    els.proStatus.innerHTML = `
      <div class="pro-card">
        <div class="pro-card-title">Free plan</div>
        <p class="muted">Bring your own key under "Connect AI" for any tool, or upgrade for Claude, GPT, Gemini,
          Grok, Llama and more included, with no key of your own to manage.</p>
        <button id="proUpgradeBtn" class="ghost-btn pro-upgrade-btn">Upgrade to Oculiz Pro</button>
      </div>`;
    $("#proUpgradeBtn").addEventListener("click", async () => {
      const btn = $("#proUpgradeBtn");
      btn.disabled = true;
      btn.textContent = "Opening checkout…";
      try {
        const res = await fetch("/api/pro/checkout/start");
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
      <div class="pro-card-title">${status.active ? "Oculiz Pro — active" : `Oculiz Pro — ${escapeHtml(status.status || "inactive")}`}</div>
      ${status.active ? `
        <div class="pro-usage-row">
          <div class="pro-usage-bar"><div class="pro-usage-fill" style="width:${pct}%"></div></div>
          <span class="muted">${formatUsd(spent)} of ${formatUsd(allowance)} used this period</span>
        </div>
        <p class="muted">${usage.requests || 0} requests · renews ${renews}</p>
      ` : `
        <p class="muted">Your subscription isn't active right now — check your payment method, or upgrade again.</p>
      `}
      <button id="proDisconnectBtn" class="ghost-btn">Disconnect this device</button>
      <p class="muted pro-disconnect-note">This only stops Oculiz Pro on this device — it doesn't cancel your
        subscription. Manage or cancel billing directly with Stripe.</p>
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

  const rows = SETUP_ORDER.filter((k) => capabilities[k]);
  const connectedCount = rows.filter((k) => capabilities[k].connected).length;
  els.providerList.innerHTML =
    `<div class="keys-summary">
       <span><strong>${connectedCount}</strong> of ${rows.length} connected</span>
       <span class="muted">Keys are stored in ${keyMeta.store}, on this computer only.</span>
     </div>` +
    rows
      .map((k) => (k === "ollama" ? renderOllamaRow(capabilities[k]) : renderKeyedRow(k, capabilities[k])))
      .join("");

  els.providerList.querySelectorAll(".get-key-link:not(.ollama-install-link)").forEach((btn) => {
    btn.addEventListener("click", () => openExternal(btn.dataset.url));
  });
  els.providerList.querySelectorAll(".ollama-install-link").forEach((btn) => {
    btn.addEventListener("click", () => openExternal(capabilities.ollama?.server_running ? "https://ollama.com/search" : "https://ollama.com/download"));
  });
  els.providerList.querySelectorAll(".refresh-ollama").forEach((btn) => {
    btn.addEventListener("click", async () => { await loadCapabilities(); await loadStatus(); renderSettings(); });
  });
  els.providerList.querySelectorAll(".save-key").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      const row = e.target.closest(".provider-row");
      const provider = row.dataset.provider;
      const input = row.querySelector("input");
      if (!input.value.trim()) return;
      // A failed save used to be swallowed: the row just re-rendered as
      // "not connected", which reads as the button doing nothing. Say what
      // went wrong instead, and keep what was typed so it can be retried.
      let res;
      try {
        res = await fetch("/api/keys", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ provider, api_key: input.value.trim() }),
        });
      } catch (err) {
        showKeyError(row, `Couldn't reach Operon's backend: ${err?.message || err}`);
        return;
      }
      if (!res.ok) {
        const detail = await res.json().catch(() => null);
        const msg = detail?.detail?.[0]?.msg || detail?.detail || `save failed (HTTP ${res.status})`;
        showKeyError(row, msg);
        return;
      }
      await loadKeyMetadata(); await loadCapabilities(); await loadStatus(); renderSettings();
    });
  });
  els.providerList.querySelectorAll(".replace-key").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      const row = e.target.closest(".provider-row");
      const field = row.querySelector(".provider-row-input");
      field.hidden = false;
      field.querySelector("input").focus();
    });
  });
  els.providerList.querySelectorAll(".remove-key").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      const provider = e.target.closest(".provider-row").dataset.provider;
      await fetch(`/api/keys/${provider}`, { method: "DELETE" });
      await loadKeyMetadata(); await loadCapabilities(); await loadStatus(); renderSettings();
    });
  });
}

/* ---------------- Init ---------------- */

(async function init() {
  await loadCapabilities();
  await loadStatus();
  loadAccount();
  const anyConnected = Object.values(capabilities).some((c) => c.connected);
  if (!anyConnected) {
    renderSettings();
    showView("settings");
  }
})();
})();
