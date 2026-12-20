"""The user, 20 Dec 2026: "the pointer never arrived on the amazon page or elsewhere too... it arrived briefly inside
whatsapp and then went away". Each display has its own overlay, and a turn's events reach only the one that started it
(the orb's); a point on another display fell outside that window. Now the overlay passes the pointer's events to every
display, and each draws them only when the point is on it (the others hide their pointer). Windows and Mac alike: the
overlays and Tauri's events are the same on both."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

JS = r"""
const path = process.argv[2];
function display(x0, w) {
  delete require.cache[require.resolve(path)];
  require(path);
  const D = globalThis.OculizDriving;
  const mk = (tag) => { const n = { tag, children: [], className: "", style: { setProperty() {} }, textContent: "",
    parentNode: null, _cls: new Set(),
    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
    removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null; },
    setAttribute() {}, addEventListener() {}, getBoundingClientRect() { return {}; }, dataset: {} };
    n.classList = { add(...k) { k.forEach((x) => n._cls.add(x)); }, remove(...k) { k.forEach((x) => n._cls.delete(x)); },
                    contains(k) { return n._cls.has(k) || n.className.split(" ").includes(k); }, toggle() {} };
    return n; };
  const body = mk("body");
  const doc = { createElement: mk, createElementNS: (ns, tag) => mk(tag), body, getElementById: () => null };
  const h = { doc, toLocal: (x, y) => [x - x0, y], postJSON() {}, updateRegions() {},
              inside: (lx, ly) => lx >= 0 && ly >= 0 && lx < w && ly < 1080 };
  return { D, h, body };
}
const left = display(0, 1920), right = display(1920, 1920);
const both = (ev) => { left.D.handle(ev, left.h); right.D.handle(ev, right.h); };
const out = {};
// a click on the right display (Amazon in Edge): the right overlay rings it and shows the pointer, the left doesn't
both({ type: "driving", state: "show", screen: [2500, 400, 120, 30], text: "Click", ms: 50000 });
out.rightRing = right.body.children.some((c) => String(c.className).includes("driving-show"));
out.leftRing = left.body.children.some((c) => String(c.className).includes("driving-show"));
out.rightPointer = right.D._state().pointerOn; out.leftPointer = left.D._state().pointerOn;
// then a scroll on the left display (WhatsApp): the pointer moves there, the right one hides its own
both({ type: "driving", state: "point", screen: [600, 500, 40, 40] });
out.leftPointer2 = left.D._state().pointerOn; out.rightPointer2 = right.D._state().pointerOn;
console.log(JSON.stringify(out));
process.exit(0);
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_pointer_shows_on_the_display_where_oculiz_acts(tmp_path):
    f = tmp_path / "p.js"
    f.write_text(JS, encoding="utf-8")
    r = subprocess.run(["node", str(f), str(ROOT / "frontend" / "driving-bar.js")], capture_output=True, text=True,
                       timeout=30)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o == {"rightRing": True, "leftRing": False, "rightPointer": True, "leftPointer": False,
                 "leftPointer2": True, "rightPointer2": False}, o


def test_the_overlay_passes_the_pointer_to_every_display():
    js = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert 'case "driving": drivingEvent(ev); break;' in js
    assert 'emitAll("oc:driving-visual", { from: MON.index, ev })' in js
    assert 'listen("oc:driving-visual"' in js and "p.from !== MON.index" in js
    assert "inside: insideDisplay" in js
