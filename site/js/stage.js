/* ==========================================================================
   Oculiz site: the stage. Small, drawn illustrations of the companion at
   work: an invented window, the ring on the thing it means, its bubble.
   Nothing here talks to a server; all names and numbers are made up.
   ========================================================================== */
(function () {
  'use strict';

  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------------------------------------------------------------- windows */
  const bars = [['Jan', 58], ['Feb', 66], ['Mar', 41], ['Apr', 70], ['May', 74], ['Jun', 80], ['Jul', 86], ['Aug', 92]];
  const dashboard = () =>
    '<div class="w-head"><b>Revenue overview</b><span class="w-btn" data-t="export">Export</span></div>' +
    '<div class="w-kpis"><div><small>Revenue</small><strong>$412k</strong></div><div><small>Churn</small><strong>2.1%</strong></div><div><small>Customers</small><strong>8,904</strong></div></div>' +
    '<div class="w-chart">' + bars.map(([m, h]) => '<div class="col"><i data-t="' + m + '" style="height:' + h + '%"></i><em>' + m + '</em></div>').join('') + '</div>' +
    '<div class="w-menu" data-t="menu"><span data-t="pdf">PDF report</span><span>Spreadsheet</span><span>Image</span></div>';

  const sheet = () =>
    '<div class="w-ribbon"><span>File</span><span>Home</span><span data-t="insert">Insert</span><span>Layout</span><span>Data</span></div>' +
    '<div class="w-tools" data-t="tools"><span data-t="pivot">PivotTable</span><span>Table</span><span>Chart</span></div>' +
    '<table class="w-grid"><tr><th>Region</th><th>Product</th><th>Units</th><th>Revenue</th></tr>' +
    [['North', 'Basic', '42', '12,600'], ['East', 'Pro', '18', '13,900'], ['South', 'Team', '37', '11,400'], ['West', 'Basic', '51', '15,300'], ['North', 'Pro', '23', '16,760'], ['East', 'Team', '30', '19,600']]
      .map((r) => '<tr>' + r.map((c) => '<td>' + c + '</td>').join('') + '</tr>').join('') + '</table>';

  const form = () =>
    '<div class="w-form"><b>Workshop sign-up</b>' +
    '<label>Full name</label><div class="w-field" data-t="f1"></div>' +
    '<label>Work email</label><div class="w-field" data-t="f2"></div>' +
    '<label>Team size</label><div class="w-field" data-t="f3"></div>' +
    '<span class="w-submit" data-t="submit">Submit</span></div>';

  const report = () =>
    '<table class="w-grid big"><tr><th>Region</th><th>Q1</th><th>Q2</th><th>Q3</th></tr>' +
    [['North', '11,200', '12,050', '12,150', 'c1'], ['South', '9,800', '10,100', '10,100', 'c2'], ['East', '14,050', '14,900', '15,000', 'c3'], ['West', '7,600', '8,000', '8,250', 'c4']]
      .map((r) => '<tr><td>' + r[0] + '</td><td>' + r[1] + '</td><td>' + r[2] + '</td><td data-t="' + r[4] + '">' + r[3] + '</td></tr>').join('') + '</table>';

  const inbox = () =>
    '<div class="w-mail"><div class="w-list">' + ['Q3 numbers', 'Lunch Friday?', 'Weekly update', 'Invoice 2041'].map((s) => '<div><b></b><span>' + s + '</span></div>').join('') + '</div>' +
    '<div class="w-open"><b>Weekly update</b><i></i><i></i><i></i><i></i><i></i></div></div>';

  /* ---------------------------------------------------------------- scenes */
  const SCENES = {
    look: {
      title: 'Sales dashboard', win: dashboard,
      run: async (s) => {
        await s.you('Why did March dip?');
        s.eye('once'); await s.status('Looking at your screen', 800);
        s.ring('Mar', 'March');
        await s.say('March came in well under February. Churn rose 0.7 points the same month, so that’s the first place I’d look.');
      },
    },
    chain: {
      title: 'Sales dashboard', win: dashboard,
      run: async (s) => {
        await s.you('Find why March dipped and email Sam.');
        s.eye('once'); await s.status('Looking at your screen', 700);
        s.ring('Mar', 'March');
        await s.say('Churn rose 0.7 points in March. I’ve written Sam a short note.');
        await s.wait(500);
        s.card('<h5>Before sending</h5><dl><dt>To</dt><dd>Sam</dd><dt>Subject</dt><dd>Why March dipped</dd></dl><p>Churn rose 0.7 points; revenue fell against February.</p><div class="oc-btns"><span class="yes">Yes, send it</span><span>Not yet</span></div>');
      },
    },
    answer: {
      title: 'Sales dashboard', win: dashboard,
      run: async (s) => {
        s.dim(true);
        await s.you('What does churn mean?');
        s.eye('never'); await s.status('Thinking', 500);
        await s.say('It’s the share of customers who leave in a period. At 2.1%, about 2 in every 100 left.');
      },
    },
    export: {
      title: 'Sales dashboard', win: dashboard,
      run: async (s) => {
        await s.you('Show me how to export this.');
        s.eye('once'); await s.status('Looking at your screen', 700);
        s.ring('export', 'Click Export');
        await s.say('Start with Export, top right.');
        await s.wait(700); await s.point('export'); s.on('menu'); await s.wait(500);
        s.ring('pdf', 'Then this');
        await s.say('Now choose PDF report.');
      },
    },
    guide: {
      title: 'Sales.xlsx', win: sheet,
      run: async (s) => {
        await s.you('How do I make a pivot table?');
        s.eye('once'); await s.status('Looking at your screen', 700);
        s.card('<h5>Your steps</h5><ol><li class="now">Click Insert</li><li>Click PivotTable</li><li>Check the range, press OK</li></ol>', 'side');
        s.ring('insert', 'Click Insert');
        await s.say('Open the Insert tab, next to Home.');
        await s.wait(900); await s.point('insert'); s.on('tools');
        s.card('<h5>Your steps</h5><ol><li class="done">Click Insert</li><li class="now">Click PivotTable</li><li>Check the range, press OK</li></ol>', 'side');
        s.ring('pivot', 'Click PivotTable');
        await s.say('Good. Now PivotTable.');
      },
    },
    does: {
      title: 'Your browser', win: form,
      run: async (s) => {
        await s.you('Fill in this form with my details.');
        s.eye('working'); await s.status('Looking at the form', 700);
        for (const [t, v, label] of [['f1', 'Alex Morgan', 'Name'], ['f2', 'alex@example.com', 'Email'], ['f3', '6', 'Team size']]) {
          s.ring(t, label); await s.point(t); await s.type(t, v);
        }
        s.unring();
        await s.say('All filled in. I haven’t submitted it.');
        s.card('<h5>Submit this form?</h5><dl><dt>Name</dt><dd>Alex Morgan</dd><dt>Email</dt><dd>alex@example.com</dd><dt>Team</dt><dd>6</dd></dl><div class="oc-btns"><span class="yes">Yes, submit</span><span>Not yet</span></div>');
      },
    },
    files: {
      title: 'report.xlsx', win: report,
      run: async (s) => {
        await s.you('Update the Q3 numbers in report.xlsx.');
        s.eye('never'); await s.status('Reading the file', 700);
        await s.status('Saving a backup first', 600);
        for (const [t, v] of [['c1', '13,100'], ['c2', '10,340'], ['c3', '15,250'], ['c4', '8,400']]) { s.change(t, v); await s.wait(260); }
        await s.say('Done. Four cells changed, and the old file is saved as a backup.');
        s.pills(['Undo', 'Show changes']);
      },
    },
    apps: {
      title: 'Mail', win: inbox,
      run: async (s) => {
        s.dim(true);
        await s.you('Email this week’s summary to Sam.');
        s.eye('never'); await s.status('Writing it', 900);
        await s.say('Here it is. Nothing has been sent.');
        s.card('<h5>Before sending</h5><dl><dt>To</dt><dd>Sam</dd><dt>Subject</dt><dd>This week</dd></dl><p>Q3 numbers are in, the launch stays on the 14th, and March churn is under review.</p><div class="oc-btns"><span class="yes">Yes, send it</span><span>Edit first</span></div>');
      },
    },
  };

  const EYE = { once: 'Looked at your screen once', never: 'Didn’t look at your screen', working: 'Looking while it works' };

  /* ---------------------------------------------------------------- player */
  class Stage {
    constructor(el) {
      this.el = el; this.token = 0; this.current = ''; this.done = null;
      el.innerHTML =
        '<div class="st-win"><div class="st-bar"><i></i><i></i><i></i><span></span></div><div class="st-body"></div></div>' +
        '<div class="oc-eye"><i></i><span></span></div>' +
        '<div class="oc-ring"><span></span></div>' +
        '<div class="oc-card"></div>' +
        '<div class="oc-bubble"><p class="oc-you"></p><p class="oc-say"></p><div class="oc-pills"></div></div>' +
        '<img class="oc-buddy" src="assets/logo-ring.webp" alt="">';
      this.$ = (q) => el.querySelector(q);
      addEventListener('resize', () => this.place(), { passive: true });
    }

    async play(name) {
      const scene = SCENES[name]; if (!scene) return;
      const token = ++this.token; this.current = name;
      this.reset(scene);
      const alive = () => { if (token !== this.token) throw new Error('stale'); };
      const wait = async (ms) => { alive(); if (!still) await new Promise((r) => setTimeout(r, ms)); alive(); };
      const target = (t) => this.$('[data-t="' + t + '"]');
      const bubble = this.$('.oc-bubble'), you = this.$('.oc-you'), say = this.$('.oc-say');
      const api = {
        wait,
        you: async (text) => {
          bubble.classList.add('on');
          if (still) { you.textContent = text; return; }
          for (let i = 1; i <= text.length; i++) { you.textContent = text.slice(0, i); await wait(24); }
          await wait(220);
        },
        status: async (text, ms) => { say.className = 'oc-say busy'; say.textContent = text; await wait(ms); },
        say: async (text) => {
          say.className = 'oc-say'; say.textContent = '';
          if (still) { say.textContent = text; return; }
          const words = text.split(' ');
          for (let i = 1; i <= words.length; i++) { say.textContent = words.slice(0, i).join(' '); await wait(55); }
        },
        eye: (state) => { const e = this.$('.oc-eye'); e.className = 'oc-eye on ' + state; e.querySelector('span').textContent = EYE[state]; },
        ring: (t, label) => { alive(); this.ringed = t; this.$('.oc-ring span').textContent = label || ''; this.$('.oc-ring').classList.add('on'); this.place(); },
        unring: () => { this.ringed = ''; this.$('.oc-ring').classList.remove('on'); },
        point: async (t) => { this.moveBuddy(target(t)); await wait(520); const el = target(t); if (el) el.classList.add('pressed'); await wait(160); },
        on: (t) => { alive(); const el = target(t); if (el) el.classList.add('open'); this.ringed = ''; this.$('.oc-ring').classList.remove('on'); },
        type: async (t, v) => {
          const el = target(t); if (!el) return;
          if (still) { el.textContent = v; return; }
          for (let i = 1; i <= v.length; i++) { el.textContent = v.slice(0, i); await wait(28); }
          await wait(180);
        },
        change: (t, v) => { alive(); const el = target(t); if (el) { el.textContent = v; el.classList.add('changed'); } },
        card: (html, kind) => { alive(); const c = this.$('.oc-card'); c.className = 'oc-card on ' + (kind || ''); c.innerHTML = html; },
        pills: (list) => { alive(); this.$('.oc-pills').innerHTML = list.map((p) => '<span>' + p + '</span>').join(''); },
        dim: (v) => this.el.classList.toggle('dimmed', v),
      };
      try { await scene.run(api); } catch (e) { if (e.message !== 'stale') throw e; return; }
      if (this.done) this.done(name);
    }

    /* The scene's window, at rest, so a picture is never blank before it plays. */
    preview(name) { if (SCENES[name]) this.reset(SCENES[name]); }

    reset(scene) {
      this.ringed = '';
      this.el.classList.remove('dimmed');
      this.$('.st-bar span').textContent = scene.title;
      const body = this.$('.st-body');
      body.classList.remove('fresh');
      body.innerHTML = scene.win();
      void body.offsetWidth; // so the new picture assembles again
      body.classList.add('fresh');
      for (const [q, cls] of [['.oc-eye', 'oc-eye'], ['.oc-ring', 'oc-ring'], ['.oc-card', 'oc-card'], ['.oc-bubble', 'oc-bubble']]) this.$(q).className = cls;
      this.$('.oc-you').textContent = ''; this.$('.oc-say').textContent = ''; this.$('.oc-pills').innerHTML = ''; this.$('.oc-card').innerHTML = '';
      const b = this.$('.oc-buddy'); b.style.transform = '';
    }

    box(el) {
      const a = this.el.getBoundingClientRect(), r = el.getBoundingClientRect();
      return { x: r.left - a.left, y: r.top - a.top, w: r.width, h: r.height };
    }

    place() {
      if (!this.ringed) return;
      const t = this.$('[data-t="' + this.ringed + '"]'); if (!t) return;
      const r = this.box(t), ring = this.$('.oc-ring');
      ring.style.left = r.x - 5 + 'px'; ring.style.top = r.y - 5 + 'px';
      ring.style.width = r.w + 10 + 'px'; ring.style.height = r.h + 10 + 'px';
      // keep the label inside the stage
      ring.classList.toggle('flip', r.x + r.w / 2 > this.el.clientWidth - 70);
      this.moveBuddy(t);
    }

    moveBuddy(t) {
      if (!t) return;
      const r = this.box(t), b = this.$('.oc-buddy');
      b.style.transform = 'translate(' + (r.x + r.w - 6) + 'px,' + (r.y + r.h - 6) + 'px)';
    }
  }

  window.OculizStage = Stage;
})();
