/* The trust gate's confirm card (phase 4): the one-line summary, the source
 * if any, Confirm and Cancel. Overlay code: the summary and the source are
 * set as text (textContent), never as HTML, whoever wrote them.
 * Enter = Confirm, Esc = Cancel; the talk key answers by voice.
 * Phase 5's stuck card (ev.kind "stuck"): its own choices (I did it, Skip,
 * Stop); Enter = I did it, Esc closes it and leaves the step with the user.
 * The Guide-mode offer (ev.kind "offer"): Yes / No; Enter = Yes, Esc = No.
 * The Files plan card (ev.kind "plan"): its lines, and the model's script
 * behind "Show details" (phase 7.2; phase 8 renamed it), set as text.
 * Phase 8: the picker (ev.kind "picker": up to 5 rows, newest first, each a
 * button with its icon, name, short location and date; Cancel; click only)
 * and the choice card (ev.kind "choice": the model's ask(), its choices as
 * buttons; click only).
 * The question card (ev.kind "question", 22 Dec): the engine's open question; the user types the answer in its box
 * (Enter or Send) or says it; Stop or Esc ends the task. The answer goes back as "reply:<words>".
 * Loaded by companion.html before companion.js; tests/test_gate_confirm.py
 * runs build() under node with a stand-in document. */
