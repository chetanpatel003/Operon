// Global-hotkey "quick access" panel — a small always-on-top window
// (Tauri window "quickpanel") the user can type into, converse with, or
// pick a tool/model from, without opening the full app. Self-contained
// page, same pattern as overlay.js: its own tiny SSE parsing, no shared
// state with the main window's app.js.
(function () {
  "use strict";

  const els = {
    input: document.getElementById("qpInput"),
    send: document.getElementById("qpSend"),
    mic: document.getElementById("qpMic"),
    tool: document.getElementById("qpTool"),
    model: document.getElementById("qpModel"),
    status: document.getElementById("qpStatus"),
    answer: document.getElementById("qpAnswerText"),
    close: document.getElementById("closeBtn"),
    openFull: document.getElementById("openFull"),
    orb: document.getElementById("orb"),
  };

  // The same sounds as the app: its buttons, and the panel itself as it comes up (the shell adds .oc-shown).
  const snd = window.OculizSound;
  if (snd) {
    snd.wirePage();
    let up = document.documentElement.classList.contains("oc-shown");
    new MutationObserver(() => {
      const now = document.documentElement.classList.contains("oc-shown");
      if (now && !up) snd.play("open");
      up = now;
    }).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  }

  let capabilities = {};
  let busy = false; // true while a query or a conversation turn is in flight — never auto-collapse then
  let idleTimer = null;

  /* ---------------- Collapse / expand ---------------- */

  function cancelCollapse() {
    clearTimeout(idleTimer);
    idleTimer = null;
  }

  function scheduleCollapse() {
    cancelCollapse();
    if (busy) return;
    idleTimer = setTimeout(() => setExpanded(false), 10000);
  }

  function setExpanded(v) {
    document.body.classList.toggle("expanded", v);
    document.body.classList.toggle("collapsed", !v);
    if (v) scheduleCollapse();
    else cancelCollapse();
  }

  document.addEventListener("mouseenter", () => {
    cancelCollapse();
    setExpanded(true);
  });
  document.addEventListener("mouseleave", scheduleCollapse);
  document.addEventListener("keydown", (e) => {
    cancelCollapse();
    if (e.key === "Escape") closePanel();
  });
  document.addEventListener("click", cancelCollapse);
  els.orb.addEventListener("click", () => {
    setExpanded(true);
    els.input.focus();
  });

  // The window is shown/hidden by Rust (set_quickpanel_visible), not
  // reloaded — "focus" is the one DOM event WebView2 reliably fires when a
  // native window transitions from hidden to visible-and-focused, so it
  // doubles as "the panel was just summoned": reset to expanded and put
  // the cursor straight in the composer.
  window.addEventListener("focus", () => {
    setExpanded(true);
    els.input.focus();
  });

  // A model's name comes from a provider's list: text, never markup (T7).
  const escQ = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function closePanel() {
    const invoke = window.__TAURI__?.core?.invoke;
    invoke?.("set_quickpanel_visible", { visible: false }).catch(() => {});
  }
  els.close.addEventListener("click", closePanel);

  els.openFull.addEventListener("click", async () => {
    const invoke = window.__TAURI__?.core?.invoke;
    await invoke?.("show_main_window", {}).catch(() => {});
    closePanel();
  });

  /* ---------------- Capabilities (tool/model pickers) ---------------- */

  async function loadCapabilities() {
    try {
      const res = await fetch("/api/capabilities");
      capabilities = await res.json();
      els.tool.innerHTML = '<option value="">Auto</option>';
      for (const [key, cap] of Object.entries(capabilities)) {
        const opt = document.createElement("option");
        opt.value = key;
        opt.textContent = cap.label + (cap.connected ? "" : " (not connected)");
        els.tool.appendChild(opt);
      }
    } catch {
      // backend not reachable yet — leave "Auto" as the only option
    }
  }

  function refreshModelOptions() {
    const tool = els.tool.value;
    if (!tool || !capabilities[tool]) {
      els.model.innerHTML = '<option value="">Auto</option>';
      els.model.disabled = true;
      return;
    }
    els.model.disabled = false;
    els.model.innerHTML =
      '<option value="">Auto</option>' + capabilities[tool].models.map((m) => `<option value="${escQ(m)}">${escQ(m)}</option>`).join("");
  }
  els.tool.addEventListener("change", refreshModelOptions);

  loadCapabilities();

  /* ---------------- Shared helpers ---------------- */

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

  function setStatus(text) {
    els.status.textContent = text || "";
  }
  function setAnswer(text) {
    els.answer.textContent = text || "";
    els.answer.classList.remove("error");
  }
  function appendAnswer(text) {
    els.answer.textContent += text;
    els.answer.scrollTop = els.answer.scrollHeight;
  }
  function setAnswerError(message) {
    els.answer.textContent = "⚠ " + message;
    els.answer.classList.add("error");
  }

  async function consumeSSE(res, onEvent) {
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
        if (raw.trim()) onEvent(parseSSE(raw));
      }
    }
  }

  /* ---------------- One-shot text query ---------------- */

  async function sendQuery() {
    const text = els.input.value.trim();
    if (!text || busy) return;
    els.input.value = "";
    busy = true;
    cancelCollapse();
    setStatus("Routing…");
    setAnswer("");
    try {
      const res = await fetch("/api/query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          transcript: text,
          context: {},
          user_override_tool: els.tool.value || null,
          user_override_model: els.model.value || null,
        }),
      });
      await consumeSSE(res, ({ event, payload }) => {
        if (event === "route") {
          setStatus((capabilities[payload.tool]?.label || payload.tool) + " · " + (payload.model || "auto"));
        } else if (event === "token") {
          appendAnswer(payload.text);
        } else if (event === "notice") {
          setStatus(payload.message);
        } else if (event === "error") {
          setAnswerError(payload.message);
        }
      });
    } catch (err) {
      setAnswerError("Error: " + (err?.message || err));
    } finally {
      busy = false;
      scheduleCollapse();
    }
  }
  els.send.addEventListener("click", sendQuery);
  els.input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendQuery();
    }
  });

  /* ---------------- Conversation (voice) mode ---------------- */

  let conversationActive = false;
  let conversationAbortController = null;
  const RESPONSE_TIMEOUT_MS = 30000;

  async function startConversation() {
    if (conversationActive) return;
    conversationActive = true;
    busy = true;
    cancelCollapse();
    els.mic.classList.add("active");
    setAnswer("");
    conversationLoop();
  }

  async function stopConversation() {
    if (!conversationActive) return;
    conversationActive = false;
    try {
      conversationAbortController?.abort();
    } catch {}
    await fetch("/api/conversation/stop", { method: "POST" }).catch(() => {});
    els.mic.classList.remove("active");
    setStatus("");
    busy = false;
    scheduleCollapse();
  }

  els.mic.addEventListener("click", () => (conversationActive ? stopConversation() : startConversation()));

  async function conversationLoop() {
    while (conversationActive) {
      const keepGoing = await runConversationTurn();
      if (!keepGoing) break;
      await new Promise((r) => setTimeout(r, 120));
    }
    conversationActive = false;
    els.mic.classList.remove("active");
    busy = false;
    scheduleCollapse();
  }

  async function runConversationTurn() {
    conversationAbortController = new AbortController();
    const timeoutSignal = AbortSignal.timeout(RESPONSE_TIMEOUT_MS);
    const combinedSignal = AbortSignal.any([conversationAbortController.signal, timeoutSignal]);
    const body = {
      context: {},
      user_override_tool: els.tool.value || null,
      user_override_model: els.model.value || null,
      share_screen: false,
    };
    let stoppedOrAborted = false;
    try {
      const res = await fetch("/api/live/turn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: combinedSignal,
      });
      await consumeSSE(res, ({ event, payload }) => {
        if (event === "listening") setStatus("Listening…");
        else if (event === "stopped") stoppedOrAborted = true;
        else if (event === "silence") {}
        else if (event === "transcribing") setStatus("Transcribing…");
        else if (event === "transcript") {
          setStatus("You: " + payload.text);
          setAnswer("");
        } else if (event === "route") {
          setStatus("Asking " + (capabilities[payload.tool]?.label || payload.tool) + "…");
        } else if (event === "token") {
          appendAnswer(payload.text);
        } else if (event === "notice") {
          setStatus(payload.message);
        } else if (event === "error") {
          setAnswerError(payload.message);
        }
      });
    } catch (err) {
      if (err?.name === "AbortError") stoppedOrAborted = true;
    }
    return conversationActive && !stoppedOrAborted;
  }
})();
