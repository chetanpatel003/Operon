/* ==========================================================================
   Oculiz site: waitlist signup
   A plain email signup. Where the emails go is set in js/config.js:
     - waitlistEndpoint set: each sign-up goes to Oculiz's own server, which
       keeps it and adds it to the team's waitlist sheet (time, approximate
       location from the connection, platform and device).
     - opened from your own computer (file:// or localhost) with no endpoint:
       preview mode, the email is only kept in this browser.
     - otherwise: a pre-filled email to fallbackEmail opens, so nothing is lost.
   ========================================================================== */
(function () {
  'use strict';

  const cfg = window.OCULIZ_CONFIG || {};
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

  const isLocalHost = ['localhost', '127.0.0.1', '', '[::1]'].includes(location.hostname);
  const ENDPOINT = (cfg.waitlistEndpoint || '').trim();
  const MODE = ENDPOINT ? 'remote' : (isLocalHost ? 'local' : 'mailto');
  const KEY = 'oculiz_waitlist_email';
  const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
  const DISPOSABLE = new Set(['mailinator.com', 'guerrillamail.com', 'guerrillamail.net', '10minutemail.com', 'tempmail.com', 'temp-mail.org', 'yopmail.com', 'trashmail.com', 'sharklasers.com', 'getnada.com', 'throwawaymail.com', 'maildrop.cc', 'dispostable.com', 'fakeinbox.com']);

  // Nothing is remembered in the browser: "You're on the list" shows right
  // after joining, and a reload or a later visit shows the normal page again
  // (duplicates are handled by the waitlist sheet itself). Clear what older
  // versions of this page saved.
  try { localStorage.removeItem(KEY); } catch (e) { /* storage blocked */ }

  let toastTimer;
  function toast(msg) {
    const t = $('#toast'); if (!t) return;
    t.textContent = msg; t.classList.add('show');
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), 2600);
  }

  function validate(email) {
    if (email.length > 254 || !EMAIL_RE.test(email)) return 'Enter a valid email so we can send your invite.';
    if (DISPOSABLE.has(email.slice(email.lastIndexOf('@') + 1).toLowerCase())) return 'Please use a permanent email address.';
    return '';
  }

  /* ---------- Where this visit came from ---------- */
  const qs = new URLSearchParams(location.search);
  const UTM_SOURCE = (qs.get('utm_source') || qs.get('ref') || '').trim();
  const CAMPAIGN = [qs.get('utm_campaign'), qs.get('utm_medium')].filter(Boolean).join(' / ');
  const REFERRER = (() => {
    try { return document.referrer && new URL(document.referrer).host !== location.host ? document.referrer : ''; } catch (e) { return ''; }
  })();
  const UA = navigator.userAgent || '';

  // Platform: the campaign tag if the link had one, else the app's in-app
  // browser, else the site that linked here.
  const PLATFORMS = [
    [/^(x|twitter|tw)$/i, /(^|\.)(x\.com|twitter\.com|t\.co)$/i, /Twitter/i, 'X'],
    [/^(instagram|ig|insta)$/i, /(^|\.)instagram\.com$/i, /Instagram/i, 'Instagram'],
    [/^(facebook|fb|meta)$/i, /(^|\.)(facebook\.com|fb\.com|fb\.me)$/i, /FBAN|FBAV|FB_IAB/i, 'Facebook'],
    [/^(linkedin|li)$/i, /(^|\.)(linkedin\.com|lnkd\.in)$/i, /LinkedInApp/i, 'LinkedIn'],
    [/^(threads)$/i, /(^|\.)threads\.(net|com)$/i, /Barcelona/i, 'Threads'],
    [/^(whatsapp|wa)$/i, /(^|\.)(whatsapp\.com|wa\.me)$/i, /WhatsApp/i, 'WhatsApp'],
    [/^(youtube|yt)$/i, /(^|\.)(youtube\.com|youtu\.be)$/i, null, 'YouTube'],
    [/^(reddit)$/i, /(^|\.)reddit\.com$/i, null, 'Reddit'],
    [/^(tiktok)$/i, /(^|\.)tiktok\.com$/i, /musical_ly|TikTok|BytedanceWebview/i, 'TikTok'],
    [/^(snapchat|snap)$/i, /(^|\.)snapchat\.com$/i, /Snapchat/i, 'Snapchat'],
    [/^(telegram|tg)$/i, /(^|\.)(t\.me|telegram\.org)$/i, /Telegram/i, 'Telegram'],
    [/^(discord)$/i, /(^|\.)discord(app)?\.com$/i, null, 'Discord'],
    [/^(producthunt|ph)$/i, /(^|\.)producthunt\.com$/i, null, 'Product Hunt'],
    [/^(hackernews|hn)$/i, /(^|\.)news\.ycombinator\.com$/i, null, 'Hacker News'],
    [/^(google)$/i, /(^|\.)google\.[a-z.]+$/i, null, 'Google'],
    [/^(bing)$/i, /(^|\.)bing\.com$/i, null, 'Bing'],
    [/^(chatgpt|openai)$/i, /(^|\.)chatgpt\.com$/i, null, 'ChatGPT'],
    [/^(email|newsletter|mail)$/i, /(^|\.)(mail\.google\.com|outlook\.(live|office)\.com)$/i, null, 'Email'],
  ];
  const PLATFORM = (() => {
    let host = '';
    try { host = REFERRER ? new URL(REFERRER).hostname.replace(/^www\.|^m\.|^l\.|^lm\./, '') : ''; } catch (e) { /* bad referrer */ }
    for (const p of PLATFORMS) if (UTM_SOURCE && p[0].test(UTM_SOURCE)) return p[3];
    if (UTM_SOURCE) return UTM_SOURCE.slice(0, 40);
    for (const [, , app, name] of PLATFORMS) if (app && app.test(UA)) return name;
    for (const [, site, , name] of PLATFORMS) if (host && site.test(host)) return name;
    return host || 'Direct';
  })();

  const DEVICE = (() => {
    const os = /iPhone/.test(UA) ? 'iPhone' : /iPad/.test(UA) ? 'iPad' : /Android/.test(UA) ? (/Mobile/.test(UA) ? 'Android phone' : 'Android tablet')
      : /Windows/.test(UA) ? 'Windows' : /Mac OS X|Macintosh/.test(UA) ? 'Mac' : /CrOS/.test(UA) ? 'ChromeOS' : /Linux/.test(UA) ? 'Linux' : 'Other';
    const browser = /Edg\//.test(UA) ? 'Edge' : /OPR\/|Opera/.test(UA) ? 'Opera' : /SamsungBrowser/.test(UA) ? 'Samsung Internet'
      : /Firefox\/|FxiOS/.test(UA) ? 'Firefox' : /Chrome\/|CriOS/.test(UA) ? 'Chrome' : /Safari\//.test(UA) ? 'Safari' : '';
    return browser ? `${os} · ${browser}` : os;
  })();

  // The visitor's time zone (their approximate location is worked out by
  // Oculiz's server from the connection; the page calls no other service).
  function timeZone() {
    try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return ''; }
  }

  /* ---------- Name and platform ---------- */
  const OS_LABEL = { windows: 'Windows', mac: 'Mac' };
  function cleanName(v) { return String(v || '').replace(/\s+/g, ' ').trim(); }
  function nameProblem(name) {
    if (!name) return 'Tell us your name so we know who to invite.';
    if (name.length > 80 || /https?:|www\.|@/i.test(name)) return 'Please enter just your name.';
    return '';
  }
  function chosenOs(form) {
    const r = $('input[name="os"]:checked', form);
    return r ? r.value : '';
  }
  // Start with the platform they're browsing on (they can change it).
  const GUESS = /Windows/.test(UA) ? 'windows' : /Mac OS X|Macintosh/.test(UA) && !/iPhone|iPad/.test(UA) ? 'mac' : '';
  if (GUESS) $$('.wl-form input[name="os"][value="' + GUESS + '"]').forEach((r) => { r.checked = true; });

  async function submitEmail(email, source, honeypot, name, os) {
    if (MODE === 'remote') {
      const payload = {
        email, name, os, source, hp: honeypot || '',
        location: { timezone: timeZone() }, platform: PLATFORM, device: DEVICE,
        referrer: REFERRER, campaign: CAMPAIGN,
      };
      // text/plain keeps this a "simple" request (no CORS preflight).
      const res = await fetch(ENDPOINT, { method: 'POST', headers: { 'Content-Type': 'text/plain;charset=utf-8' }, body: JSON.stringify(payload) });
      let data = null;
      try { data = await res.json(); } catch (e) { /* not JSON */ }
      if (!res.ok || !data || data.ok === false) {
        const detail = data && typeof data.detail === 'string' && data.detail ? data.detail : 'Something went wrong. Please try again.';
        throw Object.assign(new Error(detail), { status: res.status || 400 });
      }
    }
  }

  function showDone(slot, email, name, os) {
    const form = $('form', slot), micro = $('.micro', slot);
    if (form) form.remove();
    if (micro) micro.remove();
    if ($('.wl-done', slot)) return;
    slot.insertAdjacentHTML('afterbegin',
      '<div class="wl-done" role="status"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#i-check"/></svg>' +
      '<div><b></b><span>We’ll email <em></em> when Oculiz for <i></i> is ready for you.</span></div></div>');
    const first = (name || '').split(' ')[0];
    $('.wl-done b', slot).textContent = first ? `You’re on the list, ${first}.` : 'You’re on the list.';
    $('.wl-done em', slot).textContent = email;
    $('.wl-done i', slot).textContent = OS_LABEL[os] || 'your computer';
  }

  function showError(form, text) {
    const msg = $('.wl-msg', form); if (msg) msg.textContent = text;
    form.classList.remove('is-error'); void form.offsetWidth; form.classList.add('is-error');
  }

  $$('.wl-slot').forEach((slot) => {
    const form = $('form', slot); if (!form) return;
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const nameInput = $('input[name="name"]', form), name = cleanName(nameInput ? nameInput.value : '');
      const input = $('input[type="email"]', form), email = input.value.trim();
      const os = chosenOs(form);
      const np = nameProblem(name);
      if (np) { showError(form, np); nameInput.focus(); return; }
      const problem = validate(email);
      if (problem) { showError(form, problem); input.focus(); return; }
      if (!os) { showError(form, 'Choose Windows or Mac.');const r = $('input[name="os"]', form); if (r) r.focus(); return; }
      form.classList.remove('is-error'); $('.wl-msg', form).textContent = '';

      if (MODE === 'mailto') {
        location.href = `mailto:${cfg.fallbackEmail || ''}?subject=${encodeURIComponent('Oculiz waitlist')}&body=${encodeURIComponent(`Please add me to the Oculiz waitlist.\nName: ${name}\nEmail: ${email}\nFor: ${OS_LABEL[os]}`)}`;
        toast('Opening your email app to confirm your spot…');
        return;
      }
      form.classList.add('is-busy');
      try {
        // The hidden bot trap. Its name means nothing to a browser, so autofill
        // leaves it alone; and the server keeps a sign-up even if it is filled.
        const trap = $('input[name="hp_check"]', form);
        await submitEmail(email, slot.dataset.slot || '', trap ? trap.value : '', name, os);
        // both forms (hero and bottom) switch to the confirmation
        $$('.wl-slot').forEach((s) => showDone(s, email, name, os));
        toast('You’re on the list');
      } catch (err) {
        form.classList.remove('is-busy');
        showError(form, err.status ? err.message : (err instanceof TypeError ? 'Couldn’t reach the waitlist right now. Please try again in a moment.' : err.message));
      }
    });
  });
})();
