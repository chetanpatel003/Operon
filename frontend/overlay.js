// Ambient status bar shown while Oculiz floats over another app. It has no
// state of its own — it just polls the main window's last-posted voice
// status every 300ms and reflects it. Kept separate from app.js because this
// runs in its own always-on-top webview (Tauri window "overlay"), not inside
// the main window's DOM.
const textEl = document.getElementById("text");
const barEl = document.getElementById("bar");
const IDLE_TEXT = "Oculiz is listening and watching your screen";
let lastState = null;

async function poll() {
  try {
    const res = await fetch("/api/voice/status");
    const data = await res.json();
    const state = data.state || "idle";
    document.body.dataset.state = state;
    textEl.textContent = data.text && data.text.trim() ? data.text : IDLE_TEXT;
    if (state !== lastState) {
      lastState = state;
      // Replay the liquid "squeeze and spring back out" pulse every time
      // the status actually changes — a new listen cycle starts, a
      // transcript lands, the answer begins — so the pill visibly reacts
      // like a Dynamic Island / Live Alert, not just an ambient glow.
      // Removing then re-adding the class (with a forced reflow in
      // between) is what makes the CSS animation replay each time,
      // since re-adding an already-present class is otherwise a no-op.
      barEl.classList.remove("pulse");
      void barEl.offsetWidth;
      barEl.classList.add("pulse");
    }
  } catch {
    // backend not reachable yet (startup race) — leave last-known text as is
  }
}

// Smooth (the user, 18 Dec: "neither the app jitters, nor my PC"): this window is hidden nearly all the time, and it
// polled the backend 3 times a second anyway. It polls only while it is on screen; the shell says when
// (window.__ocShown, from set_overlay_visible on Windows and macOS).
let pollTimer = null;
window.__ocShown = (on) => {
  if (on && !pollTimer) {
    poll();
    pollTimer = setInterval(poll, 300);
  } else if (!on && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
};

// "Stop sharing" ends the live session. This bar and the main window are
// separate webviews with no shared JS state, so it (a) hides itself right
// away, and (b) POSTs /api/live/stop, which stops the backend capturer,
// breaks any in-progress mic recording, and raises a one-shot flag the main
// window polls — so the main window winds the session down and switches its
// widget into the review state. A one-shot trigger, not a level flag both
// sides compare against (that raced the main window's own state and caused
// the earlier pin-button flicker).
function debugLog(event, data) {
  fetch("/api/debug/log", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source: "overlay", event, ...data }),
  }).catch(() => {});
}

// Fires on EVERY pointerdown/click this window sees, capture phase, before
// any other handler — so even if something later swallows the event, we
// still know a real click landed here.
document.addEventListener("pointerdown", (e) => debugLog("pointerdown", { target: e.target.id || e.target.tagName, x: e.clientX, y: e.clientY }), true);
document.addEventListener("click", (e) => debugLog("click", { target: e.target.id || e.target.tagName }), true);

document.getElementById("stopBtn").addEventListener("click", async () => {
  debugLog("stopBtn handler entered", {});
  try {
    const r1 = await fetch("/api/live/stop", { method: "POST" });
    debugLog("live/stop response", { status: r1.status });
    const invokeFn = window.__TAURI__?.core?.invoke;
    debugLog("tauri invoke available", { available: !!invokeFn });
    await invokeFn?.("set_overlay_visible", { visible: false });
    debugLog("stopBtn handler finished OK", {});
  } catch (e) {
    debugLog("stopBtn handler THREW", { message: String(e), stack: e?.stack });
  }
});
