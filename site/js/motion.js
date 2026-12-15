/* ==========================================================================
   Oculiz site: movement. Nothing on the page depends on this file.
   ========================================================================== */
(function () {
  'use strict';
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const mouse = matchMedia('(hover: hover) and (pointer: fine)').matches;
  const clamp = (v) => Math.max(0, Math.min(1, v));

  /* ---------- things that arrive as they are reached ---------- */
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver((es) => es.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); }
    }), { threshold: 0.14, rootMargin: '0px 0px -7% 0px' });

    // headings: each line rises out of its own slot
    $$('h2').forEach((h) => {
      h.innerHTML = h.innerHTML.split(/<br\s*\/?>/i).map((part) => '<span class="ln"><span>' + part + '</span></span>').join(' ');
      h.classList.add('lines'); io.observe(h);
    });
    $$('.talk').forEach((el) => { el.classList.add('wait'); io.observe(el); });
    $$('.head .lead, .join .lead, .duo article, .traits > div, .rule-row:not(.rule-head), .promises li, .switcher, .rosters > div, .instead')
      .forEach((el) => {
        // neighbours follow one another instead of arriving as a block
        const place = Array.prototype.indexOf.call(el.parentNode.children, el);
        if (el.matches('.traits > div, .rule-row, .promises li, .rosters > div, .duo article')) el.style.setProperty('--d', (place % 3) * 0.1 + 's');
        el.classList.add('rise'); io.observe(el);
      });

    /* which part of the page you are in, shown in the header */
    const links = $$('.links a');
    const where = new IntersectionObserver((es) => es.forEach((e) => {
      const a = links.find((l) => l.getAttribute('href') === '#' + e.target.id);
      if (a) a.classList.toggle('here', e.isIntersecting);
    }), { rootMargin: '-45% 0px -54% 0px' });
    links.forEach((a) => { const s = $(a.getAttribute('href')); if (s) where.observe(s); });
  }

  /* ---------- tied to the scroll ---------- */
  const sheets = $$('main > .paper, main > .privacy');
  sheets.forEach((s) => s.classList.add('sheet'));
  const ring = $('.hero-ring'), shot = $('.app img');
  let queued = false;
  const draw = () => {
    queued = false;
    const vh = innerHeight;
    sheets.forEach((s) => s.style.setProperty('--s', clamp((s.getBoundingClientRect().top - vh * 0.2) / (vh * 0.7)).toFixed(3)));
    if (ring && scrollY < vh * 1.5) ring.style.setProperty('--py', (scrollY * 0.22).toFixed(1) + 'px');
    if (shot) shot.style.setProperty('--t', clamp((shot.parentNode.getBoundingClientRect().top - vh * 0.25) / (vh * 0.7)).toFixed(3));
  };
  const ask = () => { if (!queued) { queued = true; requestAnimationFrame(draw); } };
  addEventListener('scroll', ask, { passive: true });
  addEventListener('resize', ask, { passive: true });
  draw();

  /* ---------- questions open smoothly ---------- */
  $$('.faq details').forEach((d) => {
    const head = $('summary', d);
    let anim = null, closing = false;
    head.addEventListener('click', (e) => {
      if (!d.animate) return;
      e.preventDefault();
      const from = d.offsetHeight;
      if (anim) anim.cancel();
      const opening = !d.open || closing;
      closing = !opening;
      if (opening) d.open = true;
      const to = opening ? d.offsetHeight : head.offsetHeight + (d.offsetHeight - d.clientHeight);
      d.style.overflow = 'hidden';
      anim = d.animate([{ height: from + 'px' }, { height: to + 'px' }], { duration: 420, easing: 'cubic-bezier(0.16, 1, 0.3, 1)' });
      anim.onfinish = () => { if (closing) d.open = false; closing = false; d.style.overflow = ''; anim = null; };
    });
  });

  if (!mouse) return;

  /* ---------- the grid on the first screen lights up under the pointer ---------- */
  const hero = $('.hero'), grid = $('#heroGrid');
  if (hero && grid) {
    let tx = 0, ty = 0, x = 0, y = 0, running = false, started = false;
    const follow = () => {
      x += (tx - x) * 0.18; y += (ty - y) * 0.18;
      grid.style.setProperty('--gx', x.toFixed(0) + 'px');
      grid.style.setProperty('--gy', y.toFixed(0) + 'px');
      if (Math.abs(tx - x) + Math.abs(ty - y) > 0.6) requestAnimationFrame(follow); else running = false;
    };
    hero.addEventListener('pointermove', (e) => {
      const r = grid.getBoundingClientRect();
      tx = e.clientX - r.left; ty = e.clientY - r.top;
      if (!started) { x = tx; y = ty; started = true; }
      if (!running) { running = true; requestAnimationFrame(follow); }
    }, { passive: true });
  }

  /* ---------- the main button leans toward you ---------- */
  $$('.btn-mint').forEach((b) => {
    b.addEventListener('pointermove', (e) => {
      const r = b.getBoundingClientRect();
      b.style.setProperty('--mx', ((e.clientX - r.left - r.width / 2) * 0.08).toFixed(1) + 'px');
      b.style.setProperty('--my', ((e.clientY - r.top - r.height / 2) * 0.18).toFixed(1) + 'px');
    });
    b.addEventListener('pointerleave', () => { b.style.removeProperty('--mx'); b.style.removeProperty('--my'); });
  });
})();
