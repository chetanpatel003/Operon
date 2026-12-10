"""The page-side script of the web lane: the "Oculiz is driving" bar and the user-activity listeners.

It is injected into every page and frame of Oculiz's own window (context.add_init_script). Kept as a Python string,
not a .js file, so a packaged build needs no extra data file.

- Only TRUSTED events count (event.isTrusted): a page's own dispatchEvent() never pauses or stops anything.
- The bridge to Python is a binding with a random per-launch name; the script takes it into a closure (as soon as it
  exists: in a window.open() popup it can arrive late) and deletes it from `window`, and every call carries a random
  per-launch token that Python checks. Nothing here hands the token or the bridge to page code.
- Signals: "user" (the user moved the mouse, typed, scrolled or clicked in the window), "stop" (Esc),
  "stop_button", "takeover" and "resume" (the bar's buttons).
- A popup made with window.open() keeps its window object (but loses its timers and the bar in the old document) when
  it navigates from about:blank to its page, and init scripts don't run again. window.py therefore runs this script
  again after each page load; the GUARD makes that only put back the listeners and the bar.
- The bar lives in a CLOSED shadow root on <html> (not in <body>, so it never shows in the page's text, and the page
  can't reach it), and only its buttons take the pointer, so it never hides a page control from a click.
- The bar's LAYOUT NEVER CHANGES with the state. Take over, Carry on and Stop always have the same place and size
  (Carry on is only invisible while driving), so a pointer on its way to a button never finds another one there. (In
  the first real runs, the mouse moving toward the bar paused the driver, the bar swapped Take over for Carry on under
  the pointer, and the click was taken as "carry on": Take over was never seen.) Take over works also while the driver
  is paused by the user's activity: it turns that into a hold that lasts until Carry on.
- Diagnostics (a Window made with diagnostics=True only): every trusted pointer event on the bar and every trusted
  click or press anywhere in the page is sent to Python (kind "diag:<json>": type, target, position, time, whether the
  point is on the bar), so a human run can show whether a click reached the page and what it hit.
- window[GUARD]('probe') returns where the bar and its buttons are and whether each button is the topmost thing at
  its centre; it reveals nothing secret.
"""

