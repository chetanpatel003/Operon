/* The trust gate's confirm card (phase 4): the one-line summary, the source
 * if any, Confirm and Cancel. Overlay code: the summary and the source are
 * set as text (textContent), never as HTML, whoever wrote them.
 * Enter = Confirm, Esc = Cancel; the talk key answers by voice.
 * Loaded by companion.html before companion.js; tests/test_gate_confirm.py
 * runs build() under node with a stand-in document. */
(function (root) {
  "use strict";

  /** Build the card. ev: the "confirm" event {id, summary, source, note}.
   * on: {confirm(), cancel()}. Returns {el, setHint(text)}. */
  function build(doc, ev, on) {
    const el = doc.createElement("div");
    el.className = "confirm-card";
    el.setAttribute("role", "alertdialog");
    el.setAttribute("aria-live", "assertive");

    const title = doc.createElement("div");
    title.className = "cc-summary";
    title.textContent = String((ev && ev.summary) || "Do this?").slice(0, 200);
    el.appendChild(title);

    if (ev && ev.note) {
      const src = doc.createElement("div");
      src.className = "cc-source";
      src.textContent = String(ev.note).slice(0, 160);
      el.appendChild(src);
    }

    const hint = doc.createElement("div");
    hint.className = "cc-hint";
    hint.textContent = "Enter to confirm, Esc to cancel, or say yes or no.";
    el.appendChild(hint);

    const row = doc.createElement("div");
    row.className = "cc-actions";
    const cancel = doc.createElement("button");
    cancel.type = "button";
    cancel.className = "cc-cancel";
    cancel.textContent = "Cancel";
    const ok = doc.createElement("button");
    ok.type = "button";
    ok.className = "cc-confirm";
    ok.textContent = "Confirm";
    cancel.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); on.cancel(); });
    ok.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); on.confirm(); });
    row.appendChild(cancel);
    row.appendChild(ok);
    el.appendChild(row);

    return {
      el,
      confirmButton: ok,
      setHint(text) { hint.textContent = String(text || ""); },
    };
  }

  /** A key on the card: "confirm", "cancel" or "" (not the card's). */
  function keyAnswer(key) {
    if (key === "Enter") return "confirm";
    if (key === "Escape") return "cancel";
    return "";
  }

  const api = { build, keyAnswer };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.OculizConfirm = api;
})(typeof window !== "undefined" ? window : globalThis);
