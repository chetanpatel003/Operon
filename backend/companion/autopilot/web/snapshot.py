"""What the web lane sees: the in-page snapshot (a numbered control list and the page's text) and the ref table.

Nothing here imports Playwright. The JavaScript runs inside the page (through Playwright's evaluate) and only READS:
it lists the interactive controls the user can see, never a hidden one, never the value of a secure field.

Secure fields (Tier 4 for typing, the driver refuses them itself): a password input, a masked input
(-webkit-text-security), an autocomplete of current-password, new-password, one-time-code or any cc-* card field, and
a field whose name, id, placeholder or label names a card number, CVV, national ID, SSN, passport, OTP or the like.
The check errs on the side of flagging: a wrongly flagged field only goes to the user.
"""

from __future__ import annotations

from typing import Optional

from ..types import Control

MAX_CONTROLS = 150  # what is on screen or near it (one screen above and below), at most this many
MAX_TEXT = 8000  # characters of page text returned as DATA

# Runs on one element. Used by the snapshot and again right before typing (the page may have changed the field).
IS_SECURE_JS = r"""
(el) => {
  const tag = (el.tagName || '').toLowerCase();
  if (tag !== 'input' && tag !== 'textarea' && !el.isContentEditable && el.getAttribute('role') !== 'textbox') return false;
  const type = (el.getAttribute('type') || '').toLowerCase();
  if (type === 'password') return true;
  try { const cs = getComputedStyle(el); if ((cs.webkitTextSecurity || cs.getPropertyValue('-webkit-text-security') || 'none') !== 'none') return true; } catch (e) {}
  const ac = (el.getAttribute('autocomplete') || '').toLowerCase().split(/\s+/);
  const SECRET_AC = ['current-password', 'new-password', 'one-time-code', 'cc-number', 'cc-csc', 'cc-exp', 'cc-exp-month', 'cc-exp-year', 'cc-type'];
  if (ac.some((t) => SECRET_AC.includes(t))) return true;
  let words = [el.getAttribute('name'), el.id, el.getAttribute('placeholder'), el.getAttribute('aria-label'), el.getAttribute('data-kind')].join(' ');
  try { if (el.labels) words += ' ' + Array.from(el.labels).map((l) => l.textContent).join(' '); } catch (e) {}
  words = words.toLowerCase().replace(/[_\-.]+/g, ' ');
  return /\b(cvv|cvc|csc|card ?number|credit ?card|debit ?card|national ?id|id ?number|ssn|social security|aadhaar|aadhar|passport|one ?time|otp|verification code|security code|2fa|passcode|pin ?number)\b/.test(words);
}
"""

