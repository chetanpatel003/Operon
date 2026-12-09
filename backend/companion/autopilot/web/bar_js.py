"""The page-side script of the web lane: the "Oculiz is driving" bar and the user-activity listeners.

It is injected into every page and frame of Oculiz's own window (context.add_init_script). Kept as a Python string,
not a .js file, so a packaged build needs no extra data file.

- Only TRUSTED events count (event.isTrusted): a page's own dispatchEvent() never pauses or stops anything.
- The bridge to Python is a binding with a random per-launch name; the script takes it into a closure and deletes it
  from `window`, and every call carries a random per-launch token that Python checks. A page that finds neither
  can't forge a signal.
- Signals: "user" (the user moved the mouse, typed, scrolled or clicked in the window), "stop" (Esc),
  "stop_button", "takeover" and "resume" (the bar's buttons).
- The bar lives in a CLOSED shadow root on <html> (not in <body>, so it never shows in the page's text, and the page
  can't reach it), and only its buttons take the pointer, so it never hides a page control from a click.
"""

BAR_JS = r"""
(() => {
  const NAME = '__NAME__', TOKEN = '__TOKEN__';
  const send = window[NAME];
  if (typeof send !== 'function') return;
  try { delete window[NAME]; } catch (e) {}
  const emit = (kind) => { try { send(TOKEN, kind); } catch (e) {} };
  let lx = null, ly = null;
  const opts = { capture: true, passive: true };
  // A stationary pointer over a page that moves under it makes the browser send "fake" mouse moves with the same
  // screen position: only a real change of position is the user.
  addEventListener('mousemove', (e) => {
    if (!e.isTrusted) return;
    const x = e.screenX, y = e.screenY;
    if (lx === null) { lx = x; ly = y; return; }
    if (Math.abs(x - lx) + Math.abs(y - ly) >= 3) { lx = x; ly = y; emit('user'); }
  }, opts);
  addEventListener('mousedown', (e) => { if (e.isTrusted) emit('user'); }, opts);
  addEventListener('wheel', (e) => { if (e.isTrusted) emit('user'); }, opts);
  addEventListener('keydown', (e) => { if (e.isTrusted) emit(e.key === 'Escape' ? 'stop' : 'user'); }, opts);
  if (window !== window.top) return;

  let host = null, msg = null, take = null, resume = null;
  const el = (tag, css, text) => { const n = document.createElement(tag); if (css) n.setAttribute('style', css); if (text) n.textContent = text; return n; };
  const BTN = 'all:initial;font:600 12px -apple-system,Segoe UI,sans-serif;color:#fff;background:#3b4252;border-radius:6px;padding:3px 9px;margin-left:8px;cursor:pointer;pointer-events:auto';
  const build = () => {
    if ((host && host.isConnected) || !document.documentElement) return;
    host = el('div', 'all:initial;position:fixed;top:8px;left:50%;transform:translateX(-50%);z-index:2147483647;pointer-events:none');
    const root = host.attachShadow({ mode: 'closed' });
    const bar = el('div', 'all:initial;display:flex;align-items:center;font:600 12px -apple-system,Segoe UI,sans-serif;color:#fff;background:rgba(30,34,44,.92);border-radius:999px;padding:5px 8px 5px 12px;box-shadow:0 2px 10px rgba(0,0,0,.35);pointer-events:none');
    msg = el('span', 'all:initial;font:600 12px -apple-system,Segoe UI,sans-serif;color:#fff;pointer-events:none', 'Oculiz is driving');
    take = el('button', BTN, 'Take over');
    resume = el('button', BTN + ';background:#2f7d4f;display:none', 'Carry on');
    const stop = el('button', BTN + ';background:#a33a3a', 'Stop');
    take.addEventListener('click', (e) => { if (e.isTrusted) emit('takeover'); });
    resume.addEventListener('click', (e) => { if (e.isTrusted) emit('resume'); });
    stop.addEventListener('click', (e) => { if (e.isTrusted) emit('stop_button'); });
    [msg, take, resume, stop].forEach((n) => bar.appendChild(n));
    root.appendChild(bar);
    document.documentElement.appendChild(host);
  };
  addEventListener('__oculiz_state_' + TOKEN, (e) => {
    build();
    const p = !!(e.detail && e.detail.paused);
    if (msg) { msg.textContent = p ? "You're in control" : 'Oculiz is driving'; take.style.display = p ? 'none' : ''; resume.style.display = p ? '' : 'none'; }
  });
  build();
  new MutationObserver(build).observe(document, { childList: true });
  document.addEventListener('DOMContentLoaded', build);
})();
"""
