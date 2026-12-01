/* ==========================================================================
   Oculiz site: the "watch it work" demo
   A fixed 1120×700 desktop scaled to its frame, driven by three scripted
   scenes (Summon / Talk / Share) that loop while the demo is on screen.
   ========================================================================== */
(function () {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;

  const screen = $('#screen');
  const canvas = $('#canvas');
  if (!screen || !canvas) return;

  /* ---------- Scale the fixed canvas to the frame ---------- */
  const fit = () => canvas.style.setProperty('--scale', (screen.clientWidth / canvas.offsetWidth).toFixed(4));
  new ResizeObserver(fit).observe(screen);
  fit();

  /* ---------- Chart (invented data) ---------- */
  (function buildChart() {
    const vals = [310, 330, 270, 345, 360, 372, 380, 391, 388, 402, 410, 412];
    const W = 700, H = 230, top = 28, bot = 18, min = 240, max = 430, chartPx = 205;
    const pts = vals.map((v, i) => [W * (i + 0.5) / 12, H - bot - ((v - min) / (max - min)) * (H - top - bot)]);
    let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
    const t = 0.18;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
      const c1 = [p1[0] + (p2[0] - p0[0]) * t, p1[1] + (p2[1] - p0[1]) * t];
      const c2 = [p2[0] - (p3[0] - p1[0]) * t, p2[1] - (p3[1] - p1[1]) * t];
      d += ` C${c1[0].toFixed(1)},${c1[1].toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
    }
    $('#chartLine').setAttribute('d', d);
    $('#chartArea').setAttribute('d', `${d} L${pts[11][0].toFixed(1)},${H} L${pts[0][0].toFixed(1)},${H} Z`);
    const spot = $('#spot');
    spot.style.left = (pts[2][0] / W * 100).toFixed(2) + '%';
    spot.style.top = (pts[2][1] / H * chartPx).toFixed(1) + 'px';
  })();

  /* ---------- Elements ---------- */
  const el = {
    qp: $('#qp'), qpInput: $('#qpInput'), qpTxt: $('#qpTxt'), qpSend: $('#qpSend'), qpStatus: $('#qpStatus'), qpAnswer: $('#qpAnswer'),
    keyToast: $('#keyToast'), obar: $('#obar'), obarText: $('#obarText'),
    voice: $('#voice'), vStatus: $('#vStatus'), vYou: $('#vYou'), vAi: $('#vAi'),
    liveCard: $('#liveCard'), lcYou: $('#lcYou'), lcAi: $('#lcAi'),
    spot: $('#spot'), flash: $('#flash'),
    say: $('#say'), gring: $('#gring'), gcursor: $('#gcursor'), gcard: $('#gcard'), gcStep: $('#gcStep'), gcText: $('#gcText'),
    dtoast: $('#dtoast'), exportBtn: $('#exportBtn'), exportMenu: $('#exportMenu'), pdfItem: $('#pdfItem'),
  };
  const allKeys = () => $$('kbd', el.keyToast);
  // Ctrl+O and Cmd+O are both shown; press the matching keys of each set together
  const keyRows = () => { const sets = $$('.kset', el.keyToast).map((s) => $$('kbd', s)); return [0, 1].map((i) => sets.map((k) => k[i]).filter(Boolean)); };

  const COPY = {
    q: 'Why did revenue dip in March?',
    a1: 'March fell 18% below February.',
    a2: '\n\nTwo things line up: the pricing-page change on Mar 3, and a drop in new trials in week 2.\n\nWant me to draft a note to the team?',
    say: 'Summarize this thread and draft my reply.',
    reply: "The client agreed to the new timeline but wants the budget revisited. I've drafted a reply that confirms the dates and asks for a 15-minute call.",
    live: '“Why is churn red?”',
    liveAns: 'Churn crossed 2% for the first time this quarter, mostly Starter-plan cancellations after the price change.',
    howTo: '“How do I export this report?”',
    step1: 'Click <b>Export</b> in the top right.',
    step2: 'Choose <b>PDF report</b>.',
    done: 'Done. It’s saved. Want me to email it to the team? Connect Gmail and I’ll do it for you.',
  };

  /* ---------- Helpers ---------- */
  const abortErr = () => new DOMException('aborted', 'AbortError');
  const sleep = (ms, sig) => new Promise((res, rej) => {
    if (sig.aborted) return rej(abortErr());
    const t = setTimeout(res, ms);
    sig.addEventListener('abort', () => { clearTimeout(t); rej(abortErr()); }, { once: true });
  });
  async function typeChars(node, text, sig, cps) {
    for (let i = 1; i <= text.length; i++) {
      node.textContent += text[i - 1];
      await sleep(1000 / cps + (/[,.?]/.test(text[i - 1]) ? 80 : 0), sig);
    }
  }
  async function typeWords(node, text, sig, ms) {
    const words = text.split(' ');
    for (let i = 0; i < words.length; i++) {
      node.textContent += (i ? ' ' : '') + words[i];
      await sleep(ms, sig);
    }
  }
  const setBar = (state, text) => { el.obar.dataset.state = state; el.obarText.textContent = text; pulse(); };
  function pulse() { el.obar.classList.remove('pulse'); void el.obar.offsetWidth; el.obar.classList.add('pulse'); }

  function reset() {
    el.qp.classList.remove('on'); el.qpInput.classList.remove('focus', 'has-text');
    el.qpTxt.textContent = ''; el.qpStatus.textContent = ''; el.qpAnswer.textContent = '';
    el.qpSend.classList.remove('press');
    el.keyToast.classList.remove('on'); allKeys().forEach((k) => k.classList.remove('down'));
    el.say.classList.remove('on'); el.say.textContent = '';
    el.gring.classList.remove('on'); el.gcursor.classList.remove('on', 'click'); el.gcard.classList.remove('on');
    el.gcText.innerHTML = ''; el.dtoast.classList.remove('on');
    el.exportBtn.classList.remove('pressed'); el.exportMenu.classList.remove('on'); el.pdfItem.classList.remove('pressed');
    el.obar.classList.remove('on', 'pulse'); el.obar.dataset.state = 'idle';
    el.voice.classList.remove('on'); el.voice.dataset.state = 'listening'; el.vStatus.textContent = 'Listening…';
    el.vYou.textContent = ''; el.vAi.textContent = '';
    el.liveCard.classList.remove('on'); el.lcYou.textContent = ''; el.lcAi.textContent = '';
    el.spot.classList.remove('on'); canvas.classList.remove('show-dim'); delete canvas.dataset.active;
  }

  /* ---------- Scenes ---------- */
  const scenes = {
    // Summon: shortcut -> widget -> ask -> answer
    async ask(s) {
      reset(); await sleep(1100, s);
      el.keyToast.classList.add('on'); await sleep(450, s);
      const keys = allKeys();
      for (const row of keyRows()) { row.forEach((k) => k.classList.add('down')); await sleep(190, s); }
      await sleep(380, s);
      canvas.dataset.active = '1'; el.qp.classList.add('on');
      el.keyToast.classList.remove('on'); keys.forEach((k) => k.classList.remove('down'));
      await sleep(750, s);
      el.qpInput.classList.add('focus', 'has-text'); await sleep(350, s);
      await typeChars(el.qpTxt, COPY.q, s, 26);
      await sleep(450, s);
      el.qpSend.classList.add('press'); await sleep(170, s); el.qpSend.classList.remove('press'); el.qpInput.classList.remove('focus');
      el.qpStatus.textContent = 'Routing to the best model…'; await sleep(1000, s);
      el.flash.classList.remove('go'); void el.flash.offsetWidth; el.flash.classList.add('go');
      el.qpStatus.textContent = 'Captured your current screen to answer this.'; await sleep(1100, s);
      await typeChars(el.qpAnswer, COPY.a1, s, 60);
      el.spot.classList.add('on');
      await typeChars(el.qpAnswer, COPY.a2, s, 70);
      await sleep(4200, s);
    },

    // Talk: voice conversation
    async talk(s) {
      reset(); await sleep(700, s);
      canvas.classList.add('show-dim'); canvas.dataset.active = '1'; el.voice.classList.add('on');
      await sleep(1300, s);
      await typeWords(el.vYou, COPY.say, s, 170);
      await sleep(500, s);
      el.voice.dataset.state = 'thinking'; el.vStatus.textContent = 'Thinking…'; await sleep(1500, s);
      el.voice.dataset.state = 'speaking'; el.vStatus.textContent = 'Speaking…';
      await typeWords(el.vAi, COPY.reply, s, 115);
      await sleep(3000, s);
    },

    // Share: live screen share with the real top bar + compact widget
    async share(s) {
      reset(); await sleep(900, s);
      canvas.dataset.active = '1';
      el.obarText.textContent = 'Oculiz is listening and watching your screen';
      el.obar.dataset.state = 'listening'; el.obar.classList.add('on');
      await sleep(1100, s); pulse(); await sleep(800, s);
      el.liveCard.classList.add('on'); await sleep(500, s);
      await typeWords(el.lcYou, COPY.live, s, 210);
      setBar('thinking', 'Thinking…'); await sleep(1400, s);
      setBar('answering', 'Speaking…');
      await typeWords(el.lcAi, COPY.liveAns, s, 95);
      await sleep(3200, s);
    },

    // Guide: Oculiz walks the user through a task, step by step, on their own screen
    async guide(s) {
      reset(); await sleep(900, s);
      canvas.dataset.active = '1';
      el.obarText.textContent = 'Oculiz is listening…';
      el.obar.dataset.state = 'listening'; el.obar.classList.add('on');
      await sleep(700, s);
      el.say.classList.add('on');
      await typeWords(el.say, COPY.howTo, s, 170);
      setBar('thinking', 'Thinking…'); await sleep(1300, s);
      el.say.classList.remove('on');
      setBar('answering', 'Guiding you…');

      placeGuide(centerOf(el.exportBtn), 'Step 1 of 2', COPY.step1);
      await sleep(2000, s);
      el.gcursor.classList.add('click'); el.exportBtn.classList.add('pressed'); await sleep(240, s);
      el.gcursor.classList.remove('click'); el.exportBtn.classList.remove('pressed');
      openMenu(); await sleep(750, s);

      placeGuide(centerOf(el.pdfItem), 'Step 2 of 2', COPY.step2);
      await sleep(2000, s);
      el.gcursor.classList.add('click'); el.pdfItem.classList.add('pressed'); await sleep(260, s);
      el.exportMenu.classList.remove('on'); el.gring.classList.remove('on'); el.gcursor.classList.remove('on', 'click'); el.gcard.classList.remove('on');
      el.dtoast.textContent = 'Exporting…'; el.dtoast.classList.add('on'); await sleep(950, s);
      el.dtoast.textContent = 'Report saved ✓'; await sleep(900, s);

      setBar('idle', 'All done');
      showDone();
      await sleep(4800, s);
    },
  };
  const order = ['ask', 'talk', 'share', 'guide'];
  const durations = { ask: 14.7, talk: 11.1, share: 10.5, guide: 14.8 }; // seconds, drives the tab progress bar

  /* ---------- Guide helpers: positions are measured in canvas pixels, whatever the screen scale ---------- */
  function centerOf(node) {
    const r = node.getBoundingClientRect(), c = canvas.getBoundingClientRect();
    const sc = c.width / canvas.offsetWidth;
    return { x: (r.left - c.left + r.width / 2) / sc, y: (r.top - c.top + r.height / 2) / sc, w: r.width / sc, h: r.height / sc };
  }
  function placeCard(x, y, step, html) {
    const half = el.gcard.offsetWidth / 2 + 12;
    el.gcard.style.left = Math.min(canvas.offsetWidth - half, Math.max(half, x)) + 'px';
    el.gcard.style.top = y + 'px';
    el.gcStep.textContent = step; el.gcText.innerHTML = html;
    el.gcard.classList.add('on');
  }
  function placeGuide(p, step, html) {
    el.gring.style.setProperty('--rw', Math.round(p.w + 22) + 'px');
    el.gring.style.setProperty('--rh', Math.round(p.h + 16) + 'px');
    el.gring.style.left = p.x + 'px'; el.gring.style.top = p.y + 'px';
    el.gring.classList.add('on');
    if (!el.gcursor.classList.contains('on')) { // start the cursor off to the side, then glide it in
      el.gcursor.style.transition = 'none';
      el.gcursor.style.left = Math.max(20, p.x - 260) + 'px'; el.gcursor.style.top = Math.min(canvas.offsetHeight - 80, p.y + 190) + 'px';
      void el.gcursor.offsetWidth; el.gcursor.style.transition = '';
      el.gcursor.classList.add('on');
    }
    el.gcursor.style.left = (p.x + 6) + 'px'; el.gcursor.style.top = (p.y + 8) + 'px';
    placeCard(p.x, p.y + p.h / 2 + 30, step, html);
  }
  function openMenu() {
    const p = centerOf(el.exportBtn);
    el.exportMenu.style.left = (p.x + p.w / 2 - 156) + 'px';
    el.exportMenu.style.top = (p.y + p.h / 2 + 8) + 'px';
    el.exportMenu.classList.add('on');
  }
  function showDone() {
    placeCard(canvas.offsetWidth / 2, canvas.offsetHeight * 0.34, 'Done', COPY.done);
  }

  /* Static end-frames for reduced motion */
  function staticFrame(name) {
    reset();
    if (name === 'ask') {
      canvas.dataset.active = '1'; el.qp.classList.add('on'); el.qpInput.classList.add('has-text');
      el.qpTxt.textContent = COPY.q; el.qpStatus.textContent = 'Captured your current screen to answer this.';
      el.qpAnswer.textContent = COPY.a1 + COPY.a2; el.spot.classList.add('on');
    } else if (name === 'talk') {
      canvas.dataset.active = '1'; canvas.classList.add('show-dim'); el.voice.classList.add('on');
      el.vStatus.textContent = 'Speaking…'; el.vYou.textContent = COPY.say; el.vAi.textContent = COPY.reply;
    } else if (name === 'guide') {
      canvas.dataset.active = '1'; el.obar.classList.add('on'); el.obar.dataset.state = 'idle';
      el.obarText.textContent = 'All done'; el.dtoast.textContent = 'Report saved ✓'; el.dtoast.classList.add('on');
      showDone();
    } else {
      canvas.dataset.active = '1'; el.obar.classList.add('on'); el.obar.dataset.state = 'answering';
      el.obarText.textContent = 'Speaking…'; el.liveCard.classList.add('on'); el.lcYou.textContent = COPY.live; el.lcAi.textContent = COPY.liveAns;
    }
  }

  /* ---------- Player ---------- */
  const tabsWrap = $('.demo-tabs');
  const tabs = $$('.demo-tab');
  let ctrl = null, current = 0, inView = false;

  function setTab(i) {
    tabs.forEach((t, k) => {
      const on = k === i;
      t.classList.toggle('is-active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on) {
        t.style.setProperty('--dur', durations[order[i]] + 's');
        const bar = $('.bar u', t); // restart the fill animation
        bar.style.animation = 'none'; void bar.offsetWidth; bar.style.animation = '';
      }
    });
    canvas.dataset.scene = order[i];
  }

  function stop() { if (ctrl) { ctrl.abort(); ctrl = null; } }

  async function play(i) {
    stop();
    current = i; setTab(i);
    if (reduce) { staticFrame(order[i]); return; }
    ctrl = new AbortController();
    const sig = ctrl.signal;
    try {
      await scenes[order[i]](sig);
      play((i + 1) % order.length);
    } catch (e) {
      if (e.name !== 'AbortError') console.error(e);
    }
  }

  tabs.forEach((t, i) => t.addEventListener('click', () => { play(i); }));

  if ('IntersectionObserver' in window) {
    new IntersectionObserver((entries) => {
      const vis = entries[0].isIntersecting;
      if (vis && !inView) { inView = true; tabsWrap.classList.remove('paused'); canvas.classList.add('chart-in'); play(current); }
      else if (!vis && inView) { inView = false; tabsWrap.classList.add('paused'); stop(); }
    }, { threshold: 0.4 }).observe($('.monitor-wrap'));
  } else {
    canvas.classList.add('chart-in'); play(0);
  }
})();
