/* Settings → Account: who you are in Oculiz, your credits, your profile,
 * sign-in (Google or email), sign out and delete account. */
(function () {
  "use strict";

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const state = { root: null, data: null, profile: null, waiting: false, error: "" };
  let pollTimer = 0;

  const until = (iso) => {
    const ms = new Date(iso) - Date.now();
    if (!(ms > 0)) return "soon";
    const h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000);
    return h >= 48 ? "in " + Math.round(h / 24) + " days" : h ? `in ${h}h ${m}m` : `in ${m} min`;
  };
  const planLabel = (p) => ({ pro: "Pro", max: "Max" }[p] || "Free");
  const typeLabel = (t) => ({ personal: "Personal", work: "Work", study: "Study" }[t] || "Not set");

  async function load(force) {
    try { state.data = await (await fetch("/api/oculiz/account" + (force ? "?refresh=1" : ""))).json(); } catch { state.data = null; }
    try { state.profile = await (await fetch("/api/oculiz/profile?refresh=" + (force ? "true" : "false"))).json(); } catch { state.profile = null; }
  }

  function usage(d) {
    const limit = d.credits_limit || d.daily_limit || 0;
    const left = d.credits_left != null ? d.credits_left : d.left_today;
    const used = left != null ? Math.max(0, limit - left) : 0;
    const pct = limit ? Math.min(100, (used / limit) * 100) : 0;
    return `
      <div class="oa-usage">
        <div class="oa-usage-top"><span>Oculiz credits ${d.period === "month" ? "this month" : "today"}</span>
          <b>${left != null ? `${Math.floor(left)} of ${esc(limit)} left` : d.offline ? "Can't reach Oculiz's server" : "—"}</b></div>
        <div class="oa-bar"><i style="width:${pct}%"></i></div>
        <small>${d.resets_at ? `Refills ${until(d.resets_at)}. ` : ""}${window.oculizOwnKeys ? "Your own AI keys (Connect AI) are always used first and never use credits." : ""}
          <a href="#" data-act="usage">See what things cost</a></small>
      </div>`;
  }

  function profileBlock() {
    const p = (state.profile && state.profile.profile) || {};
    const rows = [
      ["Name", p.name || "—"], ["Oculiz calls you", p.nickname || "—"],
      ["Date of birth", p.dob ? new Date(p.dob + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }) : "—"],
      ["Mostly for", typeLabel(p.use_type)], ["Interests", (p.goals || []).join(", ") || "—"],
    ];
    return `<div class="oa-profile">
      <div class="oa-profile-head"><b>Your profile</b><button type="button" class="ghost-btn" data-act="edit">Edit</button></div>
      ${rows.map(([k, v]) => `<div class="oa-prow"><span>${k}</span><b>${esc(v)}</b></div>`).join("")}
    </div>`;
  }

  function render() {
    const root = state.root;
    if (!root) return;
    const d = state.data || {};
    const p = (state.profile && state.profile.profile) || {};
    const display = p.nickname || p.name || d.name || "";
    if (!d.ai_ready) {
      root.innerHTML = `
        <div class="oa-card">
          <div class="oa-head"><span class="oa-mark"><img src="assets/buddy-ring.png" alt="" /></span>
            <div><b>${d.error ? "Sign in to use Oculiz AI" : "Oculiz AI is offline"}</b><span>${d.error ? esc(d.error) : "Oculiz couldn't reach its server. Check your internet connection" + (window.oculizOwnKeys ? ", or use your own AI in Connect AI." : ".")}</span></div></div>
          <div class="oa-actions">${d.error ? `<button type="button" class="ghost-btn" data-act="signin">Sign in</button>` : `<button type="button" class="ghost-btn" data-act="retry">Try again</button>`}</div>
        </div>`;
    } else if (d.guest) {
      root.innerHTML = `
        <div class="oa-card on">
          <div class="oa-head"><span class="oa-mark"><img src="assets/buddy-ring.png" alt="" /></span>
            <div><b>${display ? esc(display) + ", Oculiz AI is ready" : "Oculiz AI is ready"}</b><span>Built in and free. No sign-in or key needed.</span></div>
            <span class="oa-plan">Free</span></div>
          ${usage(d)}
          <div class="oa-signin">
            <span>Create an account to keep your profile, usage and projects across PCs, and to get Pro when it launches.</span>
            <div class="oa-signin-row">
              <button type="button" class="oa-google${state.waiting ? " waiting" : ""}" data-act="google" ${state.waiting ? "disabled" : ""}>
                ${state.waiting ? '<span class="ax-spin"></span> Finish in your browser…' : '<img src="assets/ai/google-color.svg" alt="" /> Continue with Google'}</button>
              <button type="button" class="ghost-btn" data-act="signup">Sign up with email</button>
              <button type="button" class="ghost-btn" data-act="signin">Sign in</button>
            </div>
            ${state.waiting ? '<button type="button" class="ghost-btn oa-cancel" data-act="cancel">Cancel</button>' : ""}
            ${state.error ? `<p class="cx-error">${esc(state.error)}</p>` : ""}
          </div>
          ${profileBlock()}
          <p class="oa-fine">Oculiz only receives your name and email from Google. Your screen, voice and files stay on this PC.</p>
        </div>`;
    } else {
      const initial = (display || d.email || "?").trim().slice(0, 1).toUpperCase();
      const via = state.profile && state.profile.auth ? [state.profile.auth.google && "Google", state.profile.auth.email && "email and password"].filter(Boolean).join(" and ") : "";
      root.innerHTML = `
        <div class="oa-card on">
          <div class="oa-head"><span class="oa-avatar">${esc(initial)}</span>
            <div><b>${esc(display || "Signed in")}</b><span>${esc(d.email || "")}${via ? " · signs in with " + esc(via) : ""}</span></div>
            <span class="oa-plan${d.pro ? " pro" : ""}">${planLabel(d.plan)}</span></div>
          ${usage(d)}
          ${d.pro ? "" : `<p class="oa-pro">Oculiz Pro, coming soon: 2,000 credits a month, stronger models and Connect Apps (Gmail, Calendar, Slack, Notion…). <a href="#" data-act="plans">See plans</a></p>`}
          ${profileBlock()}
          <div class="oa-actions split">
            <button type="button" class="ghost-btn oa-danger" data-act="delete">Delete account</button>
            <span class="grow"></span>
            <button type="button" class="ghost-btn" data-act="tour">Take the tour</button>
            <button type="button" class="ghost-btn" data-act="signout">Sign out</button>
          </div>
        </div>`;
    }
    root.querySelectorAll("[data-act]").forEach((el) => el.addEventListener("click", onAct));
  }

  async function onAct(e) {
    e.preventDefault();
    const act = e.currentTarget.dataset.act;
    const ob = window.OculizOnboarding, hub = window.oculizHub;
    if (act === "google") {
      state.error = "";
      const r = await post("/api/oculiz/signin").catch(() => null);
      if (!r || !r.ok) { state.error = "Couldn't open the sign-in page."; render(); return; }
      state.waiting = Date.now();
      render();
      poll();
    } else if (act === "cancel") { state.waiting = false; clearTimeout(pollTimer); render(); }
    else if (act === "signin" || act === "signup") ob?.auth(act);
    else if (act === "edit") ob?.editProfile();
    else if (act === "tour") ob?.tour();
    else if (act === "usage") hub?.openUsage();
    else if (act === "plans") hub?.openPlans();
    else if (act === "retry") { await load(true); render(); }
    else if (act === "signout") {
      if (!(await window.oculizDialog.confirm({ title: "Sign out of Oculiz?", message: "You'll be signed out on this PC. Your chats and Library stay on this PC. Sign in again any time to pick up where you left off.", confirmText: "Sign out" }))) return;
      await post("/api/oculiz/signout");
      window.oculizApp?.startNewChat?.();
      window.OculizOnboarding?.requireSignIn("signin");
      try { window.__TAURI__?.event?.emit("oc:settings", {}); } catch (e) { /* not in the app */ }
    } else if (act === "delete") {
      const typed = await window.oculizDialog.prompt({ title: "Delete your Oculiz account?", message: "This permanently deletes your profile, usage history and app connections on Oculiz's server. Your Library, chats and activity on this PC stay.\n\nType DELETE to confirm.", placeholder: "DELETE", match: "DELETE", confirmText: "Delete account", danger: true });
      if ((typed || "").trim().toUpperCase() !== "DELETE") return;
      const r = await fetch("/api/oculiz/account", { method: "DELETE" });
      if (!r.ok) { await window.oculizDialog.notice({ title: "Couldn't delete your account", message: "Something went wrong on our side. Try again in a minute, or email hello@oculiz.com." }); return; }
      await load(true); render(); hub?.profileChanged?.(); hub?.refreshUsage?.();
      await window.oculizDialog.notice({ title: "Account deleted", message: "Your Oculiz account has been deleted." });
    }
  }

  function poll() {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
      if (!state.waiting) return;
      await load(true);
      if (state.data && state.data.signed_in && !state.data.guest) {
        state.waiting = false;
        render();
        window.oculizHub?.profileChanged?.();
        window.oculizHub?.refreshUsage?.();
        if (typeof window.oculizRefreshCapabilities === "function") window.oculizRefreshCapabilities();
        return;
      }
      if (Date.now() - state.waiting > 5 * 60 * 1000) { state.waiting = false; state.error = "Didn't see the sign-in finish. Try again."; render(); return; }
      poll();
    }, 2000);
  }

  window.addEventListener("focus", () => { if (state.waiting) { clearTimeout(pollTimer); poll(); } });

  window.OculizAccount = {
    async mount(root) {
      if (!root) return;
      state.root = root;
      await load(false);
      render();
    },
  };
  const start = () => {
    const root = document.getElementById("oculizAccount");
    if (root) window.OculizAccount.mount(root);
    document.querySelector('.settings-nav-item[data-panel="account"]')?.addEventListener("click", () => window.OculizAccount.mount(root));
    document.getElementById("settingsBtn")?.addEventListener("click", () => setTimeout(() => window.OculizAccount.mount(root), 50));
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
