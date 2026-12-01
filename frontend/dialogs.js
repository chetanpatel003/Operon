/* Oculiz's own confirm / prompt / notice dialogs.
 *
 * The browser's built-in confirm(), prompt() and alert() show the page's
 * address ("127.0.0.1:7842 says") in a grey system box. These replace them
 * with dialogs that look like the rest of Oculiz: keyboard friendly (Enter
 * confirms, Esc cancels), focus kept inside, and promise based.
 *
 *   await oculizDialog.confirm({ title, message, confirmText, danger })  -> true / false
 *   await oculizDialog.prompt({ title, message, placeholder, confirmText, match, danger }) -> text / null
 *   await oculizDialog.notice({ title, message })                         -> undefined
 */
(function () {
  "use strict";

  const css = `
.odlg-backdrop { position: fixed; inset: 0; z-index: 10000; display: grid; place-items: center;
  background: rgba(2, 5, 6, 0.62); backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px);
  opacity: 0; transition: opacity 160ms ease; padding: 20px; }
.odlg-backdrop.in { opacity: 1; }
.odlg { width: min(420px, 100%); background: var(--panel-2, #131817); color: var(--text, #eef4f1);
  border: 1px solid var(--border, #212928); border-radius: 18px; padding: 22px 22px 18px;
  box-shadow: 0 24px 70px rgba(0, 0, 0, 0.55), 0 0 0 1px rgba(31, 227, 161, 0.04);
  transform: translateY(8px) scale(0.98); transition: transform 220ms cubic-bezier(0.22, 1, 0.36, 1);
  display: grid; gap: 10px; font-family: inherit; }
.odlg-backdrop.in .odlg { transform: none; }
.odlg h3 { margin: 0; font-size: 16.5px; font-weight: 650; letter-spacing: -0.01em; }
.odlg p { margin: 0; font-size: 13.5px; line-height: 1.55; color: var(--muted, #869590); white-space: pre-line; }
.odlg input { margin-top: 4px; height: 40px; border-radius: 10px; border: 1px solid var(--border, #212928);
  background: var(--panel, #0c0f10); color: var(--text, #eef4f1); padding: 0 12px; font: inherit; font-size: 14px;
  outline: none; transition: border-color 140ms ease, box-shadow 140ms ease; }
.odlg input:focus { border-color: var(--accent-dim, #0e9e6f); box-shadow: 0 0 0 3px rgba(31, 227, 161, 0.14); }
.odlg-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px; }
.odlg-btn { height: 36px; padding: 0 16px; border-radius: 10px; font: inherit; font-size: 13.5px; font-weight: 600;
  cursor: pointer; border: 1px solid var(--border, #212928); background: transparent; color: var(--text, #eef4f1);
  transition: background 140ms ease, border-color 140ms ease, opacity 140ms ease; }
.odlg-btn:hover { background: rgba(255, 255, 255, 0.05); }
.odlg-btn.primary { background: var(--accent, #1fe3a1); border-color: var(--accent, #1fe3a1); color: #04110c; }
.odlg-btn.primary:hover { background: var(--accent-2, #7cffce); }
.odlg-btn.danger { background: var(--danger, #f2545b); border-color: var(--danger, #f2545b); color: #fff; }
.odlg-btn.danger:hover { filter: brightness(1.08); }
.odlg-btn:disabled { opacity: 0.45; cursor: default; }
.odlg-btn:focus-visible, .odlg input:focus-visible { outline: 2px solid var(--accent, #1fe3a1); outline-offset: 2px; }
@media (prefers-reduced-motion: reduce) { .odlg-backdrop, .odlg { transition: none; } }
`;
  const style = document.createElement("style");
  style.textContent = css;
  document.head.appendChild(style);

  let open = null; // one dialog at a time

  function show(opts) {
    if (open) open.cancel();
    return new Promise((resolve) => {
      const back = document.createElement("div");
      back.className = "odlg-backdrop";
      back.innerHTML = `<div class="odlg" role="alertdialog" aria-modal="true" aria-labelledby="odlgTitle" aria-describedby="odlgMsg">
        <h3 id="odlgTitle"></h3><p id="odlgMsg"></p>
        ${opts.input ? '<input id="odlgInput" autocomplete="off" spellcheck="false" />' : ""}
        <div class="odlg-actions">
          ${opts.cancelText === null ? "" : '<button type="button" class="odlg-btn" data-no></button>'}
          <button type="button" class="odlg-btn ${opts.danger ? "danger" : "primary"}" data-yes></button>
        </div></div>`;
      back.querySelector("#odlgTitle").textContent = opts.title || "";
      back.querySelector("#odlgMsg").textContent = opts.message || "";
      if (!opts.message) back.querySelector("#odlgMsg").remove();
      const yes = back.querySelector("[data-yes]");
      const no = back.querySelector("[data-no]");
      const input = back.querySelector("#odlgInput");
      yes.textContent = opts.confirmText || "OK";
      if (no) no.textContent = opts.cancelText || "Cancel";
      if (input) {
        input.placeholder = opts.placeholder || "";
        if (opts.match) {
          yes.disabled = true;
          input.addEventListener("input", () => { yes.disabled = input.value.trim() !== opts.match; });
        }
      }
      const before = document.activeElement;
      let done = false;
      const finish = (value) => {
        if (done) return;
        done = true;
        open = null;
        document.removeEventListener("keydown", onKey, true);
        back.classList.remove("in");
        setTimeout(() => back.remove(), 170);
        try { before && before.focus && before.focus(); } catch (e) { /* gone */ }
        resolve(value);
      };
      const ok = () => {
        if (yes.disabled) return;
        finish(input ? input.value : true);
      };
      const cancel = () => finish(input ? null : false);
      const onKey = (e) => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); }
        else if (e.key === "Enter" && (input || document.activeElement !== no)) { e.preventDefault(); e.stopPropagation(); ok(); }
        else if (e.key === "Tab") {
          const f = [input, no, yes].filter(Boolean);
          const i = f.indexOf(document.activeElement);
          e.preventDefault();
          f[(i + (e.shiftKey ? f.length - 1 : 1)) % f.length].focus();
        }
      };
      yes.addEventListener("click", ok);
      if (no) no.addEventListener("click", cancel);
      back.addEventListener("mousedown", (e) => { if (e.target === back) cancel(); });
      document.addEventListener("keydown", onKey, true);
      document.body.appendChild(back);
      open = { cancel };
      requestAnimationFrame(() => {
        back.classList.add("in");
        (input || (opts.danger && no ? no : yes)).focus();
      });
    });
  }

  window.oculizDialog = {
    confirm: (o) => show({ ...o, confirmText: o.confirmText || "Continue" }),
    prompt: (o) => show({ ...o, input: true, confirmText: o.confirmText || "OK" }),
    notice: (o) => show({ ...o, confirmText: o.confirmText || "OK", cancelText: null }).then(() => undefined),
  };
})();