(function (root) {
  "use strict";

  /** Build the card. ev: the "confirm" event {id, summary, source, note,
   * kind?, choices?}. on: {confirm(), cancel(), answer(a)?}. Returns {el, setHint(text)}. */
  function build(doc, ev, on) {
    const el = doc.createElement("div");
    el.className = "confirm-card";
    el.setAttribute("role", "alertdialog");
    el.setAttribute("aria-live", "assertive");

    const title = doc.createElement("div");
    title.className = "cc-summary";
    title.textContent = String((ev && ev.summary) || "Do this?").slice(0, 200);
    el.appendChild(title);

    if (ev && Array.isArray(ev.lines)) {
      // Phase 7 (d): the batch, grouped by destination; phase 9: what an automation may do. Written by code, set as text.
      const list = doc.createElement("div");
      list.className = "cc-plan";
      // Every file a yes covers is shown (bug 144); a batch is 50 at most, and the list scrolls.
      ev.lines.slice(0, ev.kind === "engine_plan" ? 16 : ev.off_kind ? 60 : 8).forEach((line) => {
        const row = doc.createElement("div");
        row.className = "cc-plan-line";
        row.textContent = String(line || "").slice(0, 120);
        list.appendChild(row);
      });
      el.appendChild(list);
      if (Array.isArray(ev.files) && ev.files.length) {
        const names = doc.createElement("div");
        names.className = "cc-files";
        const label = ev.off_kind ? "Also changing: " : "Files: ";
        names.textContent = label + ev.files.map((n) => String(n || "")).join(", ");
        el.appendChild(names);
      }
      if (ev.script) {
        // Phase 7.2 (e): the model's script as written, behind a toggle. Set as text, never run.
        const pre = doc.createElement("pre");
        pre.className = "cc-script";
        pre.textContent = String(ev.script).slice(0, 4000);
        pre.hidden = !ev.show_script; // a script that is about to run is shown at once
        const toggle = doc.createElement("button");
        toggle.type = "button";
        toggle.className = "cc-script-toggle";
        toggle.textContent = pre.hidden ? "Show details" : "Hide details";
        toggle.setAttribute("aria-expanded", pre.hidden ? "false" : "true");
        toggle.addEventListener("click", (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          pre.hidden = !pre.hidden;
          toggle.textContent = pre.hidden ? "Show details" : "Hide details";
          toggle.setAttribute("aria-expanded", pre.hidden ? "false" : "true");
        });
        el.appendChild(toggle);
        el.appendChild(pre);
      }
    }

    if (ev && ev.note) {
      const src = doc.createElement("div");
      src.className = "cc-source";
      src.textContent = String(ev.note).slice(0, 160);
      el.appendChild(src);
    }

    const hint = doc.createElement("div");
    hint.className = "cc-hint";
    hint.textContent = ev && ev.kind === "plan" ? "Enter to do all of this, Esc to cancel, or say yes or no."
      : "Enter to confirm, Esc to cancel, or say yes or no.";
    el.appendChild(hint);

    if (ev && ev.kind === "picker" && Array.isArray(ev.rows)) {
      // Phase 8: one open per request. Every word is set as text (names come from the disk).
      hint.textContent = "Click one to open it, or Esc to cancel.";
      const list = doc.createElement("div");
      list.className = "cc-picker";
      let first = null;
      ev.rows.slice(0, 5).forEach((r, i) => {
        const b = doc.createElement("button");
        b.type = "button";
        b.className = "cc-pick cc-kind-" + String((r && r.kind) || "other").replace(/[^a-z]/g, "");
        const name = doc.createElement("span");
        name.className = "cc-pick-name";
        name.textContent = String((r && r.name) || "").slice(0, 80);
        const meta = doc.createElement("span");
        meta.className = "cc-pick-meta";
        meta.textContent = (String((r && r.where) || "").slice(0, 40) + " · " + String((r && r.date) || "")).slice(0, 80);
        b.appendChild(name);
        b.appendChild(meta);
        b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); if (on.answer) on.answer("pick:" + i); });
        list.appendChild(b);
        if (!first) first = b;
      });
      el.appendChild(list);
      if (ev.more) {
        const more = doc.createElement("div");
        more.className = "cc-more";
        more.textContent = String(ev.more).slice(0, 80);
        el.appendChild(more);
      }
      const row = doc.createElement("div");
      row.className = "cc-actions";
      const cancel = doc.createElement("button");
      cancel.type = "button";
      cancel.className = "cc-cancel";
      cancel.textContent = "Cancel";
      cancel.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); on.cancel(); });
      row.appendChild(cancel);
      el.appendChild(row);
      return { el, confirmButton: first, setHint(text) { hint.textContent = String(text || ""); } };
    }

    if (ev && ev.kind === "question") {
      hint.textContent = "Type your answer, or say it. Esc to stop.";
      const row = doc.createElement("div");
      row.className = "cc-actions cc-question";
      const input = doc.createElement("input");
      input.type = "text";
      input.className = "cc-input";
      input.maxLength = 300;
      input.setAttribute("aria-label", "Your answer");
      input.placeholder = "Your answer";
      const send = doc.createElement("button");
      send.type = "button";
      send.className = "cc-confirm";
      send.textContent = "Send";
      const stop = doc.createElement("button");
      stop.type = "button";
      stop.className = "cc-cancel";
      stop.textContent = "Stop";
      const go = () => { const v = String(input.value || "").trim(); if (v && on.answer) on.answer("reply:" + v.slice(0, 300)); };
      send.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); go(); });
      stop.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); on.cancel(); });
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { if (e.preventDefault) e.preventDefault(); go(); }
      });
      row.appendChild(input);
      row.appendChild(send);
      row.appendChild(stop);
      el.appendChild(row);
      return { el, confirmButton: input, input, setHint(text) { hint.textContent = String(text || ""); } };
    }

    if (ev && ev.kind === "choice" && Array.isArray(ev.choices)) {
      // Phase 8: the model's question (or Oculiz's own offer); choices set as text, click only.
      hint.textContent = "Click one, or Esc to cancel.";
      const row = doc.createElement("div");
      row.className = "cc-actions cc-choices";
      let first = null;
      ev.choices.slice(0, 5).forEach((ch) => {
        const b = doc.createElement("button");
        b.type = "button";
        b.className = "cc-choice";
        b.textContent = String((ch && ch.label) || "").slice(0, 40);
        const a = String((ch && ch.answer) || "");
        b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); if (on.answer) on.answer(a); });
        row.appendChild(b);
        if (!first) first = b;
      });
      el.appendChild(row);
      return { el, confirmButton: first, setHint(text) { hint.textContent = String(text || ""); } };
    }

    if (ev && (ev.kind === "stuck" || ev.kind === "offer" || ev.kind === "away" || ev.kind === "folder"
        || ev.kind === "engine_plan") && Array.isArray(ev.choices)) {
      // The engine's dry-run plan card: what it would do; nothing was clicked. One button, Close.
      hint.textContent = ev.kind === "engine_plan" ? "Dry run: nothing was clicked. Enter or Esc to close."
        : ev.kind === "stuck" ? "Enter for I did it, Esc to close, or say done, skip or stop."
        : ev.kind === "away" ? "Enter to carry on from here, Esc to close, or say carry on or go back."
        : ev.kind === "folder" ? "Enter to allow once, Esc for don't allow, or say allow, always or no."
        : "Enter for yes, Esc for no, or say yes or no.";
      const row = doc.createElement("div");
      row.className = "cc-actions";
      let first = null;
      ev.choices.slice(0, 3).forEach((ch) => {
        const b = doc.createElement("button");
        b.type = "button";
        b.className = "cc-choice";
        b.textContent = String((ch && ch.label) || "").slice(0, 24);
        const a = String((ch && ch.answer) || "");
        b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); if (on.answer) on.answer(a); });
        row.appendChild(b);
        if (!first) first = b;
      });
      el.appendChild(row);
      return { el, confirmButton: first, setHint(text) { hint.textContent = String(text || ""); } };
    }

    if (ev && ev.always) {
      // Phase 7.2 (h): Allow once / Always allow in <folder> (or <setting>) / Cancel. Only this
      // button makes a grant: voice and typed answers are yes or no.
      const row3 = doc.createElement("div");
      row3.className = "cc-actions cc-actions-3";
      const once = doc.createElement("button");
      once.type = "button";
      once.className = "cc-confirm";
      once.textContent = "Allow once";
      const always = doc.createElement("button");
      always.type = "button";
      always.className = "cc-always";
      always.textContent = String(ev.always).slice(0, 48);
      const no = doc.createElement("button");
      no.type = "button";
      no.className = "cc-cancel";
      no.textContent = "Cancel";
      once.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); on.confirm(); });
      always.addEventListener("click", (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (on.answer) on.answer("always_allow");
      });
      no.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); on.cancel(); });
      row3.appendChild(once);
      row3.appendChild(always);
      row3.appendChild(no);
      el.appendChild(row3);
      return { el, confirmButton: once, setHint(text) { hint.textContent = String(text || ""); } };
    }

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

  /** F84: a long step. ev: {title, step, n, of}. on: {stop()}. Returns {el, update(ev), stopping()}.
   * Every word is set as text. */
  function buildProgress(doc, ev, on) {
    const el = doc.createElement("div");
    el.className = "confirm-card progress-card";
    const line = (cls) => {
      const d = doc.createElement("div");
      d.className = cls;
      el.appendChild(d);
      return d;
    };
    const title = line("cc-summary");
    const step = line("cc-step");
    const list = line("cc-lines");  // F102: each folder's line as it is counted, one by one
    const count = line("cc-count");
    const row = line("cc-actions");
    let shown = 0;
    const stop = doc.createElement("button");
    stop.type = "button";
    stop.className = "cc-cancel";
    stop.textContent = String((on && on.label) || "Stop");
    row.appendChild(stop);
    const stopping = () => {
      stop.disabled = true;
      stop.textContent = "Stopping…";
    };
    stop.addEventListener("click", (e) => {
      if (e && e.stopPropagation) e.stopPropagation();
      if (stop.disabled) return;
      stopping();
      on.stop();
    });
    const update = (next) => {
      title.textContent = String((next && next.title) || "Working").slice(0, 120);
      step.textContent = String((next && next.step) || "").slice(0, 120);
      count.textContent = next && next.of > 1 ? "Step " + Number(next.n) + " of " + Number(next.of) : "";
      const lines = next && Array.isArray(next.lines) ? next.lines : [];
      if (lines.length < shown) { list.textContent = ""; shown = 0; }  // a shorter list: start again
      for (; shown < lines.length; shown += 1) {
        const d = doc.createElement("div");
        d.className = "cc-line";
        d.textContent = String(lines[shown]).slice(0, 120);
        list.appendChild(d);
        if (list.children.length > 12 && list.firstChild && list.firstChild.remove) list.firstChild.remove();
      }
    };
    update(ev);
    return { el, update, stopping };
  }

  /** A key on the card: "confirm", "cancel" or "" (not the card's). The
   * stuck card: Enter = "did_it", Esc = "dismiss" (never skip or stop). */
  function keyAnswer(key, kind) {
    if (kind === "stuck") {
      if (key === "Enter") return "did_it";
      if (key === "Escape") return "dismiss";
      return "";
    }
    if (kind === "engine_plan") {
      return key === "Enter" || key === "Escape" ? "dismiss" : "";
    }
    if (kind === "offer") {
      if (key === "Enter") return "yes";
      if (key === "Escape") return "no";
      return "";
    }
    if (kind === "folder") {
      if (key === "Enter") return "allow_once";
      if (key === "Escape") return "deny";
      return "";
    }
    if (kind === "question") {
      return key === "Escape" ? "cancel" : "";  // Enter belongs to the answer box (Send)
    }
    if (kind === "picker" || kind === "choice") {
      if (key === "Escape") return "cancel";
      return "";  // click only: Enter never picks
    }
    if (kind === "away") {
      if (key === "Enter") return "carry_on";
      if (key === "Escape") return "dismiss";
      return "";
    }
    if (key === "Enter") return "confirm";
    if (key === "Escape") return "cancel";
    return "";
  }

  const api = { build, buildProgress, keyAnswer };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.OculizConfirm = api;
})(typeof window !== "undefined" ? window : globalThis);
