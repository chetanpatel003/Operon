/* First run: welcome -> account (Google, email + password, or later) ->
 * recovery code -> about you -> personal/work/study -> what you'll use
 * Oculiz for -> the guided tour. Also: the tour on its own, sign-in from
 * anywhere, and profile editing. */
(function () {
  "use strict";

  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const api = async (url, opts = {}) => {
    const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts,
      body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((d && typeof d.detail === "string" && d.detail) || `Something went wrong (${r.status}).`);
    return d;
  };
  const GOOGLE = '<svg viewBox="0 0 48 48" class="g"><path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z"/><path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z"/><path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z"/><path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z"/></svg>';
  const GOALS = ["Writing", "Coding", "Research", "Studying", "Emails", "Presentations", "Images & design", "Data & spreadsheets",
    "Marketing", "Planning", "Brainstorming", "Learning new apps", "Websites"];
  const TYPES = [
    { id: "personal", t: "Personal", d: "Everyday life, ideas, learning and fun.", i: '<path d="M3 11 12 3l9 8v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/>' },
    { id: "work", t: "Work", d: "Emails, documents, meetings and your job.", i: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>' },
    { id: "study", t: "Study", d: "Classes, exams, research and assignments.", i: '<path d="m2 9 10-5 10 5-10 5z"/><path d="M6 11v5c3 2 9 2 12 0v-5"/>' },
  ];

  const S = { profile: {}, account: {}, step: "welcome", root: null, mode: "signup", busy: false, error: "", recovery: "", pollTimer: 0, onlyAuth: false, required: false };

  // ------------------------------------------------------------------ shell
  function mount() {
    if (S.root) return;
    S.root = document.createElement("div");
    S.root.id = "onboarding";
    S.root.innerHTML = `<div class="ob-bg"><i></i><i></i><i></i></div><div class="ob-card" role="dialog" aria-modal="true"></div>`;
    document.body.appendChild(S.root);
    requestAnimationFrame(() => S.root.classList.add("open"));
  }
  function unmount() {
    if (!S.root) return;
    clearTimeout(S.pollTimer);
    S.root.classList.remove("open");
    const r = S.root;
    S.root = null;
    setTimeout(() => r.remove(), 320);
  }
  const card = () => S.root && S.root.querySelector(".ob-card");
  function go(step) { S.step = step; S.error = ""; draw(); }

  const ORDER = ["welcome", "account", "about", "type", "goals", "boost", "ready"];
  // F57: the Gemini key step is for builds with own AI keys only (v1 has none).
  const ownKeys = () => !!window.oculizOwnKeys;
  function dots() {
    const order = ORDER.filter((s) => s !== "boost" || ownKeys());
    const i = order.indexOf(S.step === "recovery" || S.step === "signin" || S.step === "recover" ? "account" : S.step);
    return `<div class="ob-dots">${order.map((_, k) => `<i class="${k <= i ? "on" : ""}"></i>`).join("")}</div>`;
  }
  const errBox = () => (S.error ? `<p class="ob-err">${esc(S.error)}</p>` : "");

  function draw() {
    const c = card();
    if (!c) return;
    c.classList.remove("in");
    void c.offsetWidth;
    c.classList.add("in");
    c.innerHTML = (VIEWS[S.step] || VIEWS.welcome)();
    wire[S.step] && wire[S.step](c);
    c.querySelector("input:not([type=checkbox]), textarea")?.focus();
  }

  const VIEWS = {
    welcome: () => `
      <div class="ob-hero"><span class="omark ob" aria-hidden="true"><img src="assets/logo-ring-t.png" alt="" class="om-ring" draggable="false" /></span><img src="assets/wordmark.png" alt="Oculiz" class="ob-word" /></div>
      <h1>One intelligence.<br/>Million possibilities.</h1>
      <p class="ob-lead">Every AI in one place, a companion that sees your screen when you ask, and studios for images, slides and websites. Let's set you up in a minute.</p>
      <button type="button" class="ob-primary" data-next>Get started</button>
      <p class="ob-fine">By continuing you agree to the <a href="#" data-url="https://oculiz.com/terms">Terms</a> and <a href="#" data-url="https://oculiz.com/privacy">Privacy Policy</a>.</p>`,

    account: () => `${dots()}
      <h2>${S.mode === "signup" ? "Create your Oculiz account" : "Welcome back"}</h2>
      <p class="ob-lead">${S.mode === "signup" ? "Keep your profile, usage and projects with you on any PC." : "Sign in to pick up where you left off."}</p>
      <button type="button" class="ob-google" data-google>${GOOGLE}<span>Continue with Google</span></button>
      <div class="ob-or"><span>or with email</span></div>
      ${S.mode === "signup" ? `<input id="obName" placeholder="Your full name" autocomplete="name" maxlength="80" />` : ""}
      <input id="obEmail" type="email" placeholder="Email" autocomplete="email" />
      <div class="ob-pw"><input id="obPw" type="password" placeholder="${S.mode === "signup" ? "Create a password (8+ characters)" : "Password"}" autocomplete="${S.mode === "signup" ? "new-password" : "current-password"}" /><button type="button" class="ob-eye" data-eye>Show</button></div>
      ${errBox()}
      <button type="button" class="ob-primary" data-submit ${S.busy ? "disabled" : ""}>${S.busy ? '<span class="ob-spin"></span>' : S.mode === "signup" ? "Create account" : "Sign in"}</button>
      <div class="ob-alt">${S.mode === "signup"
        ? `Already have an account? <a href="#" data-mode="signin">Sign in</a>`
        : `New to Oculiz? <a href="#" data-mode="signup">Create an account</a> · <a href="#" data-forgot>Forgot password?</a>`}</div>
      ${S.onlyAuth && !S.required ? `<button type="button" class="ob-skip" data-close>Cancel</button>` : ""}`,

    google: () => `${dots()}<div class="ob-wait"><span class="ob-spin big"></span></div>
      <h2>Finish in your browser</h2><p class="ob-lead">Choose your Google account in the browser window that just opened. Oculiz will continue on its own.</p>
      ${errBox()}<button type="button" class="ob-skip" data-back>Use email instead</button>`,

    recover: () => `${dots()}
      <h2>Reset your password</h2>
      <p class="ob-lead">Enter the recovery code you saved when you created your account.</p>
      <input id="obEmail" type="email" placeholder="Email" autocomplete="email" />
      <input id="obCode" placeholder="Recovery code (XXXX-XXXX-XXXX-XXXX)" autocomplete="off" spellcheck="false" />
      <input id="obPw" type="password" placeholder="New password (8+ characters)" autocomplete="new-password" />
      ${errBox()}
      <button type="button" class="ob-primary" data-submit ${S.busy ? "disabled" : ""}>${S.busy ? '<span class="ob-spin"></span>' : "Reset password"}</button>
      <div class="ob-alt">Lost your code too? Email <a href="#" data-url="mailto:hello@oculiz.com">hello@oculiz.com</a> from the same address.</div>
      <button type="button" class="ob-skip" data-back>Back to sign in</button>`,

    recovery: () => `${dots()}
      <h2>Save your recovery code</h2>
      <p class="ob-lead">If you ever forget your password, this code is the only way back in. It's shown once. Keep it somewhere safe.</p>
      <div class="ob-code"><code>${esc(S.recovery)}</code><button type="button" data-copy>Copy</button></div>
      <button type="button" class="ob-ghost" data-save>Save as a text file</button>
      <label class="ob-check"><input type="checkbox" id="obSaved" /> I've saved my recovery code</label>
      <button type="button" class="ob-primary" data-next disabled>Continue</button>`,

    about: () => `${dots()}
      <h2>Tell us about you</h2>
      <p class="ob-lead">So Oculiz can make itself yours.</p>
      <label class="ob-field"><span>Full name</span><input id="obFull" value="${esc(S.profile.name || S.account.name || "")}" autocomplete="name" maxlength="80" /></label>
      <label class="ob-field"><span>What should Oculiz call you?</span><input id="obNick" value="${esc(S.profile.nickname || "")}" placeholder="A first name, a nickname, anything" maxlength="40" /></label>
      <label class="ob-field"><span>Date of birth</span><input id="obDob" type="date" value="${esc(S.profile.dob || "")}" max="${new Date().toISOString().slice(0, 10)}" /></label>
      <p class="ob-fine">Your date of birth is only used to confirm you're 13 or older, and for a birthday hello.</p>
      ${errBox()}
      <button type="button" class="ob-primary" data-submit ${S.busy ? "disabled" : ""}>${S.busy ? '<span class="ob-spin"></span>' : "Continue"}</button>`,

    type: () => `${dots()}
      <h2>How will you mostly use Oculiz${S.profile.nickname ? ", " + esc(S.profile.nickname) : ""}?</h2>
      <p class="ob-lead">You can use it for anything; this just shapes your suggestions.</p>
      <div class="ob-types">${TYPES.map((t) => `<button type="button" class="ob-type ${S.profile.use_type === t.id ? "on" : ""}" data-type="${t.id}">
        <span class="ico"><svg viewBox="0 0 24 24">${t.i}</svg></span><b>${t.t}</b><span>${t.d}</span></button>`).join("")}</div>
      <button type="button" class="ob-primary" data-next ${S.profile.use_type ? "" : "disabled"}>Continue</button>`,

    goals: () => `${dots()}
      <h2>What will you do with Oculiz?</h2>
      <p class="ob-lead">Pick as many as you like.</p>
      <div class="ob-goals">${GOALS.map((g) => `<button type="button" class="ob-goal ${(S.profile.goals || []).includes(g) ? "on" : ""}" data-goal="${esc(g)}">${esc(g)}</button>`).join("")}</div>
      <label class="ob-field"><span>${S.profile.use_type === "study" ? "What are you studying?" : S.profile.use_type === "work" ? "What do you do?" : "Anything else? (optional)"}</span>
        <input id="obRole" value="${esc(S.profile.role || "")}" placeholder="${S.profile.use_type === "study" ? "e.g. Computer science, Class 12" : "e.g. Product manager, founder, designer"}" maxlength="80" /></label>
      ${errBox()}
      <button type="button" class="ob-primary" data-submit ${S.busy ? "disabled" : ""}>${S.busy ? '<span class="ob-spin"></span>' : "Continue"}</button>`,

    boost: () => `${dots()}
      <h2>Make your companion brilliant, free</h2>
      <p class="ob-lead">Oculiz works right away. Add a free Google Gemini key and the companion gets Google's best
        screen understanding: sharper pointing and smarter step-by-step help, without using your Oculiz credits.
        It takes about a minute.</p>
      <ol class="ob-steps">
        <li><span>Open Google AI Studio and sign in with Google</span><button type="button" class="ob-mini" data-studio>Open</button></li>
        <li><span>Click <b>Create API key</b>, then copy it</span></li>
        <li><span>Paste it here</span></li>
      </ol>
      <input id="obKey" placeholder="Paste your key (it starts with AIza…)" autocomplete="off" spellcheck="false" />
      ${errBox()}
      <button type="button" class="ob-primary" data-connect ${S.busy ? "disabled" : ""}>${S.busy ? '<span class="ob-spin"></span>' : "Connect Google Gemini"}</button>
      <button type="button" class="ob-skip" data-skipboost>${S.onlyAuth ? "Cancel" : "Skip for now"}</button>
      <p class="ob-fine">Your key stays on this PC (in Windows Credential Manager) and is only sent to Google. Google's free
        tier has daily limits, and Google may use free-tier requests to improve its services.</p>`,

    ready: () => `${dots()}
      <div class="ob-hero small"><span class="omark ob sm2" aria-hidden="true"><img src="assets/logo-ring-t.png" alt="" class="om-ring" draggable="false" /></span></div>
      <h2>You're all set${S.profile.nickname ? ", " + esc(S.profile.nickname) : ""}.</h2>
      <p class="ob-lead">Want a quick tour? It takes about a minute and shows you everything: asking, the companion, studios, apps, settings and your usage.</p>
      <button type="button" class="ob-primary" data-tour>Show me around</button>
      <button type="button" class="ob-skip" data-done>Skip the tour</button>`,
  };

  // ------------------------------------------------------------------ wiring
  function openUrl(u) { fetch("/api/open-external", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: u }) }).catch(() => window.open(u)); }
  const wire = {
    welcome(c) { c.querySelector("[data-next]").addEventListener("click", () => go("account")); links(c); },
    account(c) {
      c.querySelectorAll("[data-mode]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); S.mode = a.dataset.mode; go("account"); }));
      c.querySelector("[data-forgot]")?.addEventListener("click", (e) => { e.preventDefault(); go("recover"); });
      c.querySelector("[data-skip]")?.addEventListener("click", () => go("about"));
      c.querySelector("[data-close]")?.addEventListener("click", unmount);
      c.querySelector("[data-eye]").addEventListener("click", (e) => { const p = $("#obPw", c); p.type = p.type === "password" ? "text" : "password"; e.target.textContent = p.type === "password" ? "Show" : "Hide"; });
      c.querySelector("[data-google]").addEventListener("click", google);
      const submit = () => emailAuth(c);
      c.querySelector("[data-submit]").addEventListener("click", submit);
      c.querySelectorAll("input").forEach((i) => i.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); }));
    },
    google(c) { c.querySelector("[data-back]").addEventListener("click", () => { clearTimeout(S.pollTimer); go("account"); }); },
    recover(c) {
      c.querySelector("[data-back]").addEventListener("click", () => { S.mode = "signin"; go("account"); });
      c.querySelector("[data-submit]").addEventListener("click", () => recover(c));
      links(c);
    },
    recovery(c) {
      c.querySelector("[data-copy]").addEventListener("click", (e) => { navigator.clipboard.writeText(S.recovery); e.target.textContent = "Copied"; });
      c.querySelector("[data-save]").addEventListener("click", () => {
        const blob = new Blob([`Oculiz recovery code\n\nAccount: ${S.account.email || ""}\nRecovery code: ${S.recovery}\n\nUse it at Sign in → Forgot password. Keep this file private.\n`], { type: "text/plain" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "Oculiz recovery code.txt";
        a.click();
      });
      const box = $("#obSaved", c), next = c.querySelector("[data-next]");
      box.addEventListener("change", () => (next.disabled = !box.checked));
      next.addEventListener("click", () => afterAuth());
    },
    about(c) {
      c.querySelector("[data-submit]").addEventListener("click", async () => {
        const name = $("#obFull", c).value.trim(), nickname = $("#obNick", c).value.trim(), dob = $("#obDob", c).value;
        if (!name) { S.error = "Tell us your name."; return draw(); }
        if (!dob) { S.error = "Add your date of birth."; return draw(); }
        if (age(dob) < 13) { S.error = "Oculiz is for people aged 13 and over."; return draw(); }
        Object.assign(S.profile, { name, nickname: nickname || name.split(" ")[0], dob });
        await save({ name, nickname: S.profile.nickname, dob }, "type");
      });
    },
    type(c) {
      c.querySelectorAll("[data-type]").forEach((b) => b.addEventListener("click", () => {
        S.profile.use_type = b.dataset.type;
        c.querySelectorAll("[data-type]").forEach((x) => x.classList.toggle("on", x === b));
        c.querySelector("[data-next]").disabled = false;
      }));
      c.querySelector("[data-next]").addEventListener("click", () => save({ use_type: S.profile.use_type }, "goals"));
    },
    goals(c) {
      c.querySelectorAll("[data-goal]").forEach((b) => b.addEventListener("click", () => {
        const g = b.dataset.goal, set = new Set(S.profile.goals || []);
        set.has(g) ? set.delete(g) : set.add(g);
        S.profile.goals = [...set];
        b.classList.toggle("on", set.has(g));
      }));
      c.querySelector("[data-submit]").addEventListener("click", () => {
        S.profile.role = $("#obRole", c).value.trim();
        save({ goals: S.profile.goals || [], role: S.profile.role, onboarded: true }, ownKeys() ? "boost" : "ready");
      });
    },
    boost(c) {
      c.querySelector("[data-studio]").addEventListener("click", () => openUrl("https://aistudio.google.com/apikey"));
      c.querySelector("[data-skipboost]").addEventListener("click", () => (S.onlyAuth ? unmount() : go("ready")));
      const connect = async () => {
        const key = ($("#obKey", c).value || "").trim();
        if (!/^AIza[0-9A-Za-z_\-]{20,}$/.test(key)) { S.error = "That doesn't look like a Google key (it starts with AIza)."; return draw(); }
        S.busy = true; S.error = ""; draw();
        try {
          await api("/api/ai/connect", { method: "POST", body: { provider: "google", api_key: key } });
          S.busy = false;
          try { window.oculizRefreshCapabilities?.(); } catch (e) { /* settings not open */ }
          try { window.__TAURI__?.event?.emit("oc:settings", {}); } catch (e) { /* not in the app */ }
          window.oculizHub?.toast?.("Google Gemini connected");
          if (S.onlyAuth) unmount(); else go("ready");
        } catch (e) { S.busy = false; S.error = e.message; draw(); }
      };
      c.querySelector("[data-connect]").addEventListener("click", connect);
      $("#obKey", c).addEventListener("keydown", (e) => { if (e.key === "Enter") connect(); });
    },
    ready(c) {
      c.querySelector("[data-tour]").addEventListener("click", () => { finish(); setTimeout(tour, 380); });
      c.querySelector("[data-done]").addEventListener("click", finish);
    },
  };
  function links(c) { c.querySelectorAll("[data-url]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); openUrl(a.dataset.url); })); }
  function age(dob) {
    const b = new Date(dob + "T00:00:00"), n = new Date();
    let a = n.getFullYear() - b.getFullYear();
    if (n.getMonth() < b.getMonth() || (n.getMonth() === b.getMonth() && n.getDate() < b.getDate())) a--;
    return a;
  }

  async function emailAuth(c) {
    const email = $("#obEmail", c).value.trim(), password = $("#obPw", c).value;
    const name = $("#obName", c)?.value.trim() || "";
    if (!/^\S+@\S+\.\S+$/.test(email)) { S.error = "Enter a valid email."; return draw(); }
    if (password.length < 8) { S.error = "Passwords need at least 8 characters."; return draw(); }
    if (S.mode === "signup" && !name) { S.error = "Tell us your name."; return draw(); }
    S.busy = true; S.error = ""; draw();
    try {
      const d = await api(`/api/oculiz/email/${S.mode === "signup" ? "signup" : "signin"}`, { method: "POST", body: { email, password, name } });
      S.account = d;
      S.profile = { ...(d.profile || {}), name: (d.profile && d.profile.name) || name };
      S.busy = false;
      if (d.recovery_code) { S.recovery = d.recovery_code; go("recovery"); }
      else afterAuth();
    } catch (e) { S.busy = false; S.error = e.message; draw(); }
  }
  async function recover(c) {
    const email = $("#obEmail", c).value.trim(), code = $("#obCode", c).value.trim(), password = $("#obPw", c).value;
    if (!email || !code || password.length < 8) { S.error = "Fill in your email, recovery code and a new password (8+ characters)."; return draw(); }
    S.busy = true; S.error = ""; draw();
    try {
      const d = await api("/api/oculiz/email/recover", { method: "POST", body: { email, password, recovery_code: code } });
      S.account = d; S.profile = d.profile || {}; S.busy = false;
      S.recovery = d.recovery_code;
      go("recovery");
    } catch (e) { S.busy = false; S.error = e.message; draw(); }
  }
  async function google() {
    S.error = "";
    try { await api("/api/oculiz/signin", { method: "POST", body: {} }); } catch (e) { S.error = e.message; return draw(); }
    go("google");
    const started = Date.now();
    const poll = async () => {
      if (S.step !== "google") return;
      try {
        const a = await api("/api/oculiz/account?refresh=1");
        if (a.signed_in && !a.guest) {
          const p = await api("/api/oculiz/profile");
          S.account = p; S.profile = p.profile || {};
          if (!S.profile.name && p.name) S.profile.name = p.name;
          return afterAuth();
        }
      } catch { /* keep waiting */ }
      if (Date.now() - started > 5 * 60000) { S.error = "Didn't see the sign-in finish. Try again."; return go("account"); }
      S.pollTimer = setTimeout(poll, 2000);
    };
    S.pollTimer = setTimeout(poll, 2000);
  }
  function afterAuth() {
    window.oculizHub?.profileChanged?.();
    window.oculizHub?.refreshUsage?.();
    try { window.oculizApp?.renderConversationList?.(); } catch (e) { /* not ready */ }
    if (S.required && S.profile.onboarded_at) {
      // Signed back in: everything is where it was.
      S.required = false;
      fetch("/api/oculiz/onboarding", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ done: true }) })
        .then(wakeCompanion, wakeCompanion);
      unmount();
      window.oculizHub?.toast?.("Signed in");
      return;
    }
    if (S.required) { S.required = false; S.onlyAuth = false; go("about"); return; }
    if (S.onlyAuth) { unmount(); window.oculizHub?.toast?.("Signed in"); return; }
    // Already set up on another PC: straight to the end.
    if (S.profile.onboarded_at && S.profile.dob) { fetch("/api/oculiz/onboarding", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).then(wakeCompanion, wakeCompanion); go("ready"); return; }
    go("about");
  }
  async function save(changes, next) {
    S.busy = true; S.error = ""; draw();
    try {
      await api("/api/oculiz/profile", { method: "PUT", body: changes });
      S.busy = false;
      if (next === "__close") { unmount(); window.oculizHub?.profileChanged?.(); window.oculizHub?.toast?.("Profile saved"); return; }
      go(next);
    } catch (e) { S.busy = false; S.error = e.message; draw(); }
  }
  // Tell the companion overlays to re-read their settings (they switch on
  // once setup is done).
  const wakeCompanion = () => { try { window.__TAURI__?.event?.emit("oc:settings", {}); } catch (e) { /* not in the app */ } };
  function finish() {
    fetch("/api/oculiz/onboarding", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ done: true }) })
      .then(wakeCompanion, wakeCompanion);
    unmount();
    window.oculizHub?.profileChanged?.();
  }

  // ------------------------------------------------------------------ tour
  const TOUR = [
    { sel: "#transcript", title: "Ask anything", text: "Type a question, paste text or drop in a file, then press Enter. Oculiz picks the best AI for each question on its own." },
    { sel: "#contextToggle", title: "Attach files and images", text: "Add documents, code or photos. Everything you share is kept in your Library so you can find it again." },
    { sel: "#tuneToggle", title: "Choose the AI yourself", text: "Leave it on Auto, or pick a specific model. Every reply shows which model answered." },
    { sel: "#micBtn", title: "Talk instead of typing", text: "Start a voice conversation. Just speak; Oculiz knows when you've finished, answers out loud in a natural voice, and keeps listening until you end it." },
    { sel: "#screenShareBtn", title: "Present your screen", text: "Oculiz steps aside and watches with you. Talk or type, and it answers out loud and points at things on your screen. It only looks while you're presenting." },
    { sel: ['[data-go="image"]', '[data-go="video"]', '[data-go="slides"]', '[data-go="websites"]'], title: "Studios", text: "Create images, slides and complete websites from a sentence. Video Studio arrives with the Max plan." },
    { sel: ['[data-go="experts"]', '[data-go="projects"]'], title: "Experts and Projects", text: "Chat with specialists like a Code Mentor or Writing Coach, and keep related chats, files and instructions together in Projects." },
    { sel: '[data-go="library"]', title: "Your Library", text: "Every file you upload or paste, and everything Oculiz makes for you, lives here: searchable, with favourites." },
    { sel: "#sideSearch", title: "Find any chat", text: "Search every conversation by title or by anything that was said in it. Press Ctrl+K from anywhere in Oculiz." },
    { sel: '[data-go="activity"]', title: "Activity and background jobs", text: "Every question with when you asked, the files you sent and which AI answered, plus the longer jobs Oculiz is working on for you in the background." },
    { sel: "#hubUsage", title: "Your credits", text: "The built-in Oculiz AI and the studios use credits. This shows how many you have left and exactly when they refill. Click it for details." },
    { sel: "#hubUser", title: "You and your settings", text: "Your profile, usage, plans, sign-in and Settings (connect your apps, tune the companion, voice and shortcuts). You can replay this tour from here too." },
    { sel: null, title: "Meet your companion", companion: true, text: "" },
    { sel: null, title: "That's everything", final: true, text: "" },
  ];
  let T = null;

  function tour() {
    if (T) return;
    window.oculizApp?.startNewChat?.();
    document.querySelector(".shell")?.classList.remove("sidebar-collapsed");
    T = { i: 0, root: document.createElement("div") };
    T.root.id = "tour";
    T.root.innerHTML = `<div class="tour-hole"></div><div class="tour-tip" role="dialog" aria-live="polite"></div>`;
    document.body.appendChild(T.root);
    requestAnimationFrame(() => T.root.classList.add("open"));
    document.addEventListener("keydown", tourKeys, true);
    window.addEventListener("resize", place);
    setTimeout(show, 260);
  }
  function tourKeys(e) {
    if (!T) return;
    if (e.key === "Escape") { e.preventDefault(); endTour(); }
    else if (e.key === "ArrowRight" || e.key === "Enter") { e.preventDefault(); next(1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); next(-1); }
  }
  function next(d) { if (!T) return; T.i = Math.max(0, T.i + d); if (T.i >= TOUR.length) return endTour(); show(); }
  function endTour() {
    if (!T) return;
    document.removeEventListener("keydown", tourKeys, true);
    window.removeEventListener("resize", place);
    T.root.classList.remove("open");
    const r = T.root;
    T = null;
    setTimeout(() => r.remove(), 300);
    document.querySelector("#transcript")?.focus();
  }
  function rectOf(sel) {
    const list = (Array.isArray(sel) ? sel : [sel]).map((s) => document.querySelector(s)).filter((el) => el && el.offsetParent !== null);
    if (!list.length) return null;
    const rs = list.map((el) => el.getBoundingClientRect());
    const x = Math.min(...rs.map((r) => r.left)), y = Math.min(...rs.map((r) => r.top));
    return { x, y, w: Math.max(...rs.map((r) => r.right)) - x, h: Math.max(...rs.map((r) => r.bottom)) - y };
  }
  function show() {
    const st = TOUR[T.i];
    const tip = T.root.querySelector(".tour-tip");
    const name = S.profile.nickname || "";
    let body = esc(st.text);
    if (st.companion) {
      body = `<div class="tour-comp"><div class="tc-orb"><img src="assets/buddy-ring.png" alt="" /></div><ul>
        <li><b>Hold Ctrl+O</b> anywhere and talk. Let go and Oculiz answers out loud.</li>
        <li><b>Say "Hey Oculiz"</b>, even with this window closed.</li>
        <li><b>Click the floating orb</b> on your screen to talk or type. Drag it anywhere, even to another monitor.</li>
        <li>Ask <b>"where is…"</b> or <b>"guide me"</b> and it points at the exact buttons, one step at a time.</li></ul></div>`;
    }
    if (st.final) {
      body = `You're ready${name ? ", " + esc(name) : ""}. Ask your first question below, or open a studio from the left. You can replay this tour any time from your name in the bottom-left corner.`;
    }
    tip.innerHTML = `<div class="tt-step">${T.i + 1} / ${TOUR.length}</div><h3>${esc(st.title)}</h3><div class="tt-body">${body}</div>
      <div class="tt-actions"><button type="button" class="tt-skip" data-a="skip">${st.final ? "" : "Skip tour"}</button>
        <span class="grow"></span>${T.i ? '<button type="button" class="tt-back" data-a="back">Back</button>' : ""}
        <button type="button" class="tt-next" data-a="next">${st.final ? "Start using Oculiz" : T.i === TOUR.length - 2 ? "Finish" : "Next"}</button></div>`;
    tip.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => {
      const a = b.dataset.a;
      if (a === "skip") endTour(); else next(a === "back" ? -1 : 1);
    }));
    tip.classList.remove("in");
    void tip.offsetWidth;
    tip.classList.add("in");
    place();
    tip.querySelector(".tt-next").focus();
  }
  function place() {
    if (!T) return;
    const st = TOUR[T.i], hole = T.root.querySelector(".tour-hole"), tip = T.root.querySelector(".tour-tip");
    const r = st.sel ? rectOf(st.sel) : null;
    const W = window.innerWidth, H = window.innerHeight, pad = 8;
    if (!r) {
      hole.style.cssText = `left:${W / 2}px;top:${H / 2}px;width:0;height:0;`;
      tip.style.left = Math.max(16, (W - tip.offsetWidth) / 2) + "px";
      tip.style.top = Math.max(16, (H - tip.offsetHeight) / 2) + "px";
      tip.dataset.side = "center";
      return;
    }
    hole.style.cssText = `left:${r.x - pad}px;top:${r.y - pad}px;width:${r.w + pad * 2}px;height:${r.h + pad * 2}px;`;
    const tw = tip.offsetWidth, th = tip.offsetHeight, gap = 18, m = 12;
    // Candidate spots around the highlight; each is kept on screen, and the
    // first one that doesn't cover the highlight wins (the card must never
    // hide what it's talking about).
    const hx = r.x - pad, hy = r.y - pad, hw = r.w + pad * 2, hh = r.h + pad * 2;
    const spots = [
      ["right", hx + hw + gap, r.y + r.h / 2 - th / 2],
      ["below", r.x + r.w / 2 - tw / 2, hy + hh + gap],
      ["below", hx + hw - tw, hy + hh + gap],
      ["below", hx, hy + hh + gap],
      ["above", r.x + r.w / 2 - tw / 2, hy - gap - th],
      ["above", hx + hw - tw, hy - gap - th],
      ["left", hx - gap - tw, r.y + r.h / 2 - th / 2],
      ["left", hx - gap - tw, hy],
    ];
    const clampX = (x) => Math.min(Math.max(m, x), W - tw - m);
    const clampY = (y) => Math.min(Math.max(m, y), H - th - m);
    const clear = (x, y) => x + tw <= hx - 4 || x >= hx + hw + 4 || y + th <= hy - 4 || y >= hy + hh + 4;
    let best = null;
    for (const [side, x0, y0] of spots) {
      const x = clampX(x0), y = clampY(y0);
      if (clear(x, y)) { best = [side, x, y]; break; }
    }
    if (!best) {
      // Nothing fits cleanly (a huge highlight): the corner farthest from it.
      const cx = hx + hw / 2 < W / 2 ? W - tw - m : m, cy = hy + hh / 2 < H / 2 ? H - th - m : m;
      best = ["center", cx, cy];
    }
    tip.dataset.side = best[0];
    tip.style.left = best[1] + "px";
    tip.style.top = best[2] + "px";
  }

  // ------------------------------------------------------------------ public
  async function start(force) {
    let d = {};
    try { d = await api("/api/oculiz/profile"); } catch { return; }
    S.account = d;
    S.profile = d.profile || {};
    // Nobody signed in: Oculiz needs an account, so ask before anything else.
    const signedIn = !!(d.auth && (d.auth.google || d.auth.email)) && d.plan !== "guest" && !d.needs_sign_in;
    if (!signedIn) { requireSignIn(d.onboarded || (d.profile && d.profile.onboarded_at) ? "signin" : "signup", !d.onboarded); return; }
    if (d.onboarded && !force) return;
    // Signed in on another PC and already set up: no need to ask again.
    if (!force && d.profile && d.profile.onboarded_at && d.auth && (d.auth.google || d.auth.email)) {
      fetch("/api/oculiz/onboarding", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).then(wakeCompanion, wakeCompanion);
      return;
    }
    S.onlyAuth = false;
    mount();
    go(d.auth && (d.auth.google || d.auth.email) ? "about" : "welcome");
  }
  /** The sign-in screen that can't be skipped (first run, or after signing out). */
  function requireSignIn(mode, fromWelcome) {
    S.required = true;
    S.onlyAuth = true;
    S.mode = mode === "signup" ? "signup" : "signin";
    mount();
    go(fromWelcome ? "welcome" : "account");
  }
  function auth(mode) {
    S.onlyAuth = true;
    S.mode = mode === "signup" ? "signup" : "signin";
    mount();
    go("account");
  }
  async function editProfile() {
    try { const d = await api("/api/oculiz/profile"); S.account = d; S.profile = d.profile || {}; } catch { /* use cached */ }
    S.onlyAuth = true;
    mount();
    go("about");
    // In edit mode "Continue" saves everything and closes.
    const c = card();
    const btn = c && c.querySelector("[data-submit]");
    if (btn) {
      btn.textContent = "Save";
      btn.replaceWith(btn.cloneNode(true));
      c.querySelector("[data-submit]").addEventListener("click", async () => {
        const name = $("#obFull", c).value.trim(), nickname = $("#obNick", c).value.trim(), dob = $("#obDob", c).value;
        if (dob && age(dob) < 13) { S.error = "Oculiz is for people aged 13 and over."; return; }
        await save({ name, nickname, dob }, "__close");
      });
      const close = document.createElement("button");
      close.type = "button"; close.className = "ob-skip"; close.textContent = "Cancel";
      close.addEventListener("click", unmount);
      c.appendChild(close);
    }
  }

  function boost() {
    if (!ownKeys()) return;
    S.onlyAuth = true;
    mount();
    go("boost");
  }

  window.OculizOnboarding = { start, tour, auth, editProfile, boost, requireSignIn };
  const boot = () => setTimeout(() => start(false), 300);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
