"""T9 (step c part): the picker and choice cards in the overlay
(frontend/confirm-card.js): rows and choices set as text (names from the disk
and the model's question are never HTML), at most 5, Cancel, Esc cancels,
Enter never picks (click only); Show details on the plan card."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = r"""
const card = require(process.argv[2]);
function el(tag) {
  const e = { tag, children: [], className: "", listeners: {}, hidden: false, _text: "",
    appendChild(c) { this.children.push(c); return c; }, setAttribute() {},
    addEventListener(k, f) { this.listeners[k] = f; } };
  Object.defineProperty(e, "textContent", { get() { return this._text; }, set(v) { this._text = String(v); } });
  Object.defineProperty(e, "innerHTML", { set() { throw new Error("innerHTML used"); } });
  return e;
}
const answers = [];
const ev = JSON.parse(process.argv[3]);
const c = card.build({ createElement: el }, ev, { confirm() { answers.push("confirm"); }, cancel() { answers.push("cancel"); },
  answer(a) { answers.push(a); } });
const find = (cls) => c.el.children.find((x) => (x.className || "").split(" ").includes(cls));
const out = { hint: find("cc-hint")._text, enter: card.keyAnswer("Enter", ev.kind), esc: card.keyAnswer("Escape", ev.kind) };
const picker = find("cc-picker");
if (picker) {
  out.rows = picker.children.map((b) => [b.className, b.children[0]._text, b.children[1]._text]);
  picker.children[1].listeners.click({ stopPropagation() {} });
  out.more = find("cc-more") ? find("cc-more")._text : null;
  const actions = find("cc-actions");
  out.buttons = actions.children.map((b) => b._text);
  actions.children[0].listeners.click({ stopPropagation() {} });
}
const choices = find("cc-choices");
if (choices) {
  out.choices = choices.children.map((b) => b._text);
  choices.children[0].listeners.click({ stopPropagation() {} });
}
out.answers = answers;
console.log(JSON.stringify(out));
"""

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")


def build(tmp_path, ev):
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_picker_rows_as_text_click_only(tmp_path):
    evil = "<img src=x onerror=alert(1)>.pdf"
    rows = [{"name": evil, "where": "Downloads", "date": "today", "kind": "pdf"}] + \
        [{"name": f"r{i}.pdf", "where": "Documents", "date": f"{i} days ago", "kind": "image"} for i in range(6)]
    got = build(tmp_path, {"id": "p", "kind": "picker", "summary": "Which one?", "rows": rows,
                           "more": "Showing 5 of 12, say more to narrow it"})
    assert len(got["rows"]) == 5
    assert got["rows"][0] == ["cc-pick cc-kind-pdf", evil, "Downloads · today"]
    assert got["rows"][1][0] == "cc-pick cc-kind-image"
    assert got["more"] == "Showing 5 of 12, say more to narrow it" and got["buttons"] == ["Cancel"]
    assert got["answers"] == ["pick:1", "cancel"]
    assert (got["enter"], got["esc"]) == ("", "cancel") and "click" in got["hint"].lower()


@needs_node
def test_choice_card(tmp_path):
    got = build(tmp_path, {"id": "c", "kind": "choice", "summary": "Which invoice?",
                           "choices": [{"answer": f"choice:{i}", "label": f"<b>{i}</b>"} for i in range(7)]})
    assert got["choices"] == [f"<b>{i}</b>" for i in range(5)]
    assert got["answers"] == ["choice:0"] and (got["enter"], got["esc"]) == ("", "cancel")


def test_overlay_never_answers_a_picker_by_voice():
    js = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert 'confirmCard.kind === "picker" || confirmCard.kind === "choice"' in js
    assert 'r.answer === "click_only"' in js


KEYS = r"""
const card = require(process.argv[2]);
function el(tag) {
  const e = { tag, children: [], className: "", listeners: {}, hidden: false, _text: "", type: "",
    appendChild(c) { this.children.push(c); return c; }, setAttribute() {},
    addEventListener(k, f) { this.listeners[k] = f; } };
  Object.defineProperty(e, "textContent", { get() { return this._text; }, set(v) { this._text = String(v); } });
  return e;
}
const out = {};
for (const ev of JSON.parse(process.argv[3])) {
  const c = card.build({ createElement: el }, ev, { confirm() {}, cancel() {}, answer() {} });
  out[ev.kind] = { tag: c.confirmButton && c.confirmButton.tag, type: c.confirmButton && c.confirmButton.type };
}
console.log(JSON.stringify(out));
"""


@needs_node
def test_every_card_is_keyboard_reachable(tmp_path):
    """T9: each card's first control is a real <button> (Tab reaches it; the overlay focuses it)."""
    h = tmp_path / "k.js"
    h.write_text(KEYS, encoding="utf-8")
    evs = [{"id": "1", "kind": "picker", "summary": "Which one?", "rows": [{"name": "a", "where": "x", "date": "d"}]},
           {"id": "2", "kind": "choice", "summary": "Which?", "choices": [{"answer": "choice:0", "label": "A"}]},
           {"id": "3", "kind": "plan", "summary": "4 changes", "lines": ["x"]},
           {"id": "4", "kind": "confirm", "summary": "Quit Spotify?"}]
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(evs)],
                         capture_output=True, text=True, timeout=30, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert all(v == {"tag": "button", "type": "button"} for v in got.values()), got