BAR_JS = r"""
(() => {
  const NAME = '__NAME__', TOKEN = '__TOKEN__', DIAG = '__DIAG__' === '1', GUARD = '__oculiz_bar_' + TOKEN;
  // Run again on the same window (window.py does this after each load, see above): put things back, change nothing.
  if (window[GUARD]) { try { window[GUARD](); } catch (e) {} return; }
  let send = null;
  const grab = () => {
    if (!send && typeof window[NAME] === 'function') { send = window[NAME]; try { delete window[NAME]; } catch (e) {} }
  };
  grab();
  const emit = (kind) => { grab(); if (send) { try { send(TOKEN, kind); } catch (e) {} } };
  const diag = (o) => { if (DIAG) { o.t = Date.now(); o.page = location.href.slice(0, 60); emit('diag:' + JSON.stringify(o)); } };
  let host = null, root = null, msg = null, take = null, resume = null, stopBtn = null, isPaused = false;
  const describe = (n) => {
    if (!n || !n.tagName) return String(n);
    if (n === host) return 'oculiz-bar-host';
    return n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + ((n.textContent || '').trim() ? ' "' + n.textContent.trim().slice(0, 24) + '"' : '');
  };
  const onBar = (x, y) => {
    if (!take) return false;
    const a = take.getBoundingClientRect(), c = stopBtn.getBoundingClientRect(), m = msg.getBoundingClientRect();
    return x >= m.x && x <= c.right && y >= Math.min(m.y, a.y) && y <= Math.max(m.bottom, a.bottom);
  };
  let lx = null, ly = null;
  const opts = { capture: true, passive: true };
  // A stationary pointer over a page that moves under it makes the browser send "fake" mouse moves with the same
  // screen position: only a real change of position is the user.
  const onMove = (e) => {
    if (!e.isTrusted) return;
    const x = e.screenX, y = e.screenY;
    if (lx === null) { lx = x; ly = y; return; }
    if (Math.abs(x - lx) + Math.abs(y - ly) >= 3) { lx = x; ly = y; emit('user'); }
  };
  const onPress = (e) => {
    if (!e.isTrusted) return;
    if (e.type === 'mousedown') emit('user');
    if (DIAG) diag({ ev: e.type, at: 'page', target: describe(e.target), x: e.clientX, y: e.clientY, onBar: onBar(e.clientX, e.clientY) });
  };
  const onWheel = (e) => { if (e.isTrusted) emit('user'); };
  const onKey = (e) => { if (e.isTrusted) emit(e.key === 'Escape' ? 'stop' : 'user'); };
  // (adding the same function again is a no-op, so this is also how a later run puts back what a new page lost)
  const attach = () => {
    addEventListener('mousemove', onMove, opts);
    addEventListener('mousedown', onPress, opts);
    addEventListener('pointerdown', onPress, opts);
    addEventListener('click', onPress, opts);
    addEventListener('wheel', onWheel, opts);
    addEventListener('keydown', onKey, opts);
  };
  attach();
  if (window !== window.top) {
    try { Object.defineProperty(window, GUARD, { value: () => { attach(); }, enumerable: false, configurable: true }); } catch (e) {}
    return;
  }

  const el = (tag, css, text) => { const n = document.createElement(tag); if (css) n.setAttribute('style', css); if (text) n.textContent = text; return n; };
  const FONT = 'font:600 12px -apple-system,Segoe UI,sans-serif;color:#fff';
  const BTN = 'all:initial;' + FONT + ';background:#3b4252;border-radius:6px;padding:3px 9px;margin-left:8px;cursor:pointer;pointer-events:auto;text-align:center';
  const show = () => {
    if (!msg) return;
    msg.textContent = isPaused ? "You're in control" : 'Oculiz is driving';
    resume.style.visibility = isPaused ? 'visible' : 'hidden';  // it keeps its place either way: nothing moves
  };
  const build = () => {
    // (not host.isConnected: a bar left in the replaced about:blank document still counts as connected there)
    if (!document.documentElement || (host && document.documentElement.contains(host))) return;
    host = el('div', 'all:initial;position:fixed;top:8px;left:50%;transform:translateX(-50%);z-index:2147483647;pointer-events:none');
    root = host.attachShadow({ mode: 'closed' });
    const bar = el('div', 'all:initial;display:flex;align-items:center;' + FONT + ';background:rgba(30,34,44,.92);border-radius:999px;padding:5px 8px 5px 12px;box-shadow:0 2px 10px rgba(0,0,0,.35);pointer-events:none');
    msg = el('span', 'all:initial;' + FONT + ';display:inline-block;min-width:118px;pointer-events:none', 'Oculiz is driving');
    take = el('button', BTN + ';min-width:66px', 'Take over');
    resume = el('button', BTN + ';background:#2f7d4f;min-width:56px;visibility:hidden', 'Carry on');
    stopBtn = el('button', BTN + ';background:#a33a3a;min-width:36px', 'Stop');
    take.addEventListener('click', (e) => { if (e.isTrusted) emit('takeover'); });
    resume.addEventListener('click', (e) => { if (e.isTrusted) emit('resume'); });
    stopBtn.addEventListener('click', (e) => { if (e.isTrusted) emit('stop_button'); });
    if (DIAG) {
      for (const type of ['pointerover', 'pointerdown', 'pointerup', 'click']) {
        bar.addEventListener(type, (e) => {
          if (e.isTrusted) diag({ ev: type, at: 'bar', target: ((e.target && e.target.textContent) || '').trim().slice(0, 24) || e.target.tagName, x: e.clientX, y: e.clientY });
        }, true);
      }
    }
    [msg, take, resume, stopBtn].forEach((n) => bar.appendChild(n));
    root.appendChild(bar);
    document.documentElement.appendChild(host);
    show();
  };
  const probe = () => {
    build();
    const hostTop = (x, y) => { try { return document.elementsFromPoint(x, y)[0] === host; } catch (e) { return false; } };
    const buttons = [['Take over', take], ['Carry on', resume], ['Stop', stopBtn]].map(([name, b]) => {
      const r = b.getBoundingClientRect(), cx = r.x + r.width / 2, cy = r.y + r.height / 2, cs = getComputedStyle(b);
      const visible = cs.visibility !== 'hidden' && cs.display !== 'none' && r.width > 0 && r.height > 0;
      return { name, x: r.x, y: r.y, w: r.width, h: r.height, visible, pointerEvents: cs.pointerEvents,
               hostTop: visible && hostTop(cx, cy), buttonTop: visible && root.elementFromPoint(cx, cy) === b };
    });
    const hs = getComputedStyle(host);
    return { text: msg.textContent, z: hs.zIndex, hostPointerEvents: hs.pointerEvents, position: hs.position, buttons,
             viewport: [innerWidth, innerHeight] };
  };
  addEventListener('__oculiz_state_' + TOKEN, (e) => {
    isPaused = !!(e.detail && e.detail.paused);
    build();
    show();
  });
  try { Object.defineProperty(window, GUARD, { value: (cmd) => { if (cmd === 'probe') return probe(); attach(); build(); }, enumerable: false, configurable: true }); } catch (e) {}
  build();
  new MutationObserver(build).observe(document, { childList: true });
  window.addEventListener('DOMContentLoaded', build, true);
  window.addEventListener('load', build, true);
})();
"""
