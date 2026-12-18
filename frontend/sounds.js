/* Oculiz sounds: one small set, shared by the app, the companion and the quick panel.
 *
 * Every sound is made in code with Web Audio (no files, the same on Windows and Mac): soft glass and felt, quiet, and
 * gone in under a second. The audio device is let go a moment after the last sound, so a silent Oculiz uses nothing.
 * Settings → General has the switch and the level; a change reaches every Oculiz window at once.
 *
 *   OculizSound.play("click")      click, tick, on, off, open, close, think, card, done, error, listen, send
 */
(function () {
  "use strict";
  const KEY = "oculiz.sound", LEVEL = "oculiz.soundLevel";
  const LEVELS = { soft: 1, medium: 2, full: 3.4 };
  const get = (k, d) => { try { return localStorage.getItem(k) || d; } catch (e) { return d; } };
  const put = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* storage off */ } };
  let ac = null, bus = null, room = null, noise = null, idle = 0;
  const last = {};

  function wake() {
    if (!ac) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      ac = new AC({ latencyHint: "interactive" });
      bus = ac.createGain();
      // A short, dark room: what makes a dry beep sound like an object.
      const n = Math.floor(ac.sampleRate * 0.42), ir = ac.createBuffer(2, n, ac.sampleRate);
      for (let c = 0; c < 2; c++) {
        const d = ir.getChannelData(c);
        for (let i = 0, s = 0; i < n; i++) { s += 0.32 * ((Math.random() * 2 - 1) - s); d[i] = s * Math.pow(1 - i / n, 3.2); }
      }
      room = ac.createConvolver();
      room.buffer = ir;
      const wet = ac.createGain();
      wet.gain.value = 0.5;
      room.connect(wet).connect(bus);
      bus.connect(ac.destination);
      noise = ac.createBuffer(1, Math.floor(ac.sampleRate * 0.5), ac.sampleRate);
      const d = noise.getChannelData(0);
      for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    }
    if (ac.state === "suspended") ac.resume().catch(() => {});
    clearTimeout(idle);
    idle = setTimeout(() => { if (ac && ac.state === "running") ac.suspend().catch(() => {}); }, 2200);
    bus.gain.value = LEVELS[get(LEVEL, "medium")] || LEVELS.medium;
    return ac;
  }

  /* One struck or bowed partial: frequency f (gliding to f2), level v, attack a, decay d, wet = how much room. */
  function tone(at, f, v, d, o) {
    o = o || {};
    const osc = ac.createOscillator(), g = ac.createGain(), a = o.a || 0.003;
    osc.type = o.type || "sine";
    osc.frequency.setValueAtTime(f, at);
    if (o.to) osc.frequency.exponentialRampToValueAtTime(o.to, at + (o.glide || d));
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(v, at + a);
    g.gain.exponentialRampToValueAtTime(0.0001, at + a + d);
    osc.connect(g);
    g.connect(bus);
    if (o.wet) { const w = ac.createGain(); w.gain.value = o.wet; g.connect(w).connect(room); }
    osc.start(at);
    osc.stop(at + a + d + 0.03);
  }
  /* A breath or a tick of filtered noise. */
  function air(at, f, v, d, o) {
    o = o || {};
    const s = ac.createBufferSource(), b = ac.createBiquadFilter(), g = ac.createGain(), a = o.a || 0.001;
    s.buffer = noise;
    b.type = "bandpass";
    b.Q.value = o.q || 1.1;
    b.frequency.setValueAtTime(f, at);
    if (o.to) b.frequency.exponentialRampToValueAtTime(o.to, at + d);
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(v, at + a);
    g.gain.exponentialRampToValueAtTime(0.0001, at + a + d);
    s.connect(b).connect(g);
    g.connect(bus);
    if (o.wet) { const w = ac.createGain(); w.gain.value = o.wet; g.connect(w).connect(room); }
    s.start(at);
    s.stop(at + a + d + 0.02);
  }
  /* Glass: a note with two quiet, slightly off partials that die first. */
  function glass(at, f, v, d) {
    tone(at, f, v, d, { wet: 0.7 });
    tone(at, f * 2.01, v * 0.26, d * 0.55, { wet: 0.7 });
    tone(at, f * 3.94, v * 0.09, d * 0.28, { wet: 0.5 });
  }

  // All in one key (E flat major pentatonic), so any two that overlap still agree.
  const SET = {
    tick: (t) => { air(t, 3600, 0.1, 0.016, { q: 1.6 }); },
    click: (t) => { air(t, 2600, 0.085, 0.018, { q: 1.6 }); tone(t, 420, 0.055, 0.035, { to: 240 }); },
    on: (t) => { air(t, 3000, 0.05, 0.014, { q: 2 }); tone(t, 622, 0.05, 0.07, { wet: 0.3 }); tone(t + 0.055, 932, 0.06, 0.16, { wet: 0.5 }); },
    off: (t) => { air(t, 2200, 0.05, 0.014, { q: 2 }); tone(t, 784, 0.045, 0.06, { wet: 0.3 }); tone(t + 0.055, 523, 0.05, 0.14, { wet: 0.4 }); },
    open: (t) => { air(t, 420, 0.06, 0.24, { a: 0.07, to: 2400, q: 0.8, wet: 0.5 }); glass(t + 0.05, 622, 0.045, 0.34); glass(t + 0.12, 932, 0.05, 0.5); },
    close: (t) => { air(t, 1900, 0.04, 0.17, { a: 0.02, to: 420, q: 0.8, wet: 0.4 }); tone(t, 698, 0.035, 0.16, { to: 466, wet: 0.5 }); },
    think: (t) => { tone(t, 311, 0.035, 0.42, { a: 0.1, wet: 0.8 }); tone(t + 0.13, 466, 0.03, 0.5, { a: 0.1, wet: 0.8 }); },
    card: (t) => { tone(t, 156, 0.06, 0.09, { to: 110 }); glass(t + 0.01, 784, 0.055, 0.45); glass(t + 0.085, 1175, 0.045, 0.7); },
    done: (t) => { glass(t, 622, 0.055, 0.3); glass(t + 0.09, 784, 0.05, 0.34); glass(t + 0.18, 932, 0.06, 0.8); },
    error: (t) => { tone(t, 392, 0.06, 0.17, { type: "triangle", wet: 0.4 }); tone(t + 0.13, 311, 0.06, 0.34, { type: "triangle", wet: 0.5 }); },
    listen: (t) => { glass(t, 932, 0.045, 0.2); glass(t + 0.09, 1397, 0.045, 0.42); },
    send: (t) => { air(t, 900, 0.05, 0.12, { a: 0.02, to: 3600, q: 0.9, wet: 0.3 }); tone(t + 0.02, 932, 0.035, 0.12, { to: 1245, wet: 0.5 }); },
  };

  const on = () => get(KEY, "on") !== "off";
  function play(name, force) {
    if (!SET[name] || (!on() && !force)) return false;
    const now = performance.now();
    if (now - (last[name] || -1e9) < 70) return false;  // never a burst of the same sound
    last[name] = now;
    try {
      if (!wake()) return false;
      SET[name](ac.currentTime + 0.012);
      return true;
    } catch (e) { return false; }  // no audio device: silence, never an error
  }

  /* The app's own controls: one listener for the page, so every button, switch, tab and list has its sound. Anything can
   * name its own with data-sound ("none" for silence). */
  function wirePage() {
    const ASKS = 'button, summary, [role="tab"], [role="radio"], [role="option"], .ocs-item, a[href]';
    document.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      const el = e.target.closest && e.target.closest(ASKS);
      if (!el || el.disabled || el.getAttribute("aria-disabled") === "true") return;
      const own = el.dataset.sound;
      if (own !== "none") play(own || "click");
    }, true);
    document.addEventListener("change", (e) => {
      const el = e.target;
      if (el && el.type === "checkbox") play(el.checked ? "on" : "off");
    }, true);
  }

  window.OculizSound = {
    play, on, wirePage,
    level: () => get(LEVEL, "medium"),
    set(v) { put(KEY, v ? "on" : "off"); if (v) play("on", true); },
    setLevel(v) { if (LEVELS[v]) { put(LEVEL, v); play("card"); } },
    names: Object.keys(SET),
  };
})();
