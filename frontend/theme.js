/* Oculiz appearance: Dark (default), Light, or System (follows Windows).
 * Loaded first in every Oculiz window so the right theme is on before the
 * first paint, and kept in sync across the app, the companion and the
 * title bar whenever it changes. */
(function () {
  "use strict";
  const KEY = "oculiz.theme";
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;

  const forced = (/[?&]theme=(dark|light)/.exec(location.search) || [])[1];
  const read = () => {
    if (forced) return forced;
    try { const v = localStorage.getItem(KEY); return v === "light" || v === "system" ? v : "dark"; } catch { return "dark"; }
  };
  const resolve = (pref) => (pref === "system" ? (media && media.matches ? "light" : "dark") : pref);

  function titlebar(effective) {
    try {
      const inv = window.__TAURI__?.core?.invoke;
      if (inv && !/companion|overlay|quickpanel/.test(location.pathname)) inv("set_titlebar", { dark: effective === "dark" }).catch(() => {});
    } catch { /* not in the desktop app */ }
  }

  function apply(pref, animate) {
    const effective = resolve(pref);
    if (animate) {
      root.classList.add("theme-switching");
      setTimeout(() => root.classList.remove("theme-switching"), 380);
    }
    root.dataset.theme = effective;
    root.dataset.themePref = pref;
    titlebar(effective);
    window.dispatchEvent(new CustomEvent("oculiz-theme", { detail: { pref, effective } }));
  }

  apply(read(), false);
  media?.addEventListener?.("change", () => { if (read() === "system") apply("system", true); });
  // Other Oculiz windows changed it (same storage), or the app told us.
  window.addEventListener("storage", (e) => { if (e.key === KEY) apply(read(), true); });
  try { window.__TAURI__?.event?.listen("oc:theme", () => apply(read(), true)); } catch { /* browser */ }
  // Settings → Appearance (in the main window).
  function wireChoices() {
    const host = document.getElementById("appearanceChoices");
    if (!host) return;
    const mark = () => host.querySelectorAll("[data-theme-choice]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.themeChoice === read())));
    host.addEventListener("click", (e) => {
      const b = e.target.closest("[data-theme-choice]");
      if (b) { window.OculizTheme.set(b.dataset.themeChoice); mark(); }
    });
    window.addEventListener("oculiz-theme", mark);
    mark();
  }
  document.addEventListener("DOMContentLoaded", () => { titlebar(resolve(read())); wireChoices(); });

  window.OculizTheme = {
    get: read,
    effective: () => resolve(read()),
    set(pref) {
      if (!["dark", "light", "system"].includes(pref)) return;
      try { localStorage.setItem(KEY, pref); } catch { /* private mode */ }
      apply(pref, true);
      try { window.__TAURI__?.event?.emit("oc:theme", { pref }); } catch { /* browser */ }
      try { fetch("/api/settings/theme", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ theme: pref }) }).catch(() => {}); } catch { /* offline */ }
    },
  };
})();


/* On a Mac: say it the Mac way (Command not Win, menu bar not tray, Keychain
 * not Credential Manager...). One pass at load and on anything added later. */
(function () {
  "use strict";
  const isMac = /Macintosh|Mac OS X/.test(navigator.userAgent || "");
  if (!isMac) return;
  document.documentElement.dataset.os = "mac";
  const SWAPS = [
    [/sign in to Windows/g, "log in to your Mac"],
    [/in the tray/g, "in the menu bar"], [/the tray icon/g, "the menu bar icon"], [/\btray\b/g, "menu bar"],
    [/Windows Credential Manager/g, "the macOS Keychain"],
    [/Windows Settings → Time & Language → Speech/g, "System Settings → Accessibility → Spoken Content"],
    [/Windows default/g, "macOS default"], [/the Windows voice/g, "the macOS voice"], [/Windows voice/g, "macOS voice"],
    [/follows your Windows setting/gi, "follows your Mac's setting"], [/Follows your Windows setting/g, "Follows your Mac's setting"],
    [/\bthis PC\b/g, "this Mac"], [/\byour PC\b/g, "your Mac"], [/\bWindows PC\b/g, "Mac"],
    [/Ctrl\+Win/g, "Control+Command"],
  ];
  const fix = (node) => {
    if (node.nodeType === 3) {
      let t = node.nodeValue, n = t;
      if (!t || t.length < 3) return;
      for (const [re, to] of SWAPS) n = n.replace(re, to);
      if (n !== t) node.nodeValue = n;
      return;
    }
    if (node.nodeType !== 1 || /^(SCRIPT|STYLE|TEXTAREA|INPUT)$/.test(node.tagName)) return;
    if (node.tagName === "KBD") {
      if (node.textContent === "Win") node.textContent = "⌘ Cmd";
      else if (node.textContent === "Ctrl") node.textContent = "⌃ Control";
      return;
    }
    for (const c of node.childNodes) fix(c);
  };
  const start = () => {
    fix(document.body);
    new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach(fix))).observe(document.body, { childList: true, subtree: true });
  };
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
