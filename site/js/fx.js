/* ==========================================================================
   Oculiz site: motion & interaction layer
   intro curtain · split-text reveals · scroll reveals · hero parallax ·
   magnetic buttons · spotlight cards · cursor glow · particle dust
   ========================================================================== */
(function () {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fine = matchMedia('(pointer: fine)').matches;
  const root = document.documentElement;
  const body = document.body;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  let readyResolve;
  const ready = new Promise((r) => (readyResolve = r));
  window.Oculiz = { reduce, fine, ready };

  /* ---------- Split headings into masked words ---------- */
  $$('[data-split]').forEach((el) => {
    const lines = $$('.line', el);
    const targets = lines.length ? lines : [el];
    if (!el.getAttribute('aria-label')) el.setAttribute('aria-label', el.textContent.trim().replace(/\s+/g, ' '));
    let i = 0;
    targets.forEach((t) => {
      const words = t.textContent.trim().split(/\s+/);
      t.innerHTML = words.map((w) => `<span class="w" aria-hidden="true"><span class="wi" style="--i:${i++}">${w}</span></span>`).join(' ');
    });
  });

  /* ---------- Reveal on scroll (starts once the intro is done) ---------- */
  function startReveals() {
    const targets = $$('.reveal, [data-split]');
    if (reduce || !('IntersectionObserver' in window)) {
      targets.forEach((t) => t.classList.add('is-in'));
      return;
    }
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target); }
      });
    }, { threshold: 0.14, rootMargin: '0px 0px -6% 0px' });
    targets.forEach((t) => io.observe(t));
  }

  /* ---------- Intro: ring ignites, wordmark wipes in, curtain lifts ---------- */
  async function intro() {
    const pre = $('#preloader');
    let seen = false;
    try { seen = sessionStorage.getItem('oculiz_intro') === '1'; } catch (e) { /* storage blocked */ }
    if (!pre || reduce || seen) {
      if (pre) pre.remove();
      body.classList.remove('is-loading');
      startReveals(); readyResolve();
      return;
    }
    await Promise.all([wait(2100), Promise.race([document.fonts ? document.fonts.ready : wait(0), wait(1600)])]);
    try { sessionStorage.setItem('oculiz_intro', '1'); } catch (e) { /* ignore */ }
    pre.classList.add('done');
    body.classList.remove('is-loading');
    await wait(420);
    startReveals(); readyResolve();
    await wait(900);
    pre.remove();
  }

  /* ---------- Scroll: progress, header, ring-to-top, sticky CTA, hero parallax ---------- */
  const header = $('#siteHeader');
  const ringTop = $('#ringTop');
  const sticky = $('#stickyCta');
  const hero = $('.hero');
  const waitlist = $('#waitlist');
  const pointer = { x: 0, y: 0, tx: 0, ty: 0 };
  let scrollQueued = false;

  function onScroll() {
    scrollQueued = false;
    const max = root.scrollHeight - innerHeight;
    root.style.setProperty('--p', (max > 0 ? clamp(scrollY / max, 0, 1) : 0).toFixed(4));
    $('#scrollBar').style.setProperty('--p', root.style.getPropertyValue('--p'));
    header.classList.toggle('scrolled', scrollY > 24);
    if (ringTop) ringTop.classList.toggle('show', scrollY > 520);
    if (sticky) {
      const r = waitlist.getBoundingClientRect();
      const inCta = r.top < innerHeight * 0.85 && r.bottom > 0;
      sticky.classList.toggle('show', scrollY > innerHeight * 0.7 && !inCta);
    }
  }
  addEventListener('scroll', () => { if (!scrollQueued) { scrollQueued = true; requestAnimationFrame(onScroll); } }, { passive: true });
  onScroll();

  /* ---------- Hero ring: pointer + scroll parallax ---------- */
  const ringWrap = $('#ringWrap');
  const glowEls = $$('.hero-stage .glow');
  if (ringWrap && !reduce) {
    if (fine && hero) {
      hero.addEventListener('pointermove', (e) => {
        pointer.tx = (e.clientX / innerWidth - 0.5) * 2;
        pointer.ty = (e.clientY / innerHeight - 0.5) * 2;
      });
      hero.addEventListener('pointerleave', () => { pointer.tx = 0; pointer.ty = 0; });
    }
    (function loop() {
      pointer.x += (pointer.tx - pointer.x) * 0.06;
      pointer.y += (pointer.ty - pointer.y) * 0.06;
      const t = clamp(scrollY / innerHeight, 0, 1.2);
      ringWrap.style.setProperty('--rx', (pointer.x * 26).toFixed(2) + 'px');
      ringWrap.style.setProperty('--ry', (pointer.y * 18 + t * 70).toFixed(2) + 'px');
      ringWrap.style.setProperty('--rs', (1 - t * 0.14).toFixed(3));
      glowEls.forEach((g, i) => { g.style.translate = `${(-pointer.x * (14 + i * 10)).toFixed(1)}px ${(-pointer.y * (10 + i * 8)).toFixed(1)}px`; });
      requestAnimationFrame(loop);
    })();
  }

  /* ---------- Cursor glow ---------- */
  const glow = $('#cursorGlow');
  if (glow && fine && !reduce) {
    let gx = innerWidth / 2, gy = innerHeight / 2, tx = gx, ty = gy;
    addEventListener('pointermove', (e) => { tx = e.clientX; ty = e.clientY; glow.style.opacity = '1'; }, { passive: true });
    document.addEventListener('pointerleave', () => { glow.style.opacity = '0'; });
    (function loop() {
      gx += (tx - gx) * 0.12; gy += (ty - gy) * 0.12;
      glow.style.transform = `translate3d(${gx}px, ${gy}px, 0)`;
      requestAnimationFrame(loop);
    })();
  }

  /* ---------- Magnetic buttons ---------- */
  if (fine && !reduce) {
    $$('.magnetic').forEach((el) => {
      el.addEventListener('pointermove', (e) => {
        const r = el.getBoundingClientRect();
        const dx = e.clientX - (r.left + r.width / 2);
        const dy = e.clientY - (r.top + r.height / 2);
        el.style.transform = `translate(${(dx * 0.22).toFixed(1)}px, ${(dy * 0.32).toFixed(1)}px)`;
      });
      el.addEventListener('pointerleave', () => { el.style.transform = ''; });
    });
  }

  /* ---------- Spotlight cards (bento) ---------- */
  $$('.spot-card').forEach((el) => {
    el.addEventListener('pointermove', (e) => {
      const r = el.getBoundingClientRect();
      el.style.setProperty('--mx', (e.clientX - r.left).toFixed(0) + 'px');
      el.style.setProperty('--my', (e.clientY - r.top).toFixed(0) + 'px');
    });
  });

  /* ---------- Screenshot fan: gentle 3D tilt on the hero screenshot ---------- */
  const fan = $('.fan');
  const centerWin = $('.w-center');
  if (fan && centerWin && fine && !reduce) {
    let settle;
    fan.addEventListener('pointermove', (e) => {
      clearTimeout(settle);
      centerWin.classList.add('is-tilting');
      const r = fan.getBoundingClientRect();
      const nx = (e.clientX - r.left) / r.width - 0.5;
      const ny = (e.clientY - r.top) / r.height - 0.5;
      centerWin.style.setProperty('--ty', (nx * 7).toFixed(2) + 'deg');
      centerWin.style.setProperty('--tx', (-ny * 5).toFixed(2) + 'deg');
    });
    fan.addEventListener('pointerleave', () => {
      centerWin.style.setProperty('--ty', '0deg');
      centerWin.style.setProperty('--tx', '0deg');
      // drop the 3D transform once it has eased back, so the screenshot rasterises crisply at rest
      settle = setTimeout(() => centerWin.classList.remove('is-tilting'), 900);
    });
  }

  /* ---------- Hero floating cards: cycle the routed model + live state ---------- */
  const routeLine = $('.route-line');
  if (routeLine && !reduce) {
    const models = [['Claude', 'writing & analysis'], ['Gemini', 'long documents'], ['Perplexity', 'live research'], ['GPT', 'code & debugging'], ['DeepSeek', 'step-by-step reasoning']];
    const live = $('.fc-live-text');
    const states = ['Listening', 'Thinking', 'Speaking'];
    let m = 0, s = 0;
    setInterval(() => {
      routeLine.classList.add('swap');
      setTimeout(() => {
        m = (m + 1) % models.length;
        $('#routeModel').textContent = models[m][0];
        $('#routeWhy').textContent = models[m][1];
        routeLine.classList.remove('swap');
      }, 360);
    }, 2800);
    setInterval(() => { s = (s + 1) % states.length; if (live) live.textContent = states[s]; }, 2300);
  }

  /* ---------- FAQ: one open at a time ---------- */
  $$('.faq details').forEach((d) => d.addEventListener('toggle', () => {
    if (d.open) $$('.faq details').forEach((o) => { if (o !== d) o.open = false; });
  }));

  /* ---------- Ambient dust ---------- */
  const canvas = $('#dust');
  if (canvas && !reduce) {
    const ctx = canvas.getContext('2d');
    let w = 0, h = 0, dpr = 1, parts = [];
    const make = () => ({
      x: Math.random() * w, y: Math.random() * h, r: Math.random() * 1.5 + 0.4,
      vy: -(Math.random() * 0.22 + 0.04), vx: (Math.random() - 0.5) * 0.08,
      a: Math.random() * 0.5 + 0.1, tw: Math.random() * Math.PI * 2, ts: Math.random() * 0.02 + 0.005,
    });
    const resize = () => {
      dpr = Math.min(devicePixelRatio || 1, 2);
      w = innerWidth; h = innerHeight;
      canvas.width = w * dpr; canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      parts = Array.from({ length: w < 720 ? 26 : 64 }, make);
    };
    resize();
    addEventListener('resize', resize);
    (function frame() {
      if (!document.hidden) {
        ctx.clearRect(0, 0, w, h);
        for (const p of parts) {
          p.x += p.vx; p.y += p.vy; p.tw += p.ts;
          if (p.y < -4) { p.y = h + 4; p.x = Math.random() * w; }
          const a = p.a * (0.55 + 0.45 * Math.sin(p.tw));
          ctx.beginPath();
          ctx.fillStyle = `rgba(124,255,206,${a.toFixed(3)})`;
          ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      requestAnimationFrame(frame);
    })();
  }

  intro();
})();
