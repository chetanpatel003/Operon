/* ==========================================================================
   Oculiz site: page behaviour. The waitlist is separate (waitlist.js).
   ========================================================================== */
(function () {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const narrow = matchMedia('(max-width: 980px)');
  const Stage = window.OculizStage;

  /* Run `fn` once, the first time `el` is on screen. */
  function whenSeen(el, fn, threshold) {
    if (!('IntersectionObserver' in window)) { fn(); return; }
    const io = new IntersectionObserver((es) => {
      if (es.some((e) => e.isIntersecting)) { io.disconnect(); fn(); }
    }, { threshold: threshold || 0.35 });
    io.observe(el);
  }

  /* ---------- hero: four things to say ---------- */
  const heroEl = $('#heroStage');
  if (heroEl && Stage) {
    const hero = new Stage(heroEl);
    const tabs = $$('.says button');
    let timer = 0, touched = false, visible = true;
    const show = (name) => {
      clearTimeout(timer);
      tabs.forEach((t) => t.setAttribute('aria-selected', String(t.dataset.scene === name)));
      hero.play(name);
    };
    const nextAfter = (name) => tabs[(tabs.findIndex((t) => t.dataset.scene === name) + 1) % tabs.length].dataset.scene;
    hero.done = (name) => {
      // plays through on its own until someone picks a line themselves
      if (touched || still) return;
      clearTimeout(timer);
      timer = setTimeout(function step() {
        if (!visible || document.hidden) { timer = setTimeout(step, 1000); return; }
        show(nextAfter(name));
      }, 3400);
    };
    tabs.forEach((t) => t.addEventListener('click', () => { touched = true; show(t.dataset.scene); }));
    if ('IntersectionObserver' in window) new IntersectionObserver((es) => { visible = es[0].isIntersecting; }).observe(heroEl);
    show('look');
  }

  /* ---------- six kinds of help ---------- */
  const talents = $$('#talents li');
  const helpEl = $('#helpStage');
  if (talents.length && helpEl && Stage) {
    if (narrow.matches) {
      // phones: each kind of help gets its own picture, played when reached
      talents.forEach((li) => {
        const el = document.createElement('div');
        el.className = 'stage'; el.setAttribute('aria-hidden', 'true');
        li.appendChild(el);
        const st = new Stage(el);
        st.preview(li.dataset.scene);
        whenSeen(el, () => st.play(li.dataset.scene), 0.45);
        el.addEventListener('click', () => st.play(li.dataset.scene));
      });
    } else {
      const st = new Stage(helpEl);
      let active = null;
      const activate = (li) => {
        if (li === active) return;
        active = li;
        talents.forEach((x) => x.classList.toggle('active', x === li));
        st.play(li.dataset.scene);
      };
      let queued = false;
      const pick = () => {
        queued = false;
        const mid = innerHeight * 0.48;
        let best = talents[0], dist = Infinity;
        talents.forEach((li) => {
          const r = li.getBoundingClientRect(), d = Math.abs(r.top + r.height / 2 - mid);
          if (d < dist) { dist = d; best = li; }
        });
        activate(best);
      };
      whenSeen($('.help-grid'), () => {
        pick();
        addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(pick); } }, { passive: true });
      }, 0.08);
      talents.forEach((li) => li.addEventListener('click', () => { active = null; activate(li); }));
    }
  }

  /* ---------- the thought fades as the steps pile up ---------- */
  const thought = $('#thought'), steps = $$('#lostSteps li');
  if (thought && steps.length) {
    let queued = false;
    const draw = () => {
      queued = false;
      const line = innerHeight * (narrow.matches ? 0.78 : 0.62);
      let n = 0;
      steps.forEach((li) => { const on = li.getBoundingClientRect().top < line; li.classList.toggle('on', on); if (on) n++; });
      const k = n / steps.length;
      thought.style.setProperty('--lost', k.toFixed(3));
    };
    addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(draw); } }, { passive: true });
    draw();
  }

  /* ---------- switching models keeps the thread ---------- */
  const REPLIES = {
    Llama: 'Hi Jordan, thank you for letting us know. We have a launch on the 14th, so a new date by Thursday would help us a lot.',
    Gemini: 'Hi Jordan, thanks so much for the heads-up. With our launch on the 14th coming, could you share a new date by Thursday?',
    Claude: 'Hi Jordan, I appreciate you telling us early. Our launch is on the 14th, so if you can send a new date by Thursday, we can plan around it together.',
    GPT: 'Hi Jordan, thanks for keeping us posted. We’re launching on the 14th, so a revised date by Thursday would really help.',
  };
  const swap = $('#swap'), picks = $$('.pick button');
  // one highlight that glides to whichever model is picked
  const rail = $('.pick');
  let glide = null;
  const slide = () => {
    const on = picks.find((x) => x.getAttribute('aria-selected') === 'true');
    if (!glide || !on) return;
    glide.style.width = on.offsetWidth + 'px'; glide.style.height = on.offsetHeight + 'px';
    glide.style.transform = 'translate(' + on.offsetLeft + 'px,' + on.offsetTop + 'px)';
  };
  if (rail && picks.length) {
    glide = document.createElement('span');
    glide.className = 'glide'; glide.setAttribute('aria-hidden', 'true');
    rail.prepend(glide); rail.classList.add('gliding');
    slide();
    addEventListener('resize', slide, { passive: true });
    if (document.fonts) document.fonts.ready.then(slide);
  }
  picks.forEach((b) => b.addEventListener('click', () => {
    picks.forEach((x) => x.setAttribute('aria-selected', String(x === b)));
    slide();
    $('em', swap).textContent = b.dataset.m;
    const line = $('span', swap);
    line.textContent = '';
    // the new reply writes itself, word by word
    REPLIES[b.dataset.m].split(' ').forEach((word, i) => {
      const w = document.createElement('span');
      w.className = still ? '' : 'word-in'; w.style.setProperty('--i', i); w.textContent = word;
      line.append(w, ' ');
    });
  }));

  /* ---------- header ---------- */
  const bar = $('#top-bar');
  const onScroll = () => bar.classList.toggle('solid', scrollY > 12);
  addEventListener('scroll', onScroll, { passive: true });
  onScroll();
})();