SNAPSHOT_JS = r"""
(args) => {
  const isSecure = (""" + IS_SECURE_JS.strip() + r""");
  const MAXN = args.max, vh = window.innerHeight || 800, vw = window.innerWidth || 1200, isTop = window === window.top;
  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[contenteditable=""],[contenteditable="true"],' +
    '[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],[role=menuitemcheckbox],' +
    '[role=menuitemradio],[role=option],[role=switch],[role=combobox],[role=textbox],[role=searchbox],[role=slider]';
  const clip = (s, n) => { s = (s || '').replace(/\s+/g, ' ').trim(); return s.length > (n || 100) ? s.slice(0, n || 100) : s; };
  const textOf = (n) => clip((n.innerText !== undefined ? n.innerText : n.textContent) || '', 200);
  const collect = (root, out) => {
    root.querySelectorAll(SEL).forEach((e) => out.push(e));
    root.querySelectorAll('*').forEach((e) => { if (e.shadowRoot) collect(e.shadowRoot, out); });
    return out;
  };
  const ROLES = { button: 'button', link: 'link', checkbox: 'checkbox', radio: 'radio', tab: 'tab', menuitem: 'menuitem',
    menuitemcheckbox: 'menuitem', menuitemradio: 'menuitem', option: 'option', switch: 'checkbox', combobox: 'combobox',
    textbox: 'textbox', searchbox: 'textbox', slider: 'slider' };
  const roleOf = (el) => {
    const ar = (el.getAttribute('role') || '').split(' ')[0];
    if (ROLES[ar]) return ROLES[ar];
    const t = el.tagName.toLowerCase();
    if (t === 'a') return 'link';
    if (t === 'button' || t === 'summary') return 'button';
    if (t === 'select') return 'combobox';
    if (t === 'textarea') return 'textbox';
    if (t === 'input') {
      const ty = (el.type || 'text').toLowerCase();
      if (['button', 'submit', 'reset', 'image', 'file', 'color'].includes(ty)) return 'button';
      if (ty === 'checkbox') return 'checkbox';
      if (ty === 'radio') return 'radio';
      if (ty === 'range') return 'slider';
      return 'textbox';
    }
    return el.isContentEditable ? 'textbox' : 'button';
  };
  const labelText = (l) => { const c = l.cloneNode(true); c.querySelectorAll('input,select,textarea,button').forEach((x) => x.remove()); return clip(c.textContent, 100); };
  const nameOf = (el) => {
    const al = el.getAttribute('aria-label'); if (al && al.trim()) return clip(al);
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = lb.split(/\s+/).map((id) => { const e = document.getElementById(id); return e ? textOf(e) : ''; }).join(' ').trim(); if (t) return clip(t); }
    const tag = el.tagName.toLowerCase();
    try { if (el.labels && el.labels.length) { const t = Array.from(el.labels).map(labelText).join(' ').trim(); if (t) return clip(t); } } catch (e) {}
    if (tag === 'input') {
      const ty = (el.type || '').toLowerCase();
      if (['button', 'submit', 'reset'].includes(ty)) return clip(el.value || (ty === 'submit' ? 'Submit' : ty === 'reset' ? 'Reset' : ''));
      if (ty === 'image') return clip(el.alt || el.title || 'Submit');
      if (ty === 'file') return clip(el.title || 'Choose file');
    }
    if (['a', 'button', 'summary'].includes(tag) || el.getAttribute('role')) {
      const t = textOf(el); if (t) return t;
      const img = el.querySelector('img[alt]'); if (img && img.alt) return clip(img.alt);
    }
    return clip(el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('name') || '');
  };
  const visible = (el, rect) => {
    if (!el.getClientRects().length || rect.width <= 0 || rect.height <= 0) return false;
    const cs = getComputedStyle(el);
    if (cs.visibility !== 'visible' || cs.display === 'none' || parseFloat(cs.opacity) === 0) return false;
    for (let p = el.parentElement, i = 0; p && i < 40; p = p.parentElement, i++) { if (getComputedStyle(p).opacity === '0') return false; }
    return true;
  };
  const deepActive = () => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return a; };
  const seg = (el) => { let i = 0; for (let s = el.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === el.tagName) i++; return el.tagName.toLowerCase() + ':' + i; };
  const pathOf = (el, role, perParent) => {
    const segs = [];
    for (let p = el.parentElement || (el.getRootNode() && el.getRootNode().host); p && p !== document.documentElement && segs.length < 5;
         p = p.parentElement || (p.getRootNode() && p.getRootNode().host)) segs.unshift(seg(p));
    const key = el.parentElement || el.getRootNode();
    const m = perParent.get(key) || {}; const i = m[role] || 0; m[role] = i + 1; perParent.set(key, m);
    return ['web'].concat(segs, [role + ':' + i]);
  };
  const els = collect(document, []);
  const perParent = new Map(), items = [], kept = [];
  const active = deepActive();
  for (const el of els) {
    const rect = el.getBoundingClientRect();
    if (isTop && (rect.bottom < -vh || rect.top > 2 * vh)) continue;  // off screen by more than a screen
    if (!visible(el, rect)) continue;
    if (items.length >= MAXN) break;
    const role = roleOf(el), tag = el.tagName.toLowerCase();
    const secure = isSecure(el);
    const st = [];
    if (el.disabled || el.getAttribute('aria-disabled') === 'true' || (el.closest && el.closest('fieldset[disabled]'))) st.push('disabled');
    if (el.checked || el.getAttribute('aria-checked') === 'true') st.push('checked');
    if (el.getAttribute('aria-expanded') === 'true' || (tag === 'summary' && el.parentElement && el.parentElement.open)) st.push('expanded');
    if (el.required || el.getAttribute('aria-required') === 'true') st.push('required');
    if (el.readOnly || el.getAttribute('aria-readonly') === 'true') st.push('readonly');
    if (el.getAttribute('aria-selected') === 'true') st.push('selected');
    if (el.getAttribute('aria-pressed') === 'true') st.push('pressed');
    if (el === active) st.push('focused');
    let value = null;
    if (!secure) {
      if (tag === 'select') value = Array.from(el.selectedOptions || []).map((o) => clip(o.textContent, 80)).join(', ');
      else if ((tag === 'input' && role === 'textbox') || tag === 'textarea') value = clip(el.value, 200);
      else if (el.isContentEditable) value = clip(el.textContent, 200);
      else if (role === 'slider') value = el.getAttribute('aria-valuenow') || (tag === 'input' ? el.value : null);
    }
    // F241 (UIX-T): a link's destination, resolved by the browser (el.href is absolute); only http(s)
    const dest = (tag === 'a' && el.href && /^https?:/i.test(el.href)) ? String(el.href).slice(0, 2000) : null;
    items.push({ i: kept.length, role, name: nameOf(el), state: st, value, secure, dest,
                 box: [rect.x, rect.y, rect.width, rect.height], path: pathOf(el, role, perParent) });
    kept.push(el);
  }
  window.__oculizEls = kept;
  const raw = document.body ? (document.body.innerText || '') : '';
  return { docId: String(performance.timeOrigin), url: location.href, title: document.title,
           text: raw.replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim().slice(0, args.maxText),
           items };
}
"""

