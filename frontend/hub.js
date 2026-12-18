/* Oculiz hub: the docked sidebar, the personal home screen, the studios
 * (Image, Video, Slides, Websites), Experts, Projects, Library, Activity and
 * the usage card. Talks to backend/hub.py. Loaded before app.js, which calls
 * back into window.oculizHub. */
(function () {
  "use strict";

  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const api = async (url, opts = {}) => {
    const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts,
      body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body });
    const data = r.status === 204 ? {} : await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((data && (typeof data.detail === "string" ? data.detail : "")) || `Something went wrong (${r.status}).`);
    return data;
  };
  const app = () => window.oculizApp;
  const store = {
    get(k, d) { try { const v = localStorage.getItem("oc_" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("oc_" + k, JSON.stringify(v)); } catch { /* storage off */ } },
  };

  const ICON = {
    pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    code: '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    megaphone: '<path d="M3 11v2a1 1 0 0 0 1 1h2l5 4V6L6 10H4a1 1 0 0 0-1 1zM15 8a5 5 0 0 1 0 8M18 5a9 9 0 0 1 0 14"/>',
    rocket: '<path d="M5 15c-1.5 1.3-2 5-2 5s3.7-.5 5-2a2.1 2.1 0 0 0-3-3zM12 15l-3-3a22 22 0 0 1 2-4 13 13 0 0 1 11-6c0 3-1 8-6 11a22 22 0 0 1-4 2z"/>',
    chart: '<path d="M3 3v18h18M7 15l4-4 3 3 5-6"/>',
    book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5zM4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>',
    briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    palette: '<circle cx="13.5" cy="6.5" r="1"/><circle cx="17.5" cy="10.5" r="1"/><circle cx="8.5" cy="7.5" r="1"/><path d="M12 2a10 10 0 0 0 0 20c1.1 0 2-.9 2-2 0-.5-.2-1-.5-1.3-.3-.4-.5-.8-.5-1.3 0-1.1.9-2 2-2h2.3A5.6 5.6 0 0 0 22 10c0-4.4-4.5-8-10-8z"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    map: '<path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3z"/><path d="M9 3v15M15 6v15"/>',
    heart: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21.2l8.8-8.8a5.5 5.5 0 0 0 0-7.8z"/>',
    ledger: '<rect x="4" y="3" width="16" height="18" rx="2.5"/><path d="M8 8h8M8 12h8M8 16h5"/><path d="M16 15.5l1.2 1.2 2.3-2.4"/>',
    window: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M3 9h18M7 6.5h.01M10 6.5h.01"/><path d="M8 14h4M8 17h7"/>',
    teach: '<path d="M2.5 9.5 12 5l9.5 4.5L12 14z"/><path d="M6.5 11.6V16c0 1.3 2.5 2.7 5.5 2.7s5.5-1.4 5.5-2.7v-4.4M21.5 9.5V15"/>',
    play: '<path d="M7 4.5v15l12.5-7.5z"/>',
    bolt: '<path d="M13 2.5 4.5 13.5H11l-1 8L19.5 10H13z"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    dots: '<circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/>',
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
    star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3l-5.5 2.9 1-6.2L3 9.6l6.2-.9z"/>',
    trash: '<path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/>',
    open: '<path d="M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
    folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    monitor: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
    sparkle: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
    crown: '<path d="m3 7 4 4 5-6 5 6 4-4-2 12H5z"/>',
    upload: '<path d="M12 16V4M6 10l6-6 6 6M4 20h16"/>',
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    send: '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4 20-7Z"/>',
    chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  };
  const svg = (name, cls = "") => `<svg viewBox="0 0 24 24" class="${cls}">${ICON[name] || ICON.file}</svg>`;

  const fmtBytes = (n) => n > 1e6 ? (n / 1e6).toFixed(1) + " MB" : n > 1e3 ? Math.round(n / 1e3) + " KB" : n + " B";
  const fmtWhen = (iso) => {
    const d = new Date(iso), s = (Date.now() - d) / 1000;
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    if (s < 7 * 86400) return d.toLocaleDateString(undefined, { weekday: "short" }) + " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: d.getFullYear() !== new Date().getFullYear() ? "numeric" : undefined });
  };
  const until = (iso) => {
    const ms = new Date(iso) - Date.now();
    if (!(ms > 0)) return "soon";
    const h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000);
    if (h >= 48) return "in " + Math.round(h / 24) + " days";
    return h ? `in ${h}h ${m}m` : `in ${m} min`;
  };
  // F39: a Library file's path. Images and video use data-oculiz-src (token.js
  // fetches them with the header, shows a blob: URL); frames use a one-time ticket.
  const fileUrl = (id) => `/api/library/${encodeURIComponent(id)}/file`;
  const toast = (msg, kind = "") => {
    let wrap = $("#hubToasts");
    if (!wrap) { wrap = document.createElement("div"); wrap.id = "hubToasts"; document.body.appendChild(wrap); }
    const t = document.createElement("div");
    t.className = "hub-toast " + kind;
    t.textContent = msg;
    wrap.appendChild(t);
    setTimeout(() => t.classList.add("out"), 3400);
    setTimeout(() => t.remove(), 3800);
  };

  // ----------------------------------------------------------- state
  const S = {
    view: "chat",
    usage: null,
    profile: {},
    ctx: {},                 // {expert_id, expert_name, project_id, project_name}
    projects: [],
    conversations: [],
    lib: { kind: "", q: "", layout: store.get("lib_layout", "grid") },
    act: { source: "app", q: "" },
    rendered: {},
  };

  // ----------------------------------------------------------- sidebar
  const shell = () => $(".shell");
  function setCollapsed(c) {
    shell()?.classList.toggle("sidebar-collapsed", !!c);
    store.set("sidebar_collapsed", !!c);
  }
  function toggleSidebar() { setCollapsed(!shell()?.classList.contains("sidebar-collapsed")); }

  function highlight(name) {
    document.querySelectorAll(".hub-nav-item").forEach((b) => b.classList.toggle("active", b.dataset.go === name && name !== "chat"));
  }

  function open(name, opts = {}) {
    if (name === "chat") { app()?.startNewChat(); return; }
    app()?.showView(name);
    render(name, opts);
  }

  function onView(name) {
    S.view = name;
    highlight(name);
    document.body.dataset.view = name;
  }

  // ----------------------------------------------------------- views
  const VIEWS = ["image", "video", "slides", "websites", "experts", "automations", "projects", "library", "activity"];
  function ensureViews() {
    const host = $(".views");
    if (!host) return;
    for (const v of VIEWS) {
      if ($("#" + v + "View")) continue;
      const sec = document.createElement("section");
      sec.id = v + "View";
      sec.className = "view hub-view";
      sec.innerHTML = `<div class="hub-scroll"><div class="hub-page" data-page="${v}"></div></div>`;
      host.appendChild(sec);
    }
  }
  const page = (v) => $(`#${v}View .hub-page`);

  function render(name, opts) {
    const fn = { image: renderImage, video: renderVideo, slides: renderSlides, websites: renderWebsites,
      experts: renderExperts, automations: renderAutomations, projects: renderProjects, library: renderLibrary,
      activity: renderActivity }[name];
    if (fn) fn(opts || {});
  }

  function hero(title, sub, art = "") {
    return `<div class="hub-hero ${art}"><div class="hub-hero-art"><i></i><i></i><i></i></div>
      <h1>${esc(title)}</h1><p>${esc(sub)}</p></div>`;
  }

  // ---- studio pages: a faded collage header and real templates
  const TPL = () => window.OculizTemplates || { IMAGE: [], SLIDES: [], WEBSITES: [] };
  const studioImg = (id) => `assets/studio/${id}.webp`;

  /** The header: slanted panels that fade into the page, then the title. */
  function collage(panels, title, sub) {
    return `<div class="studio-hero"><div class="sh-panels">${panels.map((p) => `<div class="sh-panel">${p}</div>`).join("")}</div>
      <div class="sh-fade"></div><div class="sh-text"><h1>${esc(title)}</h1><p>${esc(sub)}</p></div></div>`;
  }
  const imgPanel = (id) => `<img src="${studioImg(id)}" alt="" loading="lazy" />`;

  /** Put a template's text in a prompt box and select the [bracketed] part to edit. */
  function fillPrompt(ta, text) {
    ta.value = text;
    ta.focus();
    const a = text.indexOf("["), b = text.indexOf("]", a);
    if (a >= 0 && b > a) ta.setSelectionRange(a, b + 1);
    ta.dispatchEvent(new Event("input"));
    ta.closest(".hub-prompt")?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function chipsRow(cats, on) {
    return `<div class="tpl-cats">${["All", ...cats].map((c) => `<button type="button" data-cat="${esc(c)}" class="${c === on ? "on" : ""}">${esc(c)}</button>`).join("")}</div>`;
  }
  function wireCats(el, draw) {
    el.querySelector(".tpl-cats").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-cat]");
      if (!b) return;
      el.querySelectorAll(".tpl-cats button").forEach((x) => x.classList.toggle("on", x === b));
      draw(b.dataset.cat);
    });
  }

  // ---- Image Studio
  function renderImage() {
    const el = page("image");
    if (!S.rendered.image) {
      S.rendered.image = true;
      const T = TPL().IMAGE;
      const cats = [...new Set(T.map((t) => t.cat))];
      el.innerHTML = `${collage(["travel-coast", "poster-movie", "product-splash", "portrait-cinematic", "art-surreal"].map(imgPanel),
        "Image Studio", "Create images that stop the scroll.")}
        <div class="hub-prompt studio-prompt">
          <textarea id="imgPrompt" rows="2" placeholder="Describe the image you want… or start from a template below"></textarea>
          <div class="hub-prompt-row">
            <div class="hub-seg" id="imgCount" role="radiogroup" aria-label="How many">
              ${[1, 2, 4].map((n) => `<button type="button" data-v="${n}" class="${n === 1 ? "on" : ""}">${n}</button>`).join("")}
            </div>
            <span class="hub-cost" id="imgCost">3 credits</span>
            <button type="button" class="hub-go" id="imgGo">${svg("sparkle")}<span>Generate</span></button>
          </div>
        </div>
        <div class="hub-results" id="imgResults"></div>
        <div class="tpl-head"><h3>Templates</h3><span>Tap one, change the highlighted part, generate.</span></div>
        ${chipsRow(cats, "All")}
        <div class="tpl-grid img" id="imgTpl"></div>
        <div class="hub-section-head"><h3>Your images</h3><button type="button" class="hub-link" data-go-lib="image">Open Library</button></div>
        <div class="hub-grid imgs" id="imgHistory"></div>`;
      const draw = (cat) => {
        const list = T.filter((t) => cat === "All" || t.cat === cat);
        $("#imgTpl", el).innerHTML = list.map((t) => `
          <button type="button" class="tpl-img" data-id="${t.id}" title="${esc(t.prompt)}">
            <img src="${studioImg(t.id)}" alt="" loading="lazy" />
            <span class="tpl-try">${svg("sparkle")} Try this look</span>
            <span class="tpl-name">${esc(t.title)}</span></button>`).join("");
      };
      draw("All");
      wireCats(el, draw);
      $("#imgTpl", el).addEventListener("click", (e) => {
        const b = e.target.closest(".tpl-img");
        const t = b && T.find((x) => x.id === b.dataset.id);
        if (t) fillPrompt($("#imgPrompt", el), t.prompt);
      });
      const seg = $("#imgCount", el);
      seg.addEventListener("click", (e) => {
        const b = e.target.closest("button");
        if (!b) return;
        seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
        $("#imgCost", el).textContent = `${3 * +b.dataset.v} credits`;
      });
      $("#imgGo", el).addEventListener("click", generateImages);
      $("#imgPrompt", el).addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); generateImages(); } });
      el.querySelector("[data-go-lib]").addEventListener("click", () => { S.lib.kind = "image"; open("library"); });
    }
    loadImageHistory();
  }
  async function loadImageHistory() {
    try {
      const d = await api("/api/library?kind=image");
      const mine = d.items.filter((e) => e.origin === "image_studio").slice(0, 12);
      $("#imgHistory").innerHTML = mine.length ? mine.map(libCard).join("") : `<div class="hub-empty">Your creations will appear here.</div>`;
      wireCards($("#imgHistory"), mine);
    } catch { /* offline */ }
  }
  async function generateImages() {
    const el = page("image");
    const prompt = $("#imgPrompt", el).value.trim();
    if (prompt.length < 3) { $("#imgPrompt", el).focus(); return; }
    const count = +($("#imgCount .on", el)?.dataset.v || 1);
    const go = $("#imgGo", el);
    go.disabled = true;
    go.classList.add("busy");
    const res = $("#imgResults", el);
    res.innerHTML = `<div class="hub-grid imgs">${Array.from({ length: count }, () => '<div class="hub-skel"><span>Painting…</span></div>').join("")}</div>`;
    try {
      const d = await api("/api/studio/image", { method: "POST", body: { prompt, count } });
      res.innerHTML = `<div class="hub-grid imgs">${d.items.map(libCard).join("")}</div>${d.note ? `<p class="hub-note">${esc(d.note)}</p>` : ""}`;
      wireCards(res, d.items);
      loadImageHistory();
      refreshUsage();
    } catch (e) {
      res.innerHTML = `<div class="hub-error">${esc(e.message)}</div>`;
    } finally {
      go.disabled = false;
      go.classList.remove("busy");
    }
  }

  // ---- Video Studio
  const FORMATS = { reel: "9:16 Reel / Short", wide: "16:9 YouTube", square: "1:1 Feed" };
  function renderVideo() {
    const el = page("video");
    if (!S.rendered.video) {
      S.rendered.video = true;
      const T = TPL().VIDEO || [];
      S.video = { tpl: null };
      el.innerHTML = `${collage(["hero-video-1", "wallpaper-phone", "hero-video-3", "poster-movie", "hero-video-5"].map(imgPanel),
        "Video Studio", "Just type what you imagine, and the video makes itself.")}
        <div class="tpl-chosen" id="vidChosen" hidden></div>
        <div class="hub-prompt studio-prompt">
          <textarea id="vidPrompt" rows="2" placeholder="Describe your video: what it's about, who it's for and the mood… or start from a template below"></textarea>
          <div class="hub-prompt-row">
            <div class="hub-seg" id="vidFormat">${Object.entries(FORMATS).map(([k, v], i) => `<button type="button" data-v="${k}" class="${i === 0 ? "on" : ""}">${esc(v.split(" ")[0])} <small>${esc(v.split(" ").slice(1).join(" "))}</small></button>`).join("")}</div>
            <div class="hub-seg" id="vidLook"><button type="button" data-v="motion" class="on" title="Oculiz animates its own designed art: fast, and uses far fewer credits">Motion design</button><button type="button" data-v="photo" title="An AI picture for every scene">AI photos</button></div>
            <div class="hub-seg" id="vidLen">${[[4, "~15s"], [6, "~25s"], [9, "~40s"]].map(([n, l], i) => `<button type="button" data-v="${n}" class="${i === 1 ? "on" : ""}">${l}</button>`).join("")}</div>
            <label class="hub-toggle"><input type="checkbox" id="vidVoice" checked /><span>Voiceover</span></label>
            <label class="hub-toggle"><input type="checkbox" id="vidCaps" checked /><span>Captions</span></label>
            <span class="hub-cost" id="vidCost"></span>
            <button type="button" class="hub-go" id="vidGo">${svg("sparkle")}<span>Create video</span></button>
          </div>
        </div>
        <div id="vidResult"></div>
        <div class="tpl-head"><h3>Templates</h3><span>Reels, Shorts and YouTube videos, ready to make your own.</span></div>
        ${chipsRow([...new Set(T.map((t) => t.cat))], "All")}
        <div class="tpl-grid vid" id="vidTpl"></div>
        <div class="hub-section-head"><h3>Your videos</h3></div>
        <div class="tpl-grid vid mine" id="vidHistory"></div>`;
      const cost = () => {
        const n = +($("#vidLen .on", el)?.dataset.v || 6);
        const motion = ($("#vidLook .on", el)?.dataset.v || "motion") === "motion";
        $("#vidCost", el).textContent = motion ? "about 2 credits" : `about ${n * 3 + 2} credits`;
      };
      segs(el);
      el.querySelectorAll(".hub-seg").forEach((sg) => sg.addEventListener("click", cost));
      cost();
      const draw = (cat) => {
        $("#vidTpl", el).innerHTML = T.filter((t) => cat === "All" || t.cat === cat).map((t) => `
          <div class="tpl-vid ${t.format}" data-id="${t.id}">
            <div class="tv-frame"><img src="assets/video/${t.id}.webp" alt="" loading="lazy" /><span class="tv-badge">${esc(FORMATS[t.format].split(" ")[0])} · ${t.look === "motion" ? "Motion" : "Photo"}</span>
              <span class="tv-acts"><button type="button" class="tpl-eye" data-preview="${t.id}" title="Preview">${svg("eye")}</button><button type="button" class="tpl-use" data-use="${t.id}">Use</button></span></div>
            <div class="tpl-meta"><b>${esc(t.name)}</b><span>${esc(t.cat)} · ${t.scenes} scenes</span></div></div>`).join("");
      };
      draw("All");
      wireCats(el, draw);
      // Hover a template: its sample plays, muted (one at a time, loaded only on hover).
      $("#vidTpl", el).addEventListener("pointerover", (e) => {
        const card = e.target.closest(".tpl-vid");
        if (!card || card.querySelector("video")) return;
        el.querySelectorAll("#vidTpl video").forEach((v) => v.remove());
        const v = document.createElement("video");
        Object.assign(v, { src: `assets/video/${card.dataset.id}.mp4`, muted: true, loop: true, playsInline: true, autoplay: true });
        v.className = "tv-hover";
        card.querySelector(".tv-frame").insertBefore(v, card.querySelector(".tv-badge"));
        card.addEventListener("pointerleave", () => v.remove(), { once: true });
      });
      const use = (t) => {
        S.video.tpl = t;
        const setSeg = (id, v) => el.querySelectorAll(`#${id} button`).forEach((x) => x.classList.toggle("on", x.dataset.v === String(v)));
        setSeg("vidFormat", t.format);
        setSeg("vidLen", t.scenes <= 4 ? 4 : t.scenes >= 8 ? 9 : 6);
        setSeg("vidLook", t.look || "motion");
        cost();
        const chip = $("#vidChosen", el);
        chip.hidden = false;
        chip.innerHTML = `${svg("sparkle")}Made like “${esc(t.name)}”<button type="button" aria-label="Remove template">${svg("x")}</button>`;
        chip.querySelector("button").addEventListener("click", () => { S.video.tpl = null; chip.hidden = true; });
        fillPrompt($("#vidPrompt", el), t.sample);
      };
      $("#vidTpl", el).addEventListener("click", (e) => {
        const u = e.target.closest("[data-use]"), pv = e.target.closest("[data-preview]"), card = e.target.closest(".tpl-vid");
        const t = T.find((x) => x.id === (u?.dataset.use || pv?.dataset.preview || card?.dataset.id));
        if (!t) return;
        if (pv) previewVideo(t, use); else use(t);
      });
      $("#vidGo", el).addEventListener("click", makeVideo);
    }
    loadVideos();
  }

  function previewVideo(t, onUse) {
    modal(`<div class="hub-modal-head"><div><h3>${esc(t.name)}</h3><p>${esc(FORMATS[t.format])} · ${t.look === "motion" ? "motion design" : "AI photos"} · voiceover and animated captions</p></div>
        <button type="button" class="hub-icon" data-close>${svg("x")}</button></div>
      <div class="vprev ${t.format}"><div class="vprev-player"><video src="assets/video/${t.id}.mp4" poster="assets/video/${t.id}.webp" controls autoplay playsinline></video></div>
        <div><p class="vprev-note">A sample made in Oculiz. Yours follows the same structure, written for your topic:</p>
        <ol class="vprev-scenes">${t.outline.map((o, i) => `<li><span>${i + 1}</span>${esc(o)}</li>`).join("")}</ol></div></div>
      <div class="tpl-nav"><span style="flex:1">${t.look === "motion" ? "Motion design: Oculiz animates its own art in your colours." : "Each scene gets its own AI picture, animated."}</span><button type="button" class="hub-go" id="tplUse"><span>Use template</span></button></div>`,
    (m, close) => {
      $("#tplUse", m).addEventListener("click", () => { close(); onUse(t); });
    }, "vid-modal");
  }

  async function makeVideo() {
    const el = page("video");
    const prompt = $("#vidPrompt", el).value.trim();
    if (prompt.length < 5) { $("#vidPrompt", el).focus(); return; }
    const go = $("#vidGo", el);
    go.disabled = true;
    const out = $("#vidResult", el);
    const stop = progress(out, ["Writing the script…", "Planning the scenes…", "Painting each scene…", "Recording the voiceover…", "Animating and adding captions…", "Rendering your video…", "Almost there…"]);
    const t = S.video.tpl;
    try {
      const d = await api("/api/studio/video", { method: "POST", body: {
        prompt, format: $("#vidFormat .on", el).dataset.v, scenes: +$("#vidLen .on", el).dataset.v,
        voice: $("#vidVoice", el).checked, captions: $("#vidCaps", el).checked,
        style: t ? t.style : "", caption_style: "kinetic", look: $("#vidLook .on", el).dataset.v,
        palette: t ? t.palette : null, arts: t ? t.arts || null : null } });
      stop();
      const fmt = $("#vidFormat .on", el).dataset.v;
      out.innerHTML = `<div class="vid-result ${fmt}">
        <video data-oculiz-src="${fileUrl(d.item.id)}" controls autoplay playsinline></video>
        <div class="vid-side"><h3>${esc(d.script.title || "Your video")}</h3>
          <ol>${(d.script.scenes || []).map((sc) => `<li><b>${esc(sc.caption || "")}</b><span>${esc(sc.narration || "")}</span></li>`).join("")}</ol>
          <div class="deck-actions"><button type="button" class="hub-go" data-open="${d.item.id}">${svg("open")}<span>Open</span></button>
            <button type="button" class="hub-ghost" data-reveal="${d.item.id}">${svg("folder")}<span>Show in folder</span></button></div>
          <p class="hub-note">Script by ${esc(toolName(d.tool, d.model))} · saved to your Library</p></div></div>`;
      wireActions(out);
      out.scrollIntoView({ behavior: "smooth", block: "nearest" });
      loadVideos();
      refreshUsage();
    } catch (e) {
      stop();
      out.innerHTML = `<div class="hub-error">${esc(e.message)}</div>`;
    } finally { go.disabled = false; }
  }
  async function loadVideos() {
    try {
      const d = await api("/api/library?kind=generated");
      const items = d.items.filter((e) => e.origin === "video_studio").slice(0, 12);
      const host = $("#vidHistory");
      host.innerHTML = items.length ? items.map((e) => `
        <div class="tpl-vid mine" data-id="${e.id}"><div class="tv-frame"><video data-oculiz-src="${fileUrl(e.id)}#t=1" preload="metadata" muted></video>
          <span class="tv-acts"><button type="button" class="tpl-use" data-open="${e.id}">Open</button></span></div>
          <div class="tpl-meta"><b>${esc(e.name.replace(/\.mp4$/, ""))}</b><span>${esc(fmtWhen(e.created))}</span></div></div>`).join("")
        : `<div class="hub-empty">Your videos will appear here.</div>`;
      wireActions(host);
    } catch { /* offline */ }
  }

  // ---- Slides
  const SV = () => window.OculizSlideView;
  const DECKS = () => window.OculizDecks || {};
  /** One slide of a template's sample deck, drawn in its theme. */
  function slideOf(t, i = 0) {
    const deck = SV().slides(DECKS()[t.id] || { title: t.name, subtitle: t.cat });
    const k = Math.min(i, deck.length - 1);
    return `<div class="sv-host">${SV().render(deck[k], t, k ? k + 1 : 0)}</div>`;
  }
  /** The slide in a sample deck with this layout (for the hero collage). */
  const slideIdx = (t, lay) => Math.max(0, SV().slides(DECKS()[t.id] || {}).findIndex((x) => x.l === lay));

  function renderSlides() {
    const el = page("slides");
    if (!S.rendered.slides) {
      S.rendered.slides = true;
      const T = TPL().SLIDES;
      S.slideTheme = null;
      const hero = [[T[7], "chart"], [T[0], "stats"], [T[2], "cover"], [T[1], "chart"], [T[3], "timeline"]].filter(([t]) => t);
      el.innerHTML = `${collage(hero.map(([t, lay]) => slideOf(t, slideIdx(t, lay))),
        "What presentation do you need?", "Describe it in a sentence. Oculiz writes the slides and designs the deck.")}
        <div class="tpl-chosen" id="sldChosen" hidden></div>
        <div class="hub-prompt studio-prompt">
          <textarea id="sldPrompt" rows="2" placeholder="Topic, audience and what it should cover… or pick a template below"></textarea>
          <div class="hub-prompt-row">
            <div class="hub-seg" id="sldCount">${[6, 10, 14].map((n) => `<button type="button" data-v="${n}" class="${n === 10 ? "on" : ""}">${n} slides</button>`).join("")}</div>
            <span class="hub-cost">15 credits</span>
            <button type="button" class="hub-go" id="sldGo">${svg("sparkle")}<span>Create deck</span></button>
          </div>
        </div>
        <div id="sldResult"></div>
        <div class="tpl-head"><h3>Templates</h3><label class="hub-search">${svg("search")}<input id="sldQ" placeholder="Search…" /></label></div>
        ${chipsRow([...new Set(T.map((t) => t.cat))], "All")}
        <div class="tpl-grid deck" id="sldTpl"></div>
        <div class="hub-section-head"><h3>Your decks</h3></div>
        <div class="hub-list" id="sldHistory"></div>`;
      let cat = "All";
      const draw = (c) => {
        if (c) cat = c;
        const q = ($("#sldQ", el).value || "").toLowerCase();
        const list = T.filter((t) => (cat === "All" || t.cat === cat) && (!q || (t.name + " " + t.cat + " " + t.desc).toLowerCase().includes(q)));
        $("#sldTpl", el).innerHTML = list.length ? list.map((t) => `
          <div class="tpl-deck" data-id="${t.id}">
            <div class="tpl-frame">${slideOf(t, 0)}</div>
            <div class="tpl-meta"><b>${esc(t.name)}</b><span>${esc(t.cat)} · ${SV().slides(DECKS()[t.id] || {}).length} slides</span>
              <button type="button" class="tpl-eye" data-preview="${t.id}" title="Preview">${svg("eye")}</button>
              <button type="button" class="tpl-use" data-use="${t.id}">Use</button></div></div>`).join("")
          : `<div class="hub-empty">No templates match.</div>`;
      };
      draw("All");
      wireCats(el, draw);
      $("#sldQ", el).addEventListener("input", () => draw());
      const use = (t) => {
        S.slideTheme = t;
        const chip = $("#sldChosen", el);
        chip.hidden = false;
        chip.innerHTML = `<span class="tpl-swatch" style="background:linear-gradient(90deg,${t.bg} 0 50%,${t.accent} 50%)"></span>Designed with ${esc(t.name)}<button type="button" aria-label="Remove theme">${svg("x")}</button>`;
        chip.querySelector("button").addEventListener("click", () => { S.slideTheme = null; chip.hidden = true; });
        fillPrompt($("#sldPrompt", el), t.sample);
      };
      $("#sldTpl", el).addEventListener("click", (e) => {
        const u = e.target.closest("[data-use]"), pv = e.target.closest("[data-preview]");
        const card = e.target.closest(".tpl-deck");
        const t = T.find((x) => x.id === (u?.dataset.use || pv?.dataset.preview || card?.dataset.id));
        if (!t) return;
        if (u) use(t); else previewDeck(t, use);
      });
      segs(el);
      $("#sldGo", el).addEventListener("click", makeDeck);
    }
    loadHistory("slides", "#sldHistory");
  }

  /** Full-size deck viewer: big slide, thumbnails, arrow keys. */
  function deckViewer({ title, sub, deck, theme, action }) {
    const list = SV().slides(deck);
    const draw = (i) => `<div class="sv-host">${SV().render(list[i], theme, i ? i + 1 : 0)}</div>`;
    let i = 0;
    modal(`<div class="hub-modal-head"><div><h3>${esc(title)}</h3><p>${esc(sub || "")}</p></div>
        <button type="button" class="hub-icon" data-close>${svg("x")}</button></div>
      <div class="dk-main"><div class="dk-stage" id="dkStage">${draw(0)}</div>
        <div class="dk-thumbs" id="dkThumbs">${list.map((_, k) => `<button type="button" data-k="${k}" class="${k ? "" : "on"}" aria-label="Slide ${k + 1}">${draw(k)}</button>`).join("")}</div></div>
      <div class="tpl-nav"><button type="button" data-d="-1" aria-label="Previous slide">‹</button><span id="tplN">1 / ${list.length}</span><button type="button" data-d="1" aria-label="Next slide">›</button>
        <span style="flex:1"></span>${action ? `<button type="button" class="hub-go" id="dkAct"><span>${esc(action.label)}</span></button>` : ""}</div>`,
    (m, close) => {
      const go = (k) => {
        i = (k + list.length) % list.length;
        $("#dkStage", m).innerHTML = draw(i);
        $("#tplN", m).textContent = `${i + 1} / ${list.length}`;
        m.querySelectorAll("#dkThumbs button").forEach((b) => b.classList.toggle("on", +b.dataset.k === i));
        m.querySelector(`#dkThumbs button[data-k="${i}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
      };
      m.querySelectorAll("[data-d]").forEach((b) => b.addEventListener("click", () => go(i + +b.dataset.d)));
      $("#dkThumbs", m).addEventListener("click", (e) => { const b = e.target.closest("button[data-k]"); if (b) go(+b.dataset.k); });
      const onKey = (e) => {
        if (!m.isConnected) { document.removeEventListener("keydown", onKey); return; }
        if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); go(i + 1); }
        else if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); go(i - 1); }
      };
      document.addEventListener("keydown", onKey);
      if (action) $("#dkAct", m).addEventListener("click", () => { close(); action.run(); });
    }, "dk-modal");
  }
  function previewDeck(t, onUse) {
    deckViewer({ title: `${t.name} · ${t.cat}`, sub: t.desc + " Every deck gets charts, stats, timelines and tables like these, written for your topic.",
      deck: DECKS()[t.id] || { title: t.name, subtitle: t.cat }, theme: t, action: { label: "Use template", run: () => onUse(t) } });
  }

  function segs(el) {
    el.querySelectorAll(".hub-seg").forEach((seg) => seg.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (b) seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    }));
  }
  function progress(target, steps) {
    let i = 0;
    target.innerHTML = `<div class="hub-progress"><div class="hub-orbit"><i></i></div><span>${esc(steps[0])}</span></div>`;
    const span = target.querySelector("span");
    const t = setInterval(() => { i = Math.min(i + 1, steps.length - 1); span.textContent = steps[i]; }, 5200);
    return () => clearInterval(t);
  }
  async function makeDeck() {
    const el = page("slides");
    const prompt = $("#sldPrompt", el).value.trim();
    if (prompt.length < 5) { $("#sldPrompt", el).focus(); return; }
    const go = $("#sldGo", el);
    go.disabled = true;
    const out = $("#sldResult", el);
    const stop = progress(out, ["Shaping the story…", "Writing your slides…", "Choosing the words that land…", "Designing the deck…", "Almost there…"]);
    try {
      const theme = S.slideTheme || null;
      const d = await api("/api/studio/slides", { method: "POST", body: { prompt, slides: +$("#sldCount .on", el).dataset.v, theme } });
      stop();
      const deck = d.deck || {};
      out.innerHTML = `<div class="deck-result">
        <div class="deck-head"><div><h3>${esc(deck.title || "Your deck")}</h3><p>${esc(deck.subtitle || "")}</p></div>
          <div class="deck-actions"><button type="button" class="hub-go" data-open="${d.item.id}">${svg("open")}<span>Open in PowerPoint</span></button>
          <button type="button" class="hub-ghost" data-reveal="${d.item.id}">${svg("folder")}<span>Show in folder</span></button></div></div>
        <div class="deck-strip sv-strip">${SV().slides(deck).map((sl, i) => `<button type="button" data-k="${i}" aria-label="View slide ${i + 1}"><div class="sv-host">${SV().render(sl, theme, i ? i + 1 : 0)}</div></button>`).join("")}</div>
        <p class="hub-note">Made with ${esc(toolName(d.tool, d.model))} · saved to your Library</p></div>`;
      wireActions(out);
      out.querySelector(".sv-strip").addEventListener("click", (e) => {
        if (!e.target.closest("button[data-k]")) return;
        deckViewer({ title: deck.title || "Your deck", sub: deck.subtitle, deck, theme,
          action: { label: "Open in PowerPoint", run: () => out.querySelector("[data-open]")?.click() } });
      });
      out.scrollIntoView({ behavior: "smooth", block: "nearest" });
      loadHistory("slides", "#sldHistory");
      refreshUsage();
    } catch (e) {
      stop();
      out.innerHTML = `<div class="hub-error">${esc(e.message)}</div>`;
    } finally { go.disabled = false; }
  }

  // ---- Websites
  const serifish = (f) => /baskerville|garamond|fraunces|playfair|lora|cormorant|vibes|serif/i.test(f);
  /** A mini website in a style. */
  function siteMock(w) {
    const [bg, fg, acc, alt] = w.palette;
    const head = serifish(w.fonts) ? "Georgia, serif" : "'Segoe UI', sans-serif";
    return `<div class="wmock" style="background:${bg};color:${fg}">
      <div class="wm-nav"><i style="background:${acc}"></i><span></span><span></span><span></span><em style="background:${fg}"></em></div>
      <b style="font-family:${head}">${esc(w.name)}<span style="color:${acc}">.</span></b>
      <p>${esc(w.vibe)}</p>
      <div class="wm-btns"><em style="background:${acc}"></em><em style="border-color:${fg}"></em></div>
      <div class="wm-cards"><i style="background:${alt}"></i><i style="background:${acc}"></i><i style="background:${alt}"></i></div></div>`;
  }

  const SITE_PAGES = (offer) => [["home", "Home"], ["offer", offer || "Services"], ["about", "About"], ["contact", "Contact"]];
  const OFFER = { tempo: "Services", voltage: "Services", ashford: "Practice areas", ember: "Menu", stillwell: "Treatments",
    northwind: "Features", folio: "Work", jubilee: "Celebrations", summit: "Programmes", haven: "Services" };
  /** A template's thumbnail: a real screenshot, or the drawn mock if it's missing. */
  const siteThumb = (t) => `<img class="site-shot" src="assets/sites/thumb-${t.id}.webp" alt="" loading="lazy" data-mock="${esc(siteMock(t))}" />`;

  // A thumbnail that didn't load becomes its drawn mock (T7: a listener, not an inline onerror).
  document.addEventListener("error", (e) => {
    const t = e.target;
    if (t && t.matches && t.matches("img.site-shot") && t.dataset.mock) {
      t.replaceWith(document.createRange().createContextualFragment(t.dataset.mock));
    }
  }, true);

  /** A website in a browser frame with page tabs and desktop/phone views. */
  function siteFrame(src, offer, opts = {}) {
    return `<div class="sf ${opts.cls || ""}">
      <div class="sf-bar"><span class="dots"><i></i><i></i><i></i></span>
        <div class="sf-tabs">${SITE_PAGES(offer).map(([k, l], i) => `<button type="button" data-pg="${k}" class="${i ? "" : "on"}">${esc(l)}</button>`).join("")}</div>
        <div class="hub-seg sf-dev"><button type="button" data-dev="desk" class="on" title="Desktop">${svg("monitor")}</button><button type="button" data-dev="phone" title="Phone">${svg("phone")}</button></div>
        ${opts.actions || ""}</div>
      <div class="sf-stage"><iframe sandbox="allow-scripts allow-forms" title="Website preview"></iframe></div></div>`;
  }
  // F39: the frame opens with a one-time ticket (never the launch token); the
  // page tabs only change the URL's #fragment, which doesn't load it again.
  function wireSiteFrame(root, path) {
    const f = root.querySelector(".sf iframe");
    let url = "";
    oculizTicketUrl(path).then((u) => { url = u; f.src = u; }).catch(() => {});
    root.querySelector(".sf-tabs").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-pg]");
      if (!b || !url) return;
      root.querySelectorAll(".sf-tabs button").forEach((x) => x.classList.toggle("on", x === b));
      f.src = `${url}#/${b.dataset.pg}`;
    });
    root.querySelector(".sf-dev").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-dev]");
      if (!b) return;
      root.querySelectorAll(".sf-dev button").forEach((x) => x.classList.toggle("on", x === b));
      root.querySelector(".sf").classList.toggle("phone", b.dataset.dev === "phone");
    });
  }

  function renderWebsites() {
    const el = page("websites");
    if (!S.rendered.websites) {
      S.rendered.websites = true;
      const T = TPL().WEBSITES;
      S.siteStyle = null;
      el.innerHTML = `${collage([T[5], T[0], T[3], T[8], T[2]].filter(Boolean).map(siteThumb), "Turn an idea into a website", "Describe it. Oculiz writes it, shoots the pictures and builds a complete multi-page site.")}
        <div class="tpl-chosen" id="webChosen" hidden></div>
        <div class="hub-prompt studio-prompt">
          <textarea id="webPrompt" rows="2" placeholder="Describe the website you want: who it's for, what you offer and what visitors should do… or pick a template below"></textarea>
          <div class="hub-prompt-row"><label class="hub-toggle"><input type="checkbox" id="webPics" checked /><span>AI photos</span></label>
            <span class="hub-cost" id="webCost">about 30 credits · 1-2 minutes</span>
            <button type="button" class="hub-go" id="webGo">${svg("sparkle")}<span>Build website</span></button></div>
        </div>
        <div id="webResult"></div>
        <div class="tpl-head"><div class="hub-tabs" id="webTabs"><button type="button" class="on" data-t="tpl">Templates</button><button type="button" data-t="mine">My sites</button></div>
          <label class="hub-search">${svg("search")}<input id="webQ" placeholder="Search…" /></label></div>
        <div class="tpl-grid site" id="webTpl"></div>
        <div class="hub-list" id="webHistory" hidden></div>`;
      $("#webPics", el).addEventListener("change", (e) => { $("#webCost", el).textContent = e.target.checked ? "about 30 credits · 1-2 minutes" : "about 10 credits · under a minute"; });
      const draw = () => {
        const q = ($("#webQ", el).value || "").toLowerCase();
        const list = T.filter((t) => !q || (t.name + " " + t.kind + " " + t.vibe).toLowerCase().includes(q));
        $("#webTpl", el).innerHTML = list.length ? list.map((t) => `
          <div class="tpl-site" data-id="${t.id}">
            <div class="tpl-frame">${siteThumb(t)}
              <span class="tv-acts"><button type="button" class="tpl-eye" data-preview="${t.id}" title="Preview">${svg("eye")}</button><button type="button" class="tpl-use" data-use="${t.id}">Use</button></span></div>
            <div class="tpl-meta"><b>${esc(t.name)}</b><span>${esc(t.kind)} · 4 pages</span></div>
            <div class="tpl-foot"><span>${esc(t.vibe)}</span><span class="dots">${t.palette.map((c) => `<i style="background:${c}"></i>`).join("")}</span></div></div>`).join("")
          : `<div class="hub-empty">No templates match.</div>`;
      };
      draw();
      $("#webQ", el).addEventListener("input", draw);
      $("#webTabs", el).addEventListener("click", (e) => {
        const b = e.target.closest("button[data-t]");
        if (!b) return;
        el.querySelectorAll("#webTabs button").forEach((x) => x.classList.toggle("on", x === b));
        const mine = b.dataset.t === "mine";
        $("#webTpl", el).hidden = mine;
        $("#webHistory", el).hidden = !mine;
        el.querySelector("#webQ").closest(".hub-search").hidden = mine;
      });
      const use = (t) => {
        S.siteStyle = t;
        const chip = $("#webChosen", el);
        chip.hidden = false;
        chip.innerHTML = `<span class="dots">${t.palette.slice(0, 3).map((c) => `<i style="background:${c}"></i>`).join("")}</span>Designed like ${esc(t.name)}<button type="button" aria-label="Remove style">${svg("x")}</button>`;
        chip.querySelector("button").addEventListener("click", () => { S.siteStyle = null; chip.hidden = true; });
        fillPrompt($("#webPrompt", el), t.sample);
      };
      $("#webTpl", el).addEventListener("click", (e) => {
        const card = e.target.closest(".tpl-site");
        const t = card && T.find((x) => x.id === card.dataset.id);
        if (!t) return;
        if (e.target.closest("[data-use]")) use(t); else previewSite(t, use);
      });
      $("#webGo", el).addEventListener("click", buildSite);
    }
    loadHistory("websites", "#webHistory");
  }

  function previewSite(t, onUse) {
    const src = `/api/studio/site-preview/${encodeURIComponent(t.id)}`;
    modal(`<div class="hub-modal-head"><div><h3>${esc(t.name)} · ${esc(t.kind)}</h3><p>${esc(t.vibe)}. Four pages, scroll animations, photos and a mobile layout. Yours gets your words and your own AI photos.</p></div>
        <button type="button" class="hub-icon" data-close>${svg("x")}</button></div>
      ${siteFrame(src, OFFER[t.id], { actions: `<button type="button" class="hub-go" id="siteUse"><span>Use template</span></button>` })}`,
    (m, close) => {
      wireSiteFrame(m, src);
      $("#siteUse", m).addEventListener("click", () => { close(); onUse(t); });
    }, "site-modal");
  }

  async function buildSite() {
    const el = page("websites");
    const prompt = $("#webPrompt", el).value.trim();
    if (prompt.length < 5) { $("#webPrompt", el).focus(); return; }
    const go = $("#webGo", el);
    go.disabled = true;
    const out = $("#webResult", el);
    const pics = $("#webPics", el).checked;
    const stop = progress(out, ["Planning the pages…", "Writing your copy…", ...(pics ? ["Shooting the hero photo…", "Taking the gallery pictures…"] : []), "Designing every section…", "Adding motion and the mobile layout…", "Nearly ready…"]);
    try {
      const d = await api("/api/studio/website", { method: "POST", body: { prompt, images: pics, style: S.siteStyle ? { id: S.siteStyle.id, name: S.siteStyle.name } : null } });
      stop();
      showSite(out, d.item, d.tool, d.model, d);
      loadHistory("websites", "#webHistory");
      refreshUsage();
    } catch (e) {
      stop();
      out.innerHTML = `<div class="hub-error">${esc(e.message)}</div>`;
    } finally { go.disabled = false; }
  }
  function showSite(out, item, tool, model, info = {}) {
    const src = fileUrl(item.id);
    const T = TPL().WEBSITES;
    const style = T.find((x) => x.id === info.style);
    out.innerHTML = `<div class="site-result">
      ${siteFrame(src, (info.pages || [])[1], { cls: "big", actions: `<button type="button" class="hub-go" data-open="${item.id}">${svg("open")}<span>Open in browser</span></button>
        <button type="button" class="hub-icon" data-reveal="${item.id}" title="Show in folder">${svg("folder")}</button>` })}
      <p class="hub-note">${esc(info.brand || item.name)}${style ? ` · ${esc(style.name)} style` : ""}${info.pictures ? ` · ${info.pictures} AI photos` : ""}${tool ? ` · written by ${esc(toolName(tool, model))}` : ""} · saved to your Library${info.note ? ` · ${esc(info.note)}` : ""}</p></div>`;
    wireActions(out);
    wireSiteFrame(out, src);
    out.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  async function loadHistory(origin, sel) {
    try {
      const d = await api("/api/library?kind=generated");
      const items = d.items.filter((e) => e.origin === origin).slice(0, 10);
      const host = $(sel);
      host.innerHTML = items.length ? items.map((e) => `
        <div class="hub-row" data-id="${e.id}">${svg(origin === "slides" ? "grid" : "globe", "kind")}
          <div class="meta"><b>${esc(e.name)}</b><span>${esc(e.prompt || "")}</span></div>
          <span class="when">${fmtWhen(e.created)}</span>
          ${origin === "websites" ? `<button type="button" class="hub-icon" data-preview="${e.id}" title="Preview">${svg("eye")}</button>` : ""}
          <button type="button" class="hub-icon" data-open="${e.id}" title="Open">${svg("open")}</button>
          <button type="button" class="hub-icon" data-reveal="${e.id}" title="Show in folder">${svg("folder")}</button></div>`).join("")
        : `<div class="hub-empty">Nothing yet. Your ${origin === "slides" ? "decks" : "sites"} will appear here.</div>`;
      wireActions(host);
      host.querySelectorAll("[data-preview]").forEach((b) => b.addEventListener("click", () => {
        const it = items.find((x) => x.id === b.dataset.preview);
        showSite($("#webResult"), it, null, null, {});
      }));
    } catch { /* offline */ }
  }

  // ---- Experts
  // Each expert has its own colour: a glossy gradient icon and a matching glow.
  const EXPERT_HUES = {
    writer: ["#FF8A65", "#FF4F8B"], coder: ["#7C83FF", "#4F46E5"], research: ["#2DD4BF", "#0EA5E9"],
    marketing: ["#FFB547", "#FF6A3D"], startup: ["#C084FC", "#7C3AED"], data: ["#60A5FA", "#2563EB"],
    tutor: ["#4ADE80", "#10B981"], career: ["#FCD34D", "#F59E0B"], designer: ["#F472B6", "#DB2777"],
    language: ["#38BDF8", "#6366F1"], planner: ["#A3E635", "#14B8A6"], wellness: ["#FB7185", "#E11D48"],
    accountant: ["#34D399", "#059669"], office: ["#5EA8FF", "#3B5BDB"],
  };
  const EXPERT_FALLBACK = [["#2DD4BF", "#0EA5E9"], ["#FF8A65", "#FF4F8B"], ["#C084FC", "#7C3AED"], ["#FFB547", "#FF6A3D"]];
  const artUrl = (style, pal, w, h, seed) => (`/api/studio/art?style=${style}&p=${pal.map((c) => c.replace("#", "")).join("-")}&w=${w}&h=${h}&seed=${seed}`);

  // Experts + the skills the user taught them. A skill is a task Oculiz
  // watched them do once (with the companion); it's filed under an Expert,
  // the Expert knows it in chat, and the companion can replay it.
  const fmtDur = (s) => {
    s = Math.round(s || 0);
    if (s < 60) return `${s}s`;
    const m = Math.round(s / 60);
    return m < 60 ? `${m}m` : m % 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m / 60}h`;
  };
  const KIND_WORD = { button: "Button", splitbutton: "Button", edit: "Text box", menuitem: "Menu", tab: "Tab", checkbox: "Checkbox",
    combobox: "Dropdown", link: "Link", listitem: "List item", treeitem: "Item", radio: "Option", header: "Header", dataitem: "Item", slider: "Slider" };
  const expertName = (id) => (S.expertList || []).find((x) => x.id === id)?.name || id;
  async function renderExperts(opts = {}) {
    const el = page("experts");
    if (!S.rendered.experts) {
      S.rendered.experts = true;
      const panels = [
        ["orbs", ["#1A1033", "#FF4F8B", "#7C83FF", "#F6F0FB"], 4], ["ribbons", ["#0B1220", "#2DD4BF", "#FFB547", "#F2F5FA"], 6],
        ["rings", ["#0B1020", "#7C3AED", "#38BDF8", "#F2F5FA"], 3], ["orbs", ["#2A1206", "#FFB547", "#10B981", "#FFF6E5"], 9],
        ["mesh", ["#140B22", "#F472B6", "#60A5FA", "#F6F0FB"], 5],
      ].map(([st, pal, seed]) => `<img src="${artUrl(st, pal, 640, 520, seed)}" alt="" loading="lazy" />`);
      el.innerHTML = `${collage(panels, "Experts", "Specialists for the work you do. Chat with one, or teach it your own way of doing things.")}
        <section class="skills-band" id="skBand">
          <div class="sk-head">
            <div class="sk-title"><h2>${svg("teach")} Your skills</h2>
              <p>Do a task once while Oculiz watches. It learns each step, files it under the right Expert, and walks you through it next time, or does it for you.</p></div>
            <div class="sk-actions"><span class="sk-saved" id="skSaved" hidden></span>
              <button type="button" class="hub-go" id="skTeach">${svg("teach")}<span>Teach a skill</span></button></div>
          </div>
          <div id="skList" class="sk-list"><div class="sk-skel"></div><div class="sk-skel"></div></div>
          <div class="sk-learn" id="skLearn"></div>
        </section>
        <div class="ex-sec"><h2>All Experts</h2><span id="exPlan" class="ex-plan"></span></div>
        <div class="hub-grid experts" id="expGrid"></div>`;
      $("#skTeach", el).addEventListener("click", teachSkill);
      $("#expGrid", el).addEventListener("click", (e) => {
        const c = e.target.closest(".expert-card");
        if (!c) return;
        startWith({ expert_id: c.dataset.id, expert_name: c.dataset.name });
      });
      $("#skList", el).addEventListener("click", (e) => {
        const b = e.target.closest("[data-sk]");
        if (!b) return;
        e.stopPropagation();
        const id = b.closest(".skill-card")?.dataset.id;
        if (!id) return;
        if (b.dataset.sk === "run") runSkill(id, false);
        else if (b.dataset.sk === "auto") runSkill(id, true);
        else openSkill(id);
      });
    }
    await Promise.all([drawExpertGrid(el), drawSkills(el)]);
    if (opts.skill) openSkill(opts.skill);
  }
  async function drawExpertGrid(el) {
    try {
      const d = await api("/api/experts");
      S.expertList = d.items;
      S.skillPlans = d.plans || {};
      drawPlanLine();
      $("#expGrid", el).innerHTML = d.items.map((x, i) => {
        const [c1, c2] = EXPERT_HUES[x.id] || EXPERT_FALLBACK[i % EXPERT_FALLBACK.length];
        return `
        <button type="button" class="expert-card" data-id="${x.id}" data-name="${esc(x.name)}" style="--c1:${c1};--c2:${c2}">
          <span class="ex-ico">${svg(x.icon)}</span><span class="tag">${esc(x.tag)}</span>
          <b>${esc(x.name)}</b><span class="desc">${esc(x.desc)}</span>
          <span class="cta">${svg("chat")} Start chatting${x.skills ? `<em class="ex-sk">${x.skills} skill${x.skills === 1 ? "" : "s"}</em>` : ""}</span></button>`;
      }).join("");
    } catch (e) { $("#expGrid", el).innerHTML = `<div class="hub-error">${esc(e.message)}</div>`; }
  }
  function drawPlanLine() {
    const host = $("#exPlan");
    if (!host || !S.skillPlans || !S.usage) return; // until the plan is known, say nothing rather than guess
    const plan = S.usage.plan === "max" || S.usage.plan === "pro" ? S.usage.plan : "free";
    const pl = S.skillPlans[plan];
    if (pl) host.innerHTML = `${svg(plan === "free" ? "sparkle" : "crown")} ${esc(planLabel(plan))}: ${esc(pl.label)}`;
  }
  async function drawSkills(el) {
    el = el || page("experts");
    const list = $("#skList", el);
    if (!list) return;
    let d;
    try { d = await api("/api/skills"); } catch (e) { list.innerHTML = `<div class="hub-error">${esc(e.message)}</div>`; return; }
    S.skills = d.items;
    if (!S.expertList) S.expertList = d.experts;
    const saved = $("#skSaved", el);
    if (d.saved && d.saved.month_s > 0) {
      saved.hidden = false;
      saved.innerHTML = `${svg("clock")} Saved you <b>${fmtDur(d.saved.month_s)}</b> this month`;
      saved.title = `${fmtDur(d.saved.week_s)} this week · ${fmtDur(d.saved.total_s)} in all`;
    } else saved.hidden = true;
    list.innerHTML = d.items.length ? d.items.map((s) => {
      const [c1, c2] = EXPERT_HUES[s.expert] || EXPERT_FALLBACK[0];
      const icon = (S.expertList || []).find((x) => x.id === s.expert)?.icon || "sparkle";
      const meta = [expertName(s.expert), s.app_name, `${s.steps.length} step${s.steps.length === 1 ? "" : "s"}`,
        s.runs ? `run ${s.runs}×` : "not run yet", s.saved_s ? `saved ${fmtDur(s.saved_s)}` : ""].filter(Boolean);
      return `<div class="skill-card" data-id="${s.id}" style="--c1:${c1};--c2:${c2}" tabindex="0" role="button" aria-label="${esc(s.title)}">
        <span class="sk-ico">${svg(icon)}</span>
        <div class="sk-main"><b>${esc(s.title)}</b><span class="sk-meta">${meta.map(esc).join(" · ")}</span></div>
        <div class="sk-btns">
          <button type="button" class="sk-btn" data-sk="run" title="The companion points at each step; you click">${svg("play")}<span>Run with me</span></button>
          <button type="button" class="sk-btn auto" data-sk="auto" title="The companion clicks through for you (Esc stops it)">${svg("bolt")}<span>Do it for me</span></button>
          <button type="button" class="sk-btn icon" data-sk="open" title="Steps, name and Expert">${svg("dots")}</button>
        </div></div>`;
    }).join("") : `<div class="sk-empty">
        <div class="sk-how"><span><i>1</i>Click <b>Teach a skill</b> (or tell the companion “watch me”)</span>
          <span><i>2</i>Do the task once in any app: Excel, Tally, VS Code, a website</span>
          <span><i>3</i>Press <b>Done</b>. Oculiz names it and files it under an Expert</span></div>
        <p>Next time, say “run my invoice skill” or press Run here, and the companion walks you through it, step by step.</p></div>`;
    list.querySelectorAll(".skill-card").forEach((c) => c.addEventListener("keydown", (e) => { if (e.key === "Enter") openSkill(c.dataset.id); }));
    list.querySelectorAll(".skill-card").forEach((c) => c.addEventListener("click", (e) => { if (!e.target.closest("[data-sk]")) openSkill(c.dataset.id); }));
    drawLearn(el, d.learn_from_work);
  }
  async function drawLearn(el, enabled) {
    const box = $("#skLearn", el);
    if (!box) return;
    let ins = null;
    if (enabled) { try { ins = await api("/api/skills/insights"); } catch { ins = null; } }
    const apps = (ins && ins.apps) || [];
    const max = Math.max(1, ...apps.map((a) => a.s));
    box.innerHTML = `<div class="skl-row">
        <div class="skl-txt"><b>${svg("eye")} Learn from my work</b>
          <span>Oculiz notes which apps you spend time in (never what's in them, never keystrokes, never banking or password apps) and suggests skills worth teaching. Kept on this computer.</span></div>
        <label class="hub-switch"><input type="checkbox" id="skLearnOn" ${enabled ? "checked" : ""} /><span></span></label></div>
      ${enabled ? (apps.length ? `<div class="skl-grid">
          <div class="skl-apps">${apps.slice(0, 6).map((a) => `<div class="skl-app"><span class="n">${esc(a.label)}</span>
            <span class="bar"><i style="width:${Math.max(4, (a.s / max) * 100).toFixed(0)}%;--c1:${(EXPERT_HUES[a.expert] || EXPERT_FALLBACK[0])[0]};--c2:${(EXPERT_HUES[a.expert] || EXPERT_FALLBACK[0])[1]}"></i></span>
            <span class="t">${fmtDur(a.s)}</span></div>`).join("")}</div>
          <div class="skl-ideas">${(ins.suggestions || []).length ? ins.suggestions.map((s) => `<div class="skl-idea">
              <div><b>${esc(s.title)}</b><span>${esc(expertName(s.expert))} · ${esc(s.why)}</span></div>
              <button type="button" class="hub-ghost sm" data-teach="${esc(s.title)}">${svg("teach")}<span>Teach</span></button></div>`).join("")
            : `<p class="skl-wait">Suggestions appear once a pattern shows up (about ten minutes in an app).</p>`}</div></div>
          <button type="button" class="skl-clear" id="skLearnClear">Clear what Oculiz noted</button>`
        : `<p class="skl-wait">Watching for patterns. Check back after you've worked for a while.</p>`) : ""}`;
    $("#skLearnOn", box).addEventListener("change", async (e) => {
      try { await api("/api/skills/learn", { method: "POST", body: { enabled: e.target.checked } }); } catch (err) { toast(err.message); }
      drawLearn(el, e.target.checked);
    });
    $("#skLearnClear", box)?.addEventListener("click", async () => {
      try { await api("/api/skills/journal", { method: "DELETE" }); toast("Cleared"); } catch (err) { toast(err.message); }
      drawLearn(el, true);
    });
    box.querySelectorAll("[data-teach]").forEach((b) => b.addEventListener("click", teachSkill));
  }
  const tauriEmit = (name, payload) => { try { return window.__TAURI__?.event?.emit(name, payload); } catch (e) { return null; } };
  const inApp = () => !!window.__TAURI__;
  // Teaching and running need the companion switched on (it's what watches and points).
  async function companionReady() {
    if (!inApp()) { toast("Skills work in the Oculiz app, with the companion on."); return false; }
    try {
      const c = await api("/api/companion/config");
      if (c.enabled === false) {
        toast("Turn on the companion first: Settings, Companion.");
        app()?.openSettings?.("companion");
        return false;
      }
    } catch { /* can't tell: try anyway */ }
    return true;
  }
  async function teachSkill() {
    if (!(await companionReady())) return;
    await tauriEmit("oc:teach-request", {});
    toast("Teaching mode is on. Do the task once, then press Done at the top of your screen.");
    setTimeout(() => window.__TAURI__.core.invoke("hide_main_window").catch(() => {}), 700);
  }
  async function runSkill(id, auto) {
    if (!(await companionReady())) return;
    let monitor = 0;
    try { monitor = (await api("/api/companion/cursor-monitor")).monitor; } catch { /* the primary display */ }
    try { await window.__TAURI__.core.invoke("hide_main_window"); } catch { /* fine */ }
    // A moment for the app underneath to come forward before the companion looks.
    setTimeout(() => tauriEmit("oc:skill-run", { id, auto, monitor }), 380);
  }
  function openSkill(id) {
    const s = (S.skills || []).find((x) => x.id === id);
    if (!s) return;
    const experts = S.expertList || [];
    modal(`<div class="hub-modal-head"><div><h3>Skill</h3><p>${esc(expertName(s.expert))} · ${esc(s.app_name || "")} · taught ${esc(fmtWhen(new Date(s.created * 1000).toISOString()))}</p></div>
        <button type="button" class="hub-icon" data-close>${svg("x")}</button></div>
      <label class="hub-field"><span>Name</span><input id="skName" maxlength="80" value="${esc(s.title)}" /></label>
      <label class="hub-field"><span>Expert</span><select id="skExpert">${experts.map((x) => `<option value="${x.id}" ${x.id === s.expert ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
      <div class="hub-field"><span>Steps <em class="hub-muted">(edit the wording the companion says)</em></span>
        <ol class="sk-steps">${s.steps.map((st) => `<li data-n="${st.n}"><span class="sk-kind">${esc(st.action === "type" ? "Type" : KIND_WORD[st.kind] || "Click")}</span>
          <input class="sk-say" maxlength="160" value="${esc(st.say)}" />${st.action === "type" ? `<input class="sk-val" maxlength="500" value="${esc(st.value)}" title="What to type" />` : ""}</li>`).join("")}</ol></div>
      <p class="hub-note">${s.runs ? `Run ${s.runs}× · saved you ${fmtDur(s.saved_s)}.` : "Not run yet."} Steps are found by name, so they still work when windows move.</p>
      <p class="hub-error" id="skErr" hidden></p>
      <div class="hub-modal-actions"><button type="button" class="hub-ghost danger" id="skDel">${svg("trash")}<span>Delete</span></button>
        <span class="grow"></span><button type="button" class="hub-ghost" data-close>Cancel</button>
        <button type="button" class="hub-go" id="skSave">Save</button></div>`, (m, close) => {
      $("#skSave", m).addEventListener("click", async () => {
        const steps = [...m.querySelectorAll(".sk-steps li")].map((li) => ({ n: +li.dataset.n, say: $(".sk-say", li).value.trim(),
          ...($(".sk-val", li) ? { value: $(".sk-val", li).value } : {}) }));
        try {
          await api(`/api/skills/${id}`, { method: "PUT", body: { title: $("#skName", m).value.trim(), expert: $("#skExpert", m).value, steps } });
          close();
          toast("Skill saved");
          renderExperts();
        } catch (e) { const er = $("#skErr", m); er.hidden = false; er.textContent = e.message; }
      });
      $("#skDel", m).addEventListener("click", async () => {
        const b = $("#skDel", m);
        if (!b.classList.contains("confirm")) { b.classList.add("confirm"); b.querySelector("span").textContent = "Delete for good?"; return; }
        try { await api(`/api/skills/${id}`, { method: "DELETE" }); close(); toast("Skill deleted"); renderExperts(); }
        catch (e) { toast(e.message); }
      });
    }, "wide");
  }
  // The companion learned or changed a skill: refresh, and open it when asked.
  window.__TAURI__?.event?.listen("oc:skills-changed", () => { if (S.rendered.experts) renderExperts(); });
  window.__TAURI__?.event?.listen("oc:open-skill", (e) => { open("experts", { skill: (e.payload || {}).id }); });
  // Phase 8: the overlay's "Open Settings" (a pack turned off): Settings, at What Oculiz can do.
  // PR D1: "Connect <Service>" (the play nudge) opens Settings at Connected apps.
  window.__TAURI__?.event?.listen("oc:open-settings", (e) => {
    if ((e && e.payload || {}).section === "apps") { app()?.openSettings("apps"); return; }
    app()?.openSettings("companion");
    setTimeout(() => document.getElementById("settings-packs")?.scrollIntoView({ block: "center" }), 300);
  });

  // ---- Automations: work Oculiz does on a schedule (each run is a background job)
  const AUTO_IDEAS = [
    { title: "Morning briefing", expert: "research", schedule: { kind: "weekdays", time: "08:30" },
      prompt: "Summarise the most important news about [my industry] from the last 24 hours in 5 bullet points, with a link for each." },
    { title: "Weekly team update", expert: "writer", schedule: { kind: "weekly", time: "16:00", day: 4 },
      prompt: "Draft a short weekly update for my team: what we finished, what's next and any risks. Keep it under 200 words." },
    { title: "Monthly expenses", expert: "accountant", schedule: { kind: "monthly", time: "09:00", date: 1 },
      prompt: "Go through the receipts and invoices in my Downloads folder from last month and make an expense spreadsheet with totals by category." },
    { title: "Inbox triage", expert: "office", schedule: { kind: "weekdays", time: "09:00" },
      prompt: "Read my unread email and list what needs a reply today, most urgent first, with a one-line draft reply for each." },
  ];
  const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  async function renderAutomations() {
    const el = page("automations");
    if (!S.rendered.automations) {
      S.rendered.automations = true;
      const panels = [
        ["rings", ["#06121A", "#1FE3A1", "#38BDF8", "#EAFBF4"], 7], ["ribbons", ["#0B1220", "#7C83FF", "#2DD4BF", "#F2F5FA"], 11],
        ["mesh", ["#0A1418", "#34D399", "#FFB547", "#F6F0FB"], 2], ["orbs", ["#0F0B22", "#60A5FA", "#1FE3A1", "#F2F5FA"], 8],
        ["rings", ["#140B22", "#F472B6", "#FFB547", "#F6F0FB"], 12],
      ].map(([st, pal, seed]) => `<img src="${artUrl(st, pal, 640, 520, seed)}" alt="" loading="lazy" />`);
      el.innerHTML = `${collage(panels, "Automations", "Work Oculiz does on a schedule, on its own. Each run is a background job: results and files land in Activity.")}
        <div class="ex-sec"><h2>Your automations</h2><button type="button" class="hub-go" id="auNew">${svg("plus")}<span>New automation</span></button></div>
        <div id="auList" class="au-list"><div class="sk-skel"></div></div>`;
      $("#auNew", el).addEventListener("click", () => editAutomation(null));
      $("#auList", el).addEventListener("click", async (e) => {
        const b = e.target.closest("[data-au]");
        if (!b) return;
        const id = b.closest("[data-id]")?.dataset.id;
        const act = b.dataset.au;
        if (act === "idea") { editAutomation(null, AUTO_IDEAS[+b.dataset.i]); return; }
        const a = (S.automations || []).find((x) => x.id === id);
        if (!a) return;
        if (act === "edit") editAutomation(a);
        else if (act === "run") {
          b.disabled = true;
          try {
            const r = await api(`/api/automations/${id}/run`, { method: "POST" });
            toast(r.ok ? "Started. Follow it in Activity." : (r.status || "Couldn't start it."));
            drawAutomations();
            if (r.ok) window.oculizHub?.refreshJobs?.();
          } catch (err) { toast(err.message); } finally { b.disabled = false; }
        }
      });
      $("#auList", el).addEventListener("change", async (e) => {
        const t = e.target.closest("[data-au-toggle]");
        if (!t) return;
        const id = t.closest("[data-id]").dataset.id;
        try { await api(`/api/automations/${id}`, { method: "PUT", body: { enabled: t.checked } }); drawAutomations(); }
        catch (err) { toast(err.message); t.checked = !t.checked; }
      });
    }
    drawAutomations();
  }
  async function drawAutomations() {
    const list = $("#auList");
    if (!list) return;
    let d;
    try { d = await api("/api/automations"); } catch (e) { list.innerHTML = `<div class="hub-error">${esc(e.message)}</div>`; return; }
    S.automations = d.items;
    if (!S.expertList) S.expertList = d.experts;
    const when = (ts) => ts ? new Date(ts * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit", day: "numeric", month: "short" }) : "";
    list.innerHTML = (d.items.length ? d.items.map((a) => {
      const [c1, c2] = EXPERT_HUES[a.expert] || ["#1FE3A1", "#0B8A62"];
      const failed = (a.last_status || "").startsWith("failed");
      return `<div class="au-card ${a.enabled ? "" : "off"}" data-id="${a.id}" style="--c1:${c1};--c2:${c2}">
        <span class="sk-ico">${svg("clock")}</span>
        <div class="sk-main"><b>${esc(a.title)}</b>
          <span class="sk-meta">${esc(a.when)}${a.expert ? " · " + esc(expertName(a.expert)) : ""} · ${a.enabled ? (a.trigger === "arrives" ? "watching" : "next " + esc(when(a.next_run))) : "paused"}</span>
          <span class="au-prompt">${esc(a.prompt)}</span>
          ${a.last_run ? `<span class="au-last ${failed ? "bad" : ""}">${failed ? esc(a.last_status.replace(/^failed: /, "Last run failed: ")) : `Last ran ${esc(when(a.last_run))} · ${a.runs} run${a.runs === 1 ? "" : "s"}`}</span>` : ""}</div>
        <div class="sk-btns">
          <button type="button" class="sk-btn" data-au="run" title="Run it now">${svg("play")}<span>Run now</span></button>
          ${a.type === "files" ? "" : `<button type="button" class="sk-btn icon" data-au="edit" title="Edit">${svg("pen")}</button>`}
          <label class="hub-switch" title="${a.enabled ? "On" : "Paused"}"><input type="checkbox" data-au-toggle ${a.enabled ? "checked" : ""} /><span></span></label>
        </div></div>`;
    }).join("") : "") + `<div class="au-ideas"><span class="au-ideas-h">${d.items.length ? "More ideas" : "Start with one of these"}</span>
        <div class="au-idea-grid">${AUTO_IDEAS.map((x, i) => {
          if (d.items.some((a) => a.title.toLowerCase() === x.title.toLowerCase())) return "";
          const [c1, c2] = EXPERT_HUES[x.expert] || EXPERT_FALLBACK[0];
          return `<button type="button" class="au-idea" data-au="idea" data-i="${i}" style="--c1:${c1};--c2:${c2}"><b>${esc(x.title)}</b>
            <span>${esc(x.prompt.replace(/\[|\]/g, ""))}</span><em>${esc(expertName(x.expert))}</em></button>`;
        }).join("")}</div></div>`;
  }
  function editAutomation(a, idea) {
    const src = a || idea || { title: "", prompt: "", expert: "", schedule: { kind: "weekdays", time: "09:00" } };
    const sc = src.schedule || { kind: "daily", time: "09:00" };
    const experts = S.expertList || [];
    modal(`<div class="hub-modal-head"><div><h3>${a ? "Edit automation" : "New automation"}</h3><p>Oculiz runs this on its own at the time you pick, as a background job.</p></div>
        <button type="button" class="hub-icon" data-close>${svg("x")}</button></div>
      <label class="hub-field"><span>Name</span><input id="auTitle" maxlength="60" placeholder="Morning briefing" value="${esc(src.title || "")}" /></label>
      <label class="hub-field"><span>What should Oculiz do?</span><textarea id="auPrompt" rows="4" maxlength="4000" placeholder="Summarise yesterday's sales emails and list anything that needs my reply">${esc(src.prompt || "")}</textarea></label>
      <div class="au-row">
        <label class="hub-field"><span>Repeat</span><select id="auKind">
          ${[["daily", "Every day"], ["weekdays", "Weekdays"], ["weekly", "Every week"], ["monthly", "Every month"]].map(([k, l]) => `<option value="${k}" ${sc.kind === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="hub-field au-day"><span>On</span><select id="auDay">${DAYS.map((d, i) => `<option value="${i}" ${(sc.day || 0) === i ? "selected" : ""}>${d}</option>`).join("")}</select></label>
        <label class="hub-field au-date"><span>On day</span><select id="auDate">${Array.from({ length: 28 }, (_, i) => `<option value="${i + 1}" ${(sc.date || 1) === i + 1 ? "selected" : ""}>${i + 1}</option>`).join("")}</select></label>
        <label class="hub-field"><span>At</span><input id="auTime" type="time" value="${esc(sc.time || "09:00")}" /></label>
      </div>
      <label class="hub-field"><span>Expert <em class="hub-muted">(optional: answers in their style and focus)</em></span><select id="auExpert">
        <option value="">No expert</option>${experts.map((x) => `<option value="${x.id}" ${x.id === src.expert ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
      <p class="hub-note">Runs need Oculiz open (it can sit in the tray). A run missed while the PC was off happens once when Oculiz is next open, within 12 hours.</p>
      <p class="hub-error" id="auErr" hidden></p>
      <div class="hub-modal-actions">${a ? `<button type="button" class="hub-ghost danger" id="auDel">${svg("trash")}<span>Delete</span></button>` : ""}
        <span class="grow"></span><button type="button" class="hub-ghost" data-close>Cancel</button>
        <button type="button" class="hub-go" id="auSave">${a ? "Save" : "Create"}</button></div>`, (m, close) => {
      const syncKind = () => {
        const k = $("#auKind", m).value;
        m.querySelector(".au-day").hidden = k !== "weekly";
        m.querySelector(".au-date").hidden = k !== "monthly";
      };
      $("#auKind", m).addEventListener("change", syncKind);
      syncKind();
      const ta = $("#auPrompt", m);
      if (idea) fillPrompt(ta, idea.prompt); else setTimeout(() => (a ? ta : $("#auTitle", m)).focus(), 60);
      $("#auSave", m).addEventListener("click", async () => {
        const body = { title: $("#auTitle", m).value.trim(), prompt: ta.value.trim(), expert: $("#auExpert", m).value,
          schedule: { kind: $("#auKind", m).value, time: $("#auTime", m).value || "09:00", day: +$("#auDay", m).value, date: +$("#auDate", m).value } };
        try {
          await api(a ? `/api/automations/${a.id}` : "/api/automations", { method: a ? "PUT" : "POST", body });
          close();
          toast(a ? "Automation saved" : "Automation created");
          drawAutomations();
        } catch (e) { const er = $("#auErr", m); er.hidden = false; er.textContent = e.message; }
      });
      $("#auDel", m)?.addEventListener("click", async () => {
        const b = $("#auDel", m);
        if (!b.classList.contains("confirm")) { b.classList.add("confirm"); b.querySelector("span").textContent = "Delete for good?"; return; }
        try { await api(`/api/automations/${a.id}`, { method: "DELETE" }); close(); toast("Automation deleted"); drawAutomations(); }
        catch (e) { toast(e.message); }
      });
    }, "wide");
  }

  // ---- Settings → Memory: what Oculiz knows about you, and how you write
  async function renderMemory() {
    const host = $("#memoryPanel");
    if (!host) return;
    let d;
    try { d = await api("/api/memory"); } catch (e) { host.innerHTML = `<div class="hub-error">${esc(e.message)}</div>`; return; }
    const st = d.style || {};
    host.innerHTML = `
      <div class="set-group"><label class="set-row" data-ic="spark" data-tip-text="Kept on this computer. You can see and remove every line."><span class="set-words"><span class="set-title">Remember things about me</span></span><span class="set-ctl"><input type="checkbox" class="set-cb" id="memOn" ${d.enabled ? "checked" : ""} /><span class="set-sw"></span></span></label>
        <label class="set-row" data-ic="chat" data-tip-text="Drafts match how you write, worked out from your own messages only."><span class="set-words"><span class="set-title">Write like me</span></span><span class="set-ctl"><input type="checkbox" class="set-cb" id="memStyle" ${d.write_like_me ? "checked" : ""} /><span class="set-sw"></span></span></label></div>
      <h4 class="set-h">What Oculiz knows</h4>
      <div class="mem-add"><input id="memText" maxlength="200" placeholder="Add something to remember" ${d.enabled ? "" : "disabled"} />
        <button type="button" class="hub-go" id="memAdd" ${d.enabled ? "" : "disabled"}>${svg("plus")}<span>Add</span></button></div>
      <div class="mem-list">${d.items.length ? d.items.map((i) => `<div class="mem-item" data-id="${i.id}">
          <span class="mem-src ${i.source}">${i.source === "you" ? "You told me" : "Picked up"}</span><span class="mem-t">${esc(i.text)}</span>
          <button type="button" class="hub-icon sm" data-forget title="Forget this">${svg("x")}</button></div>`).join("")
        : `<p class="mem-empty">Nothing yet</p>`}</div>
      ${d.items.length ? `<button type="button" class="skl-clear" id="memClear">Forget everything</button>` : ""}
      <div class="mem-style">
        <h4 class="set-h">Your writing style</h4>
        ${st.ready ? `<div class="mem-traits">${st.traits.map((t) => `<span>${esc(t)}</span>`).join("")}</div>`
          : `<div class="mem-learn"><i style="width:${Math.min(100, Math.round(((st.messages || 0) / 12) * 100))}%"></i></div><p class="hub-note">${st.messages || 0} of 12 messages</p>`}
      </div>`;
    window.OcSet?.hydrate(host);
    const put = (body) => api("/api/memory", { method: "PUT", body }).then(renderMemory).catch((e) => toast(e.message));
    $("#memOn", host).addEventListener("change", (e) => put({ enabled: e.target.checked }));
    $("#memStyle", host).addEventListener("change", (e) => put({ write_like_me: e.target.checked }));
    const add = async () => {
      const t = $("#memText", host).value.trim();
      if (!t) return;
      try { await api("/api/memory", { method: "POST", body: { text: t } }); renderMemory(); } catch (e) { toast(e.message); }
    };
    $("#memAdd", host).addEventListener("click", add);
    $("#memText", host).addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
    host.querySelectorAll("[data-forget]").forEach((b) => b.addEventListener("click", async () => {
      const row = b.closest(".mem-item");
      row.classList.add("leaving");
      try { await api(`/api/memory/${row.dataset.id}`, { method: "DELETE" }); } catch (e) { toast(e.message); }
      setTimeout(renderMemory, 160);
    }));
    $("#memClear", host)?.addEventListener("click", async (e) => {
      const b = e.currentTarget;
      if (!b.classList.contains("confirm")) { b.classList.add("confirm"); b.textContent = "Forget everything? Click again"; return; }
      try { await api("/api/memory", { method: "DELETE" }); renderMemory(); } catch (err) { toast(err.message); }
    });
  }

  // ---- Projects
  async function renderProjects(opts = {}) {
    const el = page("projects");
    if (opts.id) return renderProject(opts.id);
    el.innerHTML = `<div class="hub-top"><h1>Projects</h1>
        <div class="hub-top-actions"><label class="hub-search">${svg("search")}<input id="prjQ" placeholder="Search projects…" /></label>
        <button type="button" class="hub-go" id="prjNew">${svg("plus")}<span>New project</span></button></div></div>
      <div class="hub-grid projects" id="prjGrid"></div>`;
    $("#prjNew", el).addEventListener("click", newProjectModal);
    $("#prjQ", el).addEventListener("input", () => drawProjects());
    await loadProjects();
    drawProjects();
  }
  async function loadProjects() { try { S.projects = (await api("/api/projects")).items; } catch { S.projects = []; } }
  function drawProjects() {
    const q = ($("#prjQ")?.value || "").toLowerCase();
    const items = S.projects.filter((p) => !q || p.name.toLowerCase().includes(q));
    const grid = $("#prjGrid");
    if (!grid) return;
    grid.innerHTML = items.length ? items.map((p) => `
      <button type="button" class="project-card" data-id="${p.id}">
        <span class="ico">${svg("folder")}</span><b>${esc(p.name)}</b>
        <span class="desc">${esc((p.instructions || "No instructions yet").slice(0, 110))}</span>
        <span class="meta">${p.conversation_ids.length} chat${p.conversation_ids.length === 1 ? "" : "s"} · ${p.files.length} file${p.files.length === 1 ? "" : "s"} · ${fmtWhen(p.updated)}</span></button>`).join("")
      : `<div class="hub-empty big"><div class="hub-empty-ico">${svg("folder")}</div><b>Start a project</b><span>Keep chats, files and instructions together in one workspace.</span>
         <button type="button" class="hub-go" id="prjNew2">${svg("plus")}<span>New project</span></button></div>`;
    grid.querySelectorAll(".project-card").forEach((c) => c.addEventListener("click", () => renderProject(c.dataset.id)));
    $("#prjNew2")?.addEventListener("click", newProjectModal);
  }
  function modal(html, onMount, cls = "") {
    const back = document.createElement("div");
    back.className = "hub-modal-back";
    back.innerHTML = `<div class="hub-modal ${cls}" role="dialog" aria-modal="true">${html}</div>`;
    document.body.appendChild(back);
    requestAnimationFrame(() => back.classList.add("open"));
    const onKey = (e) => {
      const all = document.querySelectorAll(".hub-modal-back");
      if (e.key === "Escape" && all[all.length - 1] === back) { e.stopPropagation(); close(); }
    };
    document.addEventListener("keydown", onKey);
    const close = () => { document.removeEventListener("keydown", onKey); back.classList.remove("open"); setTimeout(() => back.remove(), 220); };
    back.addEventListener("mousedown", (e) => { if (e.target === back) close(); });
    back.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", close));
    onMount && onMount(back, close);
    return close;
  }
  function newProjectModal() {
    modal(`<div class="hub-modal-head"><div><h3>Create a project</h3><p>Keep chats, files and instructions together in one workspace.</p></div>
        <button type="button" class="hub-icon" data-close>${svg("x")}</button></div>
      <label class="hub-field"><span>What are you working on?</span><input id="npName" placeholder="Name your project" maxlength="80" /></label>
      <label class="hub-field"><span>Project instructions</span><textarea id="npInstr" rows="4" placeholder="Add goals, context, tone or anything the AI should know…"></textarea></label>
      <p class="hub-error" id="npErr" hidden></p>
      <div class="hub-modal-actions"><button type="button" class="hub-ghost" data-close>Cancel</button><button type="button" class="hub-go" id="npGo" disabled>Create project</button></div>`,
    (m, close) => {
      const name = $("#npName", m), go = $("#npGo", m);
      name.focus();
      name.addEventListener("input", () => (go.disabled = !name.value.trim()));
      go.addEventListener("click", async () => {
        try {
          const p = await api("/api/projects", { method: "POST", body: { name: name.value, instructions: $("#npInstr", m).value } });
          close();
          await loadProjects();
          renderProject(p.id);
        } catch (e) { const er = $("#npErr", m); er.hidden = false; er.textContent = e.message; }
      });
    });
  }
  async function renderProject(id) {
    const el = page("projects");
    let p;
    try { p = await api(`/api/projects/${id}`); } catch (e) { toast(e.message, "bad"); return renderProjects(); }
    const chats = (S.conversations || []).filter((c) => p.conversation_ids.includes(c.id));
    el.innerHTML = `<button type="button" class="hub-back" id="prjBack">${svg("folder")} All projects</button>
      <div class="hub-top"><h1>${esc(p.name)}</h1><div class="hub-top-actions">
        <button type="button" class="hub-go" id="prjChat">${svg("chat")}<span>New chat in this project</span></button>
        <button type="button" class="hub-icon" id="prjDel" title="Delete project">${svg("trash")}</button></div></div>
      <div class="project-cols">
        <div class="project-main">
          <div class="hub-section-head"><h3>Chats</h3></div>
          <div class="hub-list">${chats.length ? chats.map((c) => `<div class="hub-row link" data-conv="${c.id}">${svg("chat", "kind")}<div class="meta"><b>${esc(c.title)}</b></div><span class="when">${fmtWhen(c.updated_at)}</span></div>`).join("")
            : `<div class="hub-empty">No chats yet. Start one and it will be kept here, with the instructions and files below.</div>`}</div>
        </div>
        <div class="project-side">
          <div class="hub-card"><div class="hub-section-head"><h3>Instructions</h3><button type="button" class="hub-link" id="prjSave" hidden>Save</button></div>
            <textarea id="prjInstr" rows="6" placeholder="Goals, context, tone or anything the AI should know…">${esc(p.instructions || "")}</textarea></div>
          <div class="hub-card"><div class="hub-section-head"><h3>Files</h3><button type="button" class="hub-link" id="prjAdd">${svg("upload")} Add</button></div>
            <div class="hub-list compact" id="prjFiles">${(p.file_items || []).map((f) => `<div class="hub-row" data-id="${f.id}">${svg("file", "kind")}<div class="meta"><b>${esc(f.name)}</b><span>${fmtBytes(f.size)}</span></div><button type="button" class="hub-icon" data-unlink="${f.id}" title="Remove from project">${svg("x")}</button></div>`).join("") || `<div class="hub-empty">Files you add are read with every chat in this project.</div>`}</div>
            <input type="file" id="prjFile" multiple hidden /></div>
        </div>
      </div>`;
    $("#prjBack", el).addEventListener("click", () => renderProjects());
    $("#prjChat", el).addEventListener("click", () => startWith({ project_id: p.id, project_name: p.name }));
    $("#prjDel", el).addEventListener("click", async () => {
      if (!(await window.oculizDialog.confirm({ title: `Delete "${p.name}"?`, message: "The project goes away. Its chats and files stay in your history and Library.", confirmText: "Delete project", danger: true }))) return;
      await api(`/api/projects/${p.id}`, { method: "DELETE" });
      renderProjects();
    });
    const instr = $("#prjInstr", el), save = $("#prjSave", el);
    instr.addEventListener("input", () => (save.hidden = false));
    save.addEventListener("click", async () => { await api(`/api/projects/${p.id}`, { method: "PUT", body: { instructions: instr.value } }); save.hidden = true; toast("Instructions saved"); });
    el.querySelectorAll("[data-conv]").forEach((r) => r.addEventListener("click", () => { app()?.loadConversation(r.dataset.conv); setCtx({ project_id: p.id, project_name: p.name }); }));
    const fileIn = $("#prjFile", el);
    $("#prjAdd", el).addEventListener("click", () => fileIn.click());
    fileIn.addEventListener("change", async () => {
      const ids = [...p.files];
      for (const f of fileIn.files) {
        const e = await uploadFile(f, { origin: "project", project_id: p.id });
        if (e) ids.push(e.id);
      }
      await api(`/api/projects/${p.id}`, { method: "PUT", body: { files: ids } });
      renderProject(p.id);
    });
    el.querySelectorAll("[data-unlink]").forEach((b) => b.addEventListener("click", async () => {
      await api(`/api/projects/${p.id}`, { method: "PUT", body: { files: p.files.filter((x) => x !== b.dataset.unlink) } });
      renderProject(p.id);
    }));
  }
  async function uploadFile(file, extra = {}) {
    const isText = !/^image\//.test(file.type) && !/\.(pdf|pptx?|docx?|xlsx?|zip)$/i.test(file.name);
    const payload = await new Promise((resolve) => {
      const r = new FileReader();
      r.onload = () => resolve(isText ? { text: r.result } : { data_b64: r.result });
      r.onerror = () => resolve(null);
      isText ? r.readAsText(file) : r.readAsDataURL(file);
    });
    if (!payload) return null;
    try { return await api("/api/library", { method: "POST", body: { name: file.name, source: "upload", ...extra, ...payload } }); }
    catch (e) { toast(e.message, "bad"); return null; }
  }

  // ---- Library
  async function renderLibrary() {
    const el = page("library");
    if (!S.rendered.library) {
      S.rendered.library = true;
      el.innerHTML = `<div class="hub-top"><h1>Library</h1><div class="hub-top-actions">
          <label class="hub-search">${svg("search")}<input id="libQ" placeholder="Search library…" /></label>
          <button type="button" class="hub-go" id="libNew">${svg("upload")}<span>Upload</span></button><input type="file" id="libFile" multiple hidden /></div></div>
        <div class="hub-tabs" id="libTabs">${[["", "All"], ["fav", "Favourites"], ["image", "Images"], ["files", "Files"], ["generated", "Made by Oculiz"]].map(([k, l]) => `<button type="button" data-k="${k}">${l}</button>`).join("")}
          <span class="grow"></span><div class="hub-seg small" id="libLayout"><button type="button" data-v="grid" title="Grid">${svg("grid")}</button><button type="button" data-v="list" title="List">${svg("list")}</button></div></div>
        <div id="libItems"></div>`;
      $("#libTabs", el).addEventListener("click", (e) => { const b = e.target.closest("button[data-k]"); if (b) { S.lib.kind = b.dataset.k; drawLibrary(); } });
      $("#libLayout", el).addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { S.lib.layout = b.dataset.v; store.set("lib_layout", b.dataset.v); drawLibrary(); } });
      let t = 0;
      $("#libQ", el).addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { S.lib.q = e.target.value; drawLibrary(); }, 200); });
      const fi = $("#libFile", el);
      $("#libNew", el).addEventListener("click", () => fi.click());
      fi.addEventListener("change", async () => { for (const f of fi.files) await uploadFile(f, { origin: "library" }); fi.value = ""; drawLibrary(); });
    }
    drawLibrary();
  }
  async function drawLibrary() {
    const el = page("library");
    el.querySelectorAll("#libTabs [data-k]").forEach((b) => b.classList.toggle("on", b.dataset.k === S.lib.kind));
    el.querySelectorAll("#libLayout button").forEach((b) => b.classList.toggle("on", b.dataset.v === S.lib.layout));
    const q = new URLSearchParams();
    if (S.lib.kind === "fav") q.set("favorites", "true"); else if (S.lib.kind) q.set("kind", S.lib.kind);
    if (S.lib.q) q.set("q", S.lib.q);
    try {
      const d = await api("/api/library?" + q);
      const host = $("#libItems", el);
      if (!d.items.length) {
        host.innerHTML = `<div class="hub-empty big"><div class="hub-empty-ico">${svg("folder")}</div><b>${S.lib.q ? "Nothing matches that search" : "Nothing here yet"}</b><span>Anything you upload, paste or create with Oculiz appears in your Library.</span></div>`;
        return;
      }
      host.innerHTML = S.lib.layout === "list"
        ? `<div class="hub-list">${d.items.map(libRow).join("")}</div>`
        : `<div class="hub-grid lib">${d.items.map(libCard).join("")}</div>`;
      wireCards(host, d.items);
    } catch (e) { $("#libItems", el).innerHTML = `<div class="hub-error">${esc(e.message)}</div>`; }
  }
  const KIND_ICON = { image: "eye", pdf: "file", slides: "grid", website: "globe", document: "file", sheet: "chart", code: "code", file: "file" };
  function libCard(e) {
    const thumb = e.kind === "image" ? `<img data-oculiz-src="${fileUrl(e.id)}" alt="" />`
      : `<span class="lib-ico k-${e.kind}">${svg(KIND_ICON[e.kind] || "file")}<em>${esc((e.name.split(".").pop() || "").toUpperCase())}</em></span>`;
    return `<div class="lib-card" data-id="${e.id}"><div class="lib-thumb" data-view-item="${e.id}">${thumb}</div>
      <div class="lib-meta"><b title="${esc(e.name)}">${esc(e.name)}</b><span>${e.source === "generated" ? "Made by Oculiz" : e.source === "pasted" ? "Pasted" : "Uploaded"} · ${fmtWhen(e.created)}</span></div>
      <div class="lib-acts"><button type="button" class="hub-icon ${e.favorite ? "on" : ""}" data-fav="${e.id}" title="Favourite">${svg("star")}</button>
      <button type="button" class="hub-icon" data-open="${e.id}" title="Open">${svg("open")}</button>
      <button type="button" class="hub-icon" data-reveal="${e.id}" title="Show in folder">${svg("folder")}</button>
      <button type="button" class="hub-icon" data-del="${e.id}" title="Delete">${svg("trash")}</button></div></div>`;
  }
  function libRow(e) {
    return `<div class="hub-row" data-id="${e.id}">${e.kind === "image" ? `<img class="row-thumb" data-oculiz-src="${fileUrl(e.id)}" alt="" data-view-item="${e.id}" />` : svg(KIND_ICON[e.kind] || "file", "kind")}
      <div class="meta"><b>${esc(e.name)}</b><span>${esc(e.kind)} · ${fmtBytes(e.size)} · ${e.source === "generated" ? "made by Oculiz" : e.source}</span></div>
      <span class="when">${fmtWhen(e.created)}</span>
      <button type="button" class="hub-icon ${e.favorite ? "on" : ""}" data-fav="${e.id}" title="Favourite">${svg("star")}</button>
      <button type="button" class="hub-icon" data-open="${e.id}" title="Open">${svg("open")}</button>
      <button type="button" class="hub-icon" data-reveal="${e.id}" title="Show in folder">${svg("folder")}</button>
      <button type="button" class="hub-icon" data-del="${e.id}" title="Delete">${svg("trash")}</button></div>`;
  }
  function wireActions(host) {
    host.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", (ev) => { ev.stopPropagation(); api(`/api/library/${b.dataset.open}/open`, { method: "POST" }).catch((e) => toast(e.message, "bad")); }));
    host.querySelectorAll("[data-reveal]").forEach((b) => b.addEventListener("click", (ev) => { ev.stopPropagation(); api(`/api/library/${b.dataset.reveal}/reveal`, { method: "POST" }).catch(() => {}); }));
  }
  function wireCards(host, items) {
    wireActions(host);
    host.querySelectorAll("[data-fav]").forEach((b) => b.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const on = !b.classList.contains("on");
      await api(`/api/library/${b.dataset.fav}/favorite`, { method: "POST", body: { favorite: on } });
      b.classList.toggle("on", on);
    }));
    host.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const it = items.find((x) => x.id === b.dataset.del);
      if (!(await window.oculizDialog.confirm({ title: `Delete "${it ? it.name : "this file"}"?`, message: "It will be removed from your Library on this PC. This can't be undone.", confirmText: "Delete", danger: true }))) return;
      await api(`/api/library/${b.dataset.del}`, { method: "DELETE" });
      b.closest(".lib-card, .hub-row")?.remove();
    }));
    host.querySelectorAll("[data-view-item]").forEach((t) => t.addEventListener("click", () => {
      const it = items.find((x) => x.id === t.dataset.viewItem);
      if (it && it.kind === "image") lightbox(it, items.filter((x) => x.kind === "image"));
      else if (it && it.kind === "website") { open("websites"); setTimeout(() => showSite($("#webResult"), it), 50); }
      else if (it) api(`/api/library/${it.id}/open`, { method: "POST" }).catch(() => {});
    }));
  }
  function lightbox(item, all) {
    let i = Math.max(0, all.findIndex((x) => x.id === item.id));
    const close = modal(`<div class="lightbox"><img id="lbImg" alt="" /><div class="lb-bar"><span id="lbCap"></span>
        <button type="button" class="hub-icon" id="lbPrev" title="Previous">‹</button><button type="button" class="hub-icon" id="lbNext" title="Next">›</button>
        <button type="button" class="hub-ghost" id="lbOpen">${svg("open")}<span>Open</span></button>
        <button type="button" class="hub-ghost" id="lbReveal">${svg("folder")}<span>Show in folder</span></button>
        <button type="button" class="hub-icon" data-close>${svg("x")}</button></div></div>`, (m) => {
      const show = () => { const it = all[i]; oculizLoad($("#lbImg", m), fileUrl(it.id)); $("#lbCap", m).textContent = it.prompt || it.name; };
      show();
      $("#lbPrev", m).addEventListener("click", () => { i = (i - 1 + all.length) % all.length; show(); });
      $("#lbNext", m).addEventListener("click", () => { i = (i + 1) % all.length; show(); });
      $("#lbOpen", m).addEventListener("click", () => api(`/api/library/${all[i].id}/open`, { method: "POST" }));
      $("#lbReveal", m).addEventListener("click", () => api(`/api/library/${all[i].id}/reveal`, { method: "POST" }));
      m.querySelector(".hub-modal").classList.add("wide");
    });
    return close;
  }

  // ---- Background jobs (a tab in Activity)
  const JOB_STATUS = { queued: ["Queued", ""], running: ["Working", "run"], needs_you: ["Needs you", "ask"], done: ["Done", "ok"],
    failed: ["Didn't finish", "bad"], stopped: ["Stopped", ""] };
  async function drawJobs(el) {
    const host = $("#actItems", el);
    let jobs = [];
    try { jobs = await api("/api/agents/jobs"); } catch { /* offline */ }
    const q = S.act.q;
    jobs = (jobs || []).filter((j) => !q || ((j.title || "") + " " + (j.task || "")).toLowerCase().includes(q));
    if (!jobs.length) {
      host.innerHTML = `<div class="hub-empty big"><div class="hub-empty-ico">${svg("briefcase")}</div><b>No background jobs</b><span>Ask for something bigger, like a report, a deck or research, and Oculiz works on it here while you carry on.</span></div>`;
      return;
    }
    host.innerHTML = `<div class="act-list">${jobs.map((j) => {
      const [label, cls] = JOB_STATUS[j.status] || [j.status, ""];
      const t0 = j.created || j.created_at;
      const when = t0 ? new Date(typeof t0 === "number" ? t0 * 1000 : t0) : null;
      return `<button type="button" class="act-row job" data-job="${esc(j.id)}">
        <div class="act-when">${when ? esc(when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })) : ""}<span>${when ? esc(when.toLocaleDateString(undefined, { day: "numeric", month: "short" })) : ""}</span></div>
        <div class="act-body"><div class="act-q">${esc(j.title || j.task || "Job")}</div>
          <div class="act-tags"><span class="job-st ${cls}">${esc(label)}</span>${j.result ? `<span class="act-time">${esc(String(j.result).replace(/\s+/g, " ").slice(0, 90))}</span>` : ""}</div></div></button>`;
    }).join("")}</div>`;
    host.querySelectorAll("[data-job]").forEach((b) => b.addEventListener("click", () => window.oculizJobs?.open(b.dataset.job)));
  }

  // ---- Activity
  async function renderActivity() {
    const el = page("activity");
    if (!S.rendered.activity) {
      S.rendered.activity = true;
      el.innerHTML = `<div class="hub-top"><h1>Activity</h1><div class="hub-top-actions">
          <label class="hub-search">${svg("search")}<input id="actQ" placeholder="Search questions…" /></label>
          <button type="button" class="hub-ghost" id="actClear">${svg("trash")}<span>Clear</span></button></div></div>
        <p class="hub-sub">Every question, when it was asked, the files that came with it, and which AI answered after routing. Stored only on this PC.</p>
        <div class="hub-tabs" id="actTabs"><button type="button" data-s="app">In the app</button><button type="button" data-s="companion">Companion</button><button type="button" data-s="jobs">Background jobs</button></div>
        <div id="actItems"></div>`;
      $("#actTabs", el).addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { S.act.source = b.dataset.s; drawActivity(); } });
      $("#actQ", el).addEventListener("input", (e) => { S.act.q = e.target.value.toLowerCase(); drawActivity(); });
      $("#actClear", el).addEventListener("click", async () => {
        if (!(await window.oculizDialog.confirm({ title: "Clear activity?", message: `This clears the ${S.act.source === "app" ? "in-app" : "companion"} activity log on this PC.`, confirmText: "Clear", danger: true }))) return;
        await api(`/api/activity?source=${S.act.source}`, { method: "DELETE" });
        drawActivity();
      });
    }
    drawActivity();
  }
  async function drawActivity() {
    const el = page("activity");
    el.querySelectorAll("#actTabs button").forEach((b) => b.classList.toggle("on", b.dataset.s === S.act.source));
    $("#actClear", el).hidden = S.act.source === "jobs";
    if (S.act.source === "jobs") { drawJobs(el); return; }
    try {
      const d = await api(`/api/activity?source=${S.act.source}&limit=400`);
      const items = d.items.filter((a) => !S.act.q || (a.question || "").toLowerCase().includes(S.act.q));
      const host = $("#actItems", el);
      if (!items.length) {
        host.innerHTML = `<div class="hub-empty big"><div class="hub-empty-ico">${svg("chat")}</div><b>No activity yet</b><span>${S.act.source === "app" ? "Questions you ask in this window" : "Questions you ask the companion (orb, Ctrl+O, Hey Oculiz)"} will be listed here.</span></div>`;
        return;
      }
      host.innerHTML = `<div class="act-list">${items.map((a) => `
        <div class="act-row ${a.status === "error" ? "bad" : ""}">
          <div class="act-when" title="${esc(new Date(a.at).toLocaleString())}">${esc(new Date(a.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }))}<span>${esc(new Date(a.at).toLocaleDateString(undefined, { day: "numeric", month: "short" }))}</span></div>
          <div class="act-body"><div class="act-q">${esc(a.question || "(no text)")}</div>
            <div class="act-tags">
              <span class="act-kind">${esc(kindLabel(a))}</span>
              ${a.tool ? `<span class="act-model">${esc(toolName(a.tool, a.model, a.tool_label))}</span>` : ""}
              ${a.saw_screen === true ? `<span class="act-screen">${svg("eye")} looked at screen</span>` : a.saw_screen === false ? `<span class="act-noscreen">no screenshot</span>` : ""}
              ${(a.files || []).map((f) => `<button type="button" class="act-file" data-open="${esc(f.id)}">${svg("file")}${esc(f.name)}</button>`).join("")}
              ${a.duration_ms ? `<span class="act-time">${(a.duration_ms / 1000).toFixed(1)}s</span>` : ""}
              ${a.status === "error" ? `<span class="act-err" title="${esc(a.error)}">${esc(a.error ? a.error.slice(0, 80) : "error")}</span>` : ""}
            </div></div></div>`).join("")}</div>`;
      wireActions(host);
    } catch (e) { $("#actItems", el).innerHTML = `<div class="hub-error">${esc(e.message)}</div>`; }
  }
  const kindLabel = (a) => ({ chat: "Typed", voice: "Voice", typed: "Typed", image: "Image Studio", slides: "Slides", website: "Websites" }[a.kind] || a.kind || "Chat");
  function toolName(tool, model, label) {
    if (tool === "oculiz_ai") return "Oculiz AI" + (model && model !== "oculiz-ai" ? ` · ${model}` : "");
    const l = label || ({ claude: "Claude", gpt4o: "OpenAI", gemini: "Gemini", grok: "Grok", openrouter: "OpenRouter", ollama: "Ollama", mistral: "Mistral", deepseek: "DeepSeek", perplexity: "Perplexity" }[tool] || tool);
    return model ? `${l} · ${model}` : l;
  }

  // ----------------------------------------------------------- chat context (Experts / Projects)
  function setCtx(c) {
    S.ctx = c || {};
    let pill = $("#hubCtxPill");
    const composer = $(".composer");
    if (!pill && composer) {
      pill = document.createElement("div");
      pill.id = "hubCtxPill";
      composer.insertBefore(pill, composer.firstChild);
    }
    if (!pill) return;
    const label = S.ctx.expert_name ? `Expert · ${S.ctx.expert_name}` : S.ctx.project_name ? `Project · ${S.ctx.project_name}` : "";
    pill.hidden = !label;
    pill.innerHTML = label ? `<span class="ctx-pill">${svg(S.ctx.expert_name ? "sparkle" : "folder")}<span>${esc(label)}</span><button type="button" aria-label="Leave">${svg("x")}</button></span>` : "";
    pill.querySelector("button")?.addEventListener("click", () => setCtx({}));
  }
  function startWith(c) {
    app()?.startNewChat({ keepContext: true });
    setCtx(c);
    const t = $("#transcript");
    if (t) {
      t.placeholder = c.expert_name ? `Ask your ${c.expert_name}…` : `Ask anything about ${c.project_name}…`;
      t.focus();
    }
  }

  // ----------------------------------------------------------- home (greeting + 4 suggestions)
  async function refreshHome() {
    const t = $("#transcript");
    if (t && !S.ctx.expert_name && !S.ctx.project_name) t.placeholder = "What would you like to get done?";
    try {
      const d = await api("/api/home");
      const h1 = $("#emptyState h1");
      if (h1) h1.textContent = d.greeting;
      const chips = $("#starterChips");
      if (chips) chips.innerHTML = d.suggestions.slice(0, 3).map((s) => `<button class="starter-chip">${esc(s)}</button>`).join("");
    } catch { /* offline: keep the defaults */ }
  }

  // ----------------------------------------------------------- usage card + user menu
  async function refreshUsage() {
    // A failed check keeps what we last knew; it doesn't mean the plan changed.
    try { S.usage = await api("/api/usage"); } catch { /* try again next time */ }
    drawUsage();
    drawPlanLine();
  }
  function planLabel(p) { return { pro: "Pro", max: "Max", free: "Free", guest: "Free" }[p] || "Free"; }
  /** Usage as a ring: how much of this period's credits are used, coloured green → amber → red. */
  function usageState(u) {
    if (!u || !u.ai_ready) return null;
    const limit = u.credits_limit || 0, left = u.credits_left != null ? u.credits_left : limit;
    const used = Math.max(0, limit - left);
    const pct = limit ? Math.min(1, used / limit) : 0;
    const tone = pct >= 0.9 ? "red" : pct >= 0.7 ? "amber" : "ok";
    return { limit, left, used, pct, tone };
  }
  function ringSvg(st) {
    const r = 11, c = 2 * Math.PI * r, p = st ? st.pct : 0;
    return `<svg viewBox="0 0 28 28" class="uring ${st ? st.tone : "idle"}"><circle cx="14" cy="14" r="${r}" class="trk"/>
      <circle cx="14" cy="14" r="${r}" class="val" stroke-dasharray="${(c * Math.max(p, st ? 0.02 : 0)).toFixed(2)} ${c.toFixed(2)}" transform="rotate(-90 14 14)"/></svg>`;
  }
  function drawUsage() {
    const u = S.usage;
    const box = $("#hubUsage");
    if (box) { box.innerHTML = ""; box.hidden = true; }
    const st = usageState(u);
    const p = S.profile || {};
    const name = p.nickname || (p.name || "").split(" ")[0] || (u && u.name) || "You";
    const btn = $("#hubUser");
    if (!btn) return;
    const pro = u && (u.plan === "pro" || u.plan === "max");
    btn.innerHTML = `<span class="avatar">${esc((name || "?").slice(0, 1).toUpperCase())}</span><span class="who"><b>${esc(name)}</b>
      <span class="plan-line ${pro ? "pro" : ""}">${!u ? "Connecting\u2026" : u.guest ? "Not signed in" : `${pro ? svg("crown") : ""}${planLabel(u.plan)} plan`}</span></span>`;
    let ring = $("#hubRing");
    if (!ring) {
      ring = document.createElement("button");
      ring.type = "button";
      ring.id = "hubRing";
      ring.className = "hub-ring";
      btn.after(ring);
      ring.addEventListener("click", (e) => { e.stopPropagation(); usagePop(); });
    }
    ring.innerHTML = ringSvg(st);
    ring.title = st ? `${Math.floor(st.left).toLocaleString()} of ${st.limit.toLocaleString()} credits left` : (u && u.offline ? "Oculiz AI is offline" : "Usage");
    ring.setAttribute("aria-label", ring.title);
    if ($("#hubUsagePop")) usagePop(true);
  }
  /** The usage pop-over above the ring (like Claude's). */
  function usagePop(refresh) {
    let pop = $("#hubUsagePop");
    if (pop && !refresh) { pop.classList.remove("in"); setTimeout(() => pop.remove(), 160); return; }
    const u = S.usage || {}, st = usageState(u);
    const ring = $("#hubRing");
    if (!ring) return;
    if (!pop) {
      pop = document.createElement("div");
      pop.id = "hubUsagePop";
      pop.className = "usage-pop";
      document.body.appendChild(pop);
      const outside = (e) => { if (!pop.contains(e.target) && !ring.contains(e.target)) { close(); } };
      const onKey = (e) => { if (e.key === "Escape") close(); };
      const close = () => { pop.classList.remove("in"); setTimeout(() => pop.remove(), 160);
        document.removeEventListener("mousedown", outside, true); document.removeEventListener("keydown", onKey); };
      setTimeout(() => { document.addEventListener("mousedown", outside, true); document.addEventListener("keydown", onKey); }, 0);
      pop._close = close;
    }
    const pro = u.plan === "pro" || u.plan === "max";
    pop.innerHTML = st ? `
      <div class="up-head"><span class="up-plan ${pro ? "pro" : ""}">${svg(pro ? "crown" : "sparkle")} ${planLabel(u.plan)} plan</span><span class="up-ring">${ringSvg(st)}</span></div>
      <div class="up-num"><b>${Math.floor(st.left).toLocaleString()}</b><span>of ${st.limit.toLocaleString()} credits left</span></div>
      <div class="up-bar ${st.tone}"><i style="width:${(st.pct * 100).toFixed(1)}%"></i></div>
      <div class="up-meta"><span>${Math.round(st.used).toLocaleString()} used ${u.period === "month" ? "this month" : "today"}</span><span>Refills ${until(u.resets_at)}</span></div>
      ${u.daily_cap ? `<div class="up-meta"><span>Today: ${Math.floor(u.daily_left || 0)} of ${u.daily_cap} left</span><span>resets ${until(u.daily_resets_at)}</span></div>` : ""}
      ${window.oculizOwnKeys ? `<p class="up-note">Your own AI keys never use credits.</p>` : ""}
      <div class="up-saved" id="upSaved" hidden></div>
      <div class="up-acts"><button type="button" class="hub-ghost" data-a="usage">Usage details</button>
        ${pro ? `<button type="button" class="hub-ghost" data-a="plans">Plans</button>` : `<button type="button" class="hub-go" data-a="plans">${svg("crown")}<span>Upgrade</span></button>`}</div>`
      : `<div class="up-head"><span class="up-plan">${svg("sparkle")} Oculiz AI</span></div><p class="up-note">${u.offline ? "Oculiz can't reach its server right now." + (window.oculizOwnKeys ? " Your own AI keys still work." : "") : "Checking your credits…"}</p>`;
    pop.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => {
      pop._close();
      if (b.dataset.a === "usage") openUsage(); else openPlans();
    }));
    api("/api/time-saved").then((t) => {
      const box = pop.querySelector("#upSaved");
      if (!box || !t || !t.month_s) return;
      box.hidden = false;
      box.innerHTML = `${svg("clock")}<span>Oculiz saved you <b>${fmtDur(t.month_s)}</b> this month</span>`;
    }).catch(() => {});
    const r = ring.getBoundingClientRect();
    pop.style.left = Math.max(12, Math.min(r.left - 8, window.innerWidth - 300)) + "px";
    pop.style.bottom = window.innerHeight - r.top + 10 + "px";
    requestAnimationFrame(() => pop.classList.add("in"));
  }
  function openUsage() {
    const u = S.usage || {};
    modal(`<div class="hub-modal-head"><div><h3>Your usage</h3><p>Oculiz credits pay for the built-in AI and the studios.${window.oculizOwnKeys ? " Your own AI keys never use credits." : ""}</p></div><button type="button" class="hub-icon" data-close>${svg("x")}</button></div>
      <div class="usage-big"><div><b>${Math.floor(u.credits_left || 0)}</b><span>credits left</span></div><div><b>${u.credits_limit || 0}</b><span>${u.period === "month" ? "per month" : "per day"}</span></div><div><b>${until(u.resets_at)}</b><span>full refill</span></div></div>
      ${u.daily_cap ? `<p class="hub-note">Daily fair use: ${Math.floor(u.daily_left || 0)} of ${u.daily_cap} left today, resets ${until(u.daily_resets_at)}.</p>` : ""}
      <table class="cost-table"><tr><th>What it costs</th><th>Credits</th></tr>
        <tr><td>A question to Oculiz AI</td><td>1</td></tr><tr><td>A question about your screen</td><td>~2</td></tr>
        <tr><td>An image (Image Studio)</td><td>3</td></tr><tr><td>A slide deck</td><td>15</td></tr><tr><td>A website</td><td>20</td></tr>
        ${window.oculizOwnKeys ? "<tr><td>Anything using your own AI key</td><td>0</td></tr>" : ""}</table>
      <div class="hub-modal-actions"><button type="button" class="hub-ghost" data-close>Close</button>${u.plan === "pro" || u.plan === "max" ? "" : `<button type="button" class="hub-go" id="usPlans">${svg("crown")}<span>See plans</span></button>`}</div>`,
    (m, close) => $("#usPlans", m)?.addEventListener("click", () => { close(); openPlans(); }));
  }
  function openPlans() {
    const cur = (S.usage && S.usage.plan) || "free";
    const plans = [
      { id: "free", name: "Free", price: "₹0", sub: "forever", feats: ["20 credits every day", "Companion, voice and screen help", "Image Studio, Slides, Websites", ...(window.oculizOwnKeys ? ["Use your own AI keys, unlimited"] : [])] },
      { id: "pro", name: "Pro", price: "₹499", sub: "/month · $8 outside India", hot: true, feats: ["2,000 credits a month", "Connect Apps: Gmail, Calendar, Slack, Notion and 80+", "Stronger AI models", "HD images, everything in Free"] },
      { id: "max", name: "Max", price: "₹1,499", sub: "/month · $24 outside India", feats: ["7,000 credits a month", "Video Studio", "Premium models (Claude, GPT)", "Priority speed, everything in Pro"] },
    ];
    modal(`<div class="hub-modal-head"><div><h3>Choose your Oculiz</h3><p>Every plan includes the companion and voice${window.oculizOwnKeys ? " and all your own AI keys" : ""} at no extra cost.</p></div><button type="button" class="hub-icon" data-close>${svg("x")}</button></div>
      <div class="plans">${plans.map((p) => `<div class="plan ${p.hot ? "hot" : ""} ${p.id === cur || (cur === "guest" && p.id === "free") ? "current" : ""}">
        ${p.hot ? '<span class="plan-badge">Most popular</span>' : ""}<h4>${p.name}</h4><div class="price"><b>${p.price}</b><span>${p.sub}</span></div>
        <ul>${p.feats.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>
        <button type="button" class="${p.id === "free" ? "hub-ghost" : "hub-go"}" disabled>${p.id === cur || (cur === "guest" && p.id === "free") ? "Your plan" : p.id === "free" ? "Included" : "Opening soon"}</button></div>`).join("")}</div>
      <p class="hub-note">Payments open soon. Annual plans will include two months free. Credit packs: ₹249 for 1,000.</p>`, (m) => m.querySelector(".hub-modal").classList.add("wide"));
  }
  function userMenu() {
    const u = S.usage || {};
    const btn = $("#hubUser");
    let menu = $("#hubUserMenu");
    if (menu) { menu.remove(); return; }
    menu = document.createElement("div");
    menu.id = "hubUserMenu";
    menu.className = "hub-menu";
    menu.innerHTML = `
      <button type="button" data-a="account">${svg("chat")} Account &amp; profile</button>
      <button type="button" data-a="usage">${svg("chart")} Usage &amp; credits</button>
      <button type="button" data-a="plans">${svg("crown")} Plans</button>
      <button type="button" data-a="settings">${svg("gear")} Settings</button>
      <button type="button" data-a="tour">${svg("sparkle")} Take the tour again</button>
      <div class="sep"></div>
      ${u.guest ? `<button type="button" data-a="signin">${svg("open")} Sign in or create account</button>` : `<button type="button" data-a="signout">${svg("open")} Sign out</button>`}`;
    document.body.appendChild(menu);
    const r = btn.getBoundingClientRect();
    menu.style.left = r.left + "px";
    menu.style.bottom = window.innerHeight - r.top + 8 + "px";
    const close = () => { menu.remove(); document.removeEventListener("mousedown", outside, true); };
    const outside = (e) => { if (!menu.contains(e.target) && !btn.contains(e.target)) close(); };
    setTimeout(() => document.addEventListener("mousedown", outside, true), 0);
    menu.addEventListener("click", async (e) => {
      const a = e.target.closest("button")?.dataset.a;
      if (!a) return;
      close();
      if (a === "account") app()?.openSettings("account");
      else if (a === "usage") openUsage();
      else if (a === "plans") openPlans();
      else if (a === "settings") app()?.openSettings();
      else if (a === "tour") window.OculizOnboarding?.tour();
      else if (a === "signin") window.OculizOnboarding?.auth("signin");
      else if (a === "signout") {
        if (!(await window.oculizDialog.confirm({ title: "Sign out of Oculiz?", message: "You'll be signed out on this PC. Your chats and Library stay on this PC. Sign in again any time to pick up where you left off.", confirmText: "Sign out" }))) return;
        await fetch("/api/oculiz/signout", { method: "POST" });
        app()?.startNewChat();
        S.usage = null;
        drawUsage();
        window.OculizOnboarding?.requireSignIn("signin");
        try { window.__TAURI__?.event?.emit("oc:settings", {}); } catch (e) { /* not in the app */ }
      }
    });
  }

  async function loadProfile() {
    try { const d = await api("/api/oculiz/profile?refresh=false"); S.profile = d.profile || {}; } catch { S.profile = {}; }
  }

  // ----------------------------------------------------------- public
  window.oculizHub = {
    open, toggleSidebar, onView, refreshHome, refreshUsage, openPlans, openUsage, renderMemory,
    isPro: () => !!(S.usage && (S.usage.pro || S.usage.plan === "pro" || S.usage.plan === "max")),
    chatContext: () => ({ ...S.ctx }),
    clearChatContext: () => setCtx({}),
    onConversations(list) { S.conversations = list || []; },
    onConversationCreated(id) {
      if (S.ctx.project_id) api(`/api/projects/${S.ctx.project_id}/chats`, { method: "POST", body: { conversation_id: id } }).catch(() => {});
    },
    onConversationOpened(id) {
      const p = S.projects.find((x) => x.conversation_ids.includes(id));
      setCtx(p ? { project_id: p.id, project_name: p.name } : {});
    },
    async profileChanged() { await loadProfile(); drawUsage(); refreshHome(); },
    toast,
  };

  // ----------------------------------------------------------- search chats
  let searchSeq = 0;
  function openSearch() {
    const back = $("#searchBack");
    if (!back) return;
    back.hidden = false;
    requestAnimationFrame(() => back.classList.add("open"));
    const q = $("#searchQ");
    q.value = "";
    runSearch("");
    setTimeout(() => q.focus(), 30);
  }
  function closeSearch() {
    const back = $("#searchBack");
    back.classList.remove("open");
    setTimeout(() => (back.hidden = true), 160);
  }
  async function runSearch(text) {
    const seq = ++searchSeq;
    const host = $("#searchResults");
    let rows = [];
    try { rows = await api("/api/conversations/search?q=" + encodeURIComponent(text)); } catch { /* offline */ }
    if (seq !== searchSeq) return;
    const words = text.toLowerCase().split(/\s+/).filter(Boolean);
    const mark = (str) => {
      let out = esc(str);
      for (const w of words) out = out.replace(new RegExp("(" + w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi"), "<mark>$1</mark>");
      return out;
    };
    host.innerHTML = rows.length ? rows.slice(0, 30).map((r, i) => `
      <button type="button" class="search-row${i === 0 ? " on" : ""}" data-id="${esc(r.id)}">
        ${svg("chat")}<span><b>${mark(r.title)}</b>${r.snippet ? `<small>${mark(r.snippet)}</small>` : ""}</span>
        <em>${esc(fmtWhen(r.updated_at))}</em></button>`).join("")
      : `<div class="search-empty">${text ? "No chats match that." : "Your chats will show up here."}</div>`;
  }
  function wireSearch() {
    const back = $("#searchBack");
    if (!back) return;
    const q = $("#searchQ");
    let t = 0;
    q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => runSearch(q.value.trim()), 120); });
    back.addEventListener("mousedown", (e) => { if (e.target === back) closeSearch(); });
    $("#searchResults").addEventListener("click", (e) => {
      const r = e.target.closest(".search-row");
      if (!r) return;
      closeSearch();
      app()?.loadConversation(r.dataset.id);
    });
    q.addEventListener("keydown", (e) => {
      const rows = [...$("#searchResults").querySelectorAll(".search-row")];
      const cur = rows.findIndex((r) => r.classList.contains("on"));
      if (e.key === "Escape") { e.preventDefault(); closeSearch(); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const next = rows[Math.max(0, Math.min(rows.length - 1, cur + (e.key === "ArrowDown" ? 1 : -1)))];
        rows.forEach((r) => r.classList.toggle("on", r === next));
        next?.scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter" && rows[cur]) { e.preventDefault(); rows[cur].click(); }
    });
  }

  function init() {
    wireSearch();
    // Animations only while this window is in use (see hub.css).
    const syncFocus = () => document.body.classList.toggle("app-blurred", !document.hasFocus() || document.hidden);
    window.addEventListener("focus", syncFocus);
    window.addEventListener("blur", syncFocus);
    document.addEventListener("visibilitychange", syncFocus);
    syncFocus();
    ensureViews();
    setCollapsed(store.get("sidebar_collapsed", window.innerWidth < 900));
    document.querySelectorAll(".hub-nav-item").forEach((b) => b.addEventListener("click", () => open(b.dataset.go)));
    $("#hubUser")?.addEventListener("click", userMenu);
    $("#sideBrand")?.addEventListener("click", () => open("chat"));
    $("#sideCollapse")?.addEventListener("click", () => setCollapsed(true));
    $("#sideReopen")?.addEventListener("click", () => setCollapsed(false));
    $("#sideSearch")?.addEventListener("click", openSearch);
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openSearch(); }
    });
    loadProfile().then(() => { drawUsage(); refreshHome(); });
    loadProjects();
    refreshUsage();
    setInterval(refreshUsage, 60000);
    // A finished answer may have spent credits: refresh the card shortly after.
    document.addEventListener("click", (e) => { if (e.target.closest("#sendBtn")) setTimeout(refreshUsage, 6000); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