# A cheap fingerprint of the page, to tell whether an action changed anything (never leaves this process; a secure
# field's value is not read).
SIGNATURE_JS = r"""
() => {
  const isSecure = (""" + IS_SECURE_JS.strip() + r""");
  const vals = Array.from(document.querySelectorAll('input,textarea,select')).map((e) => isSecure(e) ? '*' : (e.type || '') + ':' + (e.value || '') + ':' + (e.checked ? 1 : 0)).join('|');
  return [location.href, document.title, document.body ? document.body.innerText : '', Math.round(window.scrollY),
          document.querySelectorAll('*').length, vals].join('␟');
}
"""


class RefTable:
    """Gives each control its @ref. Within one page the same control keeps its ref (matched by role, name and tree
    path); after a navigation (a new document) every control gets a fresh ref, so an old ref never lands on a
    different page's control. Refs only grow: a ref that isn't in the latest look is refused (no_such_control)."""

    def __init__(self) -> None:
        self._next = 1
        self._doc: Optional[str] = None
        self._by_key: dict[tuple, int] = {}

    def assign(self, doc_id: str, items: list[dict]) -> list[int]:
        if doc_id != self._doc:
            self._doc, self._by_key = doc_id, {}
        refs, seen = [], {}
        for it in items:
            key = (it["role"], it["name"], tuple(it["path"]))
            ref = self._by_key.get(key)
            if ref is None or ref in seen.values():
                ref = self._next
                self._next += 1
            seen[key] = ref
            refs.append(ref)
        self._by_key = seen
        return refs


def to_control(ref: int, it: dict, offset: tuple[float, float] = (0.0, 0.0)) -> Control:
    box = it.get("box")
    return Control(
        ref=ref, role=it["role"], name=it["name"], state=frozenset(it.get("state") or ()),
        value=None if it.get("secure") else it.get("value"),
        box=(box[0] + offset[0], box[1] + offset[1], box[2], box[3]) if box else None,
        fingerprint={"role": it["role"], "name": it["name"], "path": list(it["path"])},
        secure=bool(it.get("secure")), hidden=False, destination=it.get("dest") or None)
