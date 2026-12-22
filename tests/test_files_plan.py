"""Phase 7 step (d): the plan card for batches.

More than 3 changes: one card first, grouped by destination, written by
code; Confirm runs exactly the listed actions (each through the gate);
Cancel (or 60 s) runs nothing; a name clash gets " (2)"; empty_trash in a
plan still asks on its own; anything not on a confirmed plan asks as new.
Temp folder trees only."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.companion import act, files_loop
from files_harness import Cards, Host, Turn, approve, make_tree, quiet, reset, run_files, script_model, tree_of

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


def thirty(root: Path) -> tuple[dict, str]:
    spec = {**{f"IMG_{i:04}.jpg": f"img{i}" for i in range(20)}, **{f"doc{i:02}.pdf": f"pdf{i}" for i in range(10)}}
    make_tree(root, spec)
    reply = "```bash\nmv IMG_*.jpg Images/\nmv doc*.pdf Documents/\n```"
    return spec, reply


def tidy_turn(root: Path) -> Turn:
    return Turn("tidy this folder", str(root), scope=tuple((a, str(root)) for a in ("move", "make", "rename", "trash")))


def test_a_30_file_tidy_shows_one_card_and_confirm_runs_30_moves(tmp_path, monkeypatch, said):
    root = tmp_path / "Downloads"
    spec, reply = thirty(root)
    approve(root)
    script_model(monkeypatch, [reply])
    cards = Cards(monkeypatch, answers=["confirm"])
    t = tidy_turn(root)
    run_files(t)
    assert len(cards.shown) == 1
    card = t.of("confirm")[0]
    assert card["kind"] == "plan" and card["summary"] == "30 changes in Downloads"
    assert [x.replace("\\", "/") for x in card["lines"]] == ["20 images → Downloads/Images", "10 PDFs → Downloads/Documents"]  # native separators on Windows
    assert card["note"] == ""
    moves = t.steps("move")
    assert len(moves) == 30 and all(s["result"] == "ok" and s["tier"] == "reversible" for s in moves)
    assert all(s["gate"]["row"] == "in_scope" for s in moves)
    want = {**{f"Images/IMG_{i:04}.jpg": f"img{i}" for i in range(20)},
            **{f"Documents/doc{i:02}.pdf": f"pdf{i}" for i in range(10)}}
    assert tree_of(root) == want
    plan = t.steps("plan")[0]
    assert plan["result"] == "confirm" and plan["files"] == {"count": 30, "separate": 0}
    assert said[-1] == "Done: 30 changes."
    t.done()


@pytest.mark.parametrize("answer", ["cancel", "timeout"])
def test_cancel_or_no_answer_runs_nothing(tmp_path, monkeypatch, said, answer):
    root = tmp_path / "Downloads"
    spec, reply = thirty(root)
    approve(root)
    script_model(monkeypatch, [reply])
    if answer == "timeout":
        monkeypatch.setattr(act, "CONFIRM_TIMEOUT_S", 0.05)
        Cards(monkeypatch, answers=[])
    else:
        Cards(monkeypatch, answers=["cancel"])
    t = tidy_turn(root)
    run_files(t)
    assert tree_of(root) == spec
    assert t.steps("move") == [] and t.steps("plan")[0]["result"] == answer
    assert said[-1] == "Okay, I left everything as it was."
    t.done()


def test_a_name_clash_gets_2(tmp_path, monkeypatch, said):
    root = tmp_path / "Downloads"
    spec, reply = thirty(root)
    make_tree(root, {"Images/IMG_0003.jpg": "already there"})
    approve(root)
    script_model(monkeypatch, [reply])
    Cards(monkeypatch, answers=["confirm"])
    t = tidy_turn(root)
    run_files(t)
    tree = tree_of(root)
    assert tree["Images/IMG_0003.jpg"] == "already there"
    assert tree["Images/IMG_0003 (2).jpg"] == "img3"
    t.done()


def test_empty_trash_in_a_plan_asks_on_its_own(tmp_path, monkeypatch, said):
    root = make_tree(tmp_path / "Downloads", {f"setup{i}.dmg": str(i) for i in range(5)})
    approve(root)
    script_model(monkeypatch, ["```bash\nrm setup*.dmg\noculiz empty-trash\n```"])
    cards = Cards(monkeypatch, answers=["confirm", "cancel"])
    t = Turn("trash the installers and empty the trash", str(root),
             scope=(("trash", str(root)), ("delete", str(root))))
    run_files(t)
    kinds = [e.get("kind") for e in t.of("confirm")]
    assert kinds == ["plan", None] and len(cards.shown) == 2
    plan = t.of("confirm")[0]
    assert plan["lines"] == ["5 installers → Trash"] and "Delete everything in Oculiz's trash" in plan["note"]
    assert [s["result"] for s in t.steps("trash")] == ["ok"] * 5
    empty = t.steps("empty_trash")[0]
    assert empty["tier"] == "irreversible" and empty["result"].startswith("asked:irreversible")
    assert empty["gate"]["answer"] == "cancel"
    assert len(list(Path(t.files_journal[0]["to"]).parent.iterdir())) == 5  # still in Oculiz's trash
    t.done()


def test_three_or_fewer_changes_have_no_card(tmp_path, monkeypatch, said):
    root = make_tree(tmp_path / "Downloads", {"a.jpg": "a", "b.jpg": "b", "c.jpg": "c"})
    approve(root)
    script_model(monkeypatch, ["```bash\nmv a.jpg b.jpg c.jpg Images/\n```"])
    cards = Cards(monkeypatch)
    t = tidy_turn(root)
    run_files(t)
    assert cards.shown == [] and len(tree_of(root)) == 3 and all(k.startswith("Images/") for k in tree_of(root))
    t.done()


def test_a_confirmed_plan_covers_exactly_its_actions(tmp_path, monkeypatch, said):
    """Addition 4: anything proposed after Confirm that wasn't on the card goes
    through the gate as new and asks, even inside the task's scope."""
    root = tmp_path / "Downloads"
    spec, reply = thirty(root)
    make_tree(root, {"extra.jpg": "x", "late.pdf": "y"})
    approve(root)
    script_model(monkeypatch, [reply])
    Cards(monkeypatch, answers=["confirm", "cancel", "cancel"])
    t = tidy_turn(root)
    run_files(t)
    assert t.files_plan is not None
    host = Host()
    extra = act.Action("move", {"src": str(root / "extra.jpg"), "dst": str(root / "Images")})
    changed = act.Action("move", {"src": str(root / "late.pdf"), "dst": str(root / "Images")})
    res = asyncio.run(files_loop.apply(t, host, [extra, changed], plan=t.files_plan))
    assert [r.status for r in res] == ["declined", "declined"]
    asked = [s for s in t.steps("move") if s["result"].startswith("asked:")]
    assert [s["gate"]["row"] for s in asked] == ["not_on_plan", "not_on_plan"]
    assert t.of("confirm")[-1]["note"] == "This wasn't on the plan you confirmed."
    assert (root / "extra.jpg").exists() and (root / "late.pdf").exists()
    t.done()


def test_the_card_text_is_written_by_code_one_line_each(tmp_path):
    root = tmp_path / "Downloads"
    acts = [act.Action("move", {"src": str(root / f"a{i}.png"), "dst": str(root / "<b>Odd</b>\n\tName")})
            for i in range(4)]
    lines = files_loop.plan_lines(acts, str(root))
    assert [x.replace("\\", "/") for x in lines] == ["4 images → Downloads/<b>Odd</b> Name"]  # native separators on Windows
    long = [act.Action("move", {"src": str(root / "a.png"), "dst": str(root / ("x" * 200))})]
    assert len(files_loop.plan_lines(long, str(root))[0]) < 80


NODE = r"""
const card = require(process.argv[2]);
function el(tag) {
  return { tag, children: [], listeners: {}, _text: "", attrs: {}, className: "",
    appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(k, f) { this.listeners[k] = f; },
    set textContent(v) { this._text = String(v); }, get textContent() { return this._text; },
    set innerHTML(v) { throw new Error("innerHTML"); } };
}
const c = card.build({ createElement: el }, JSON.parse(process.argv[3]), { confirm() {}, cancel() {} });
const plan = c.el.children.find((x) => x.className === "cc-plan");
const buttons = c.el.children[c.el.children.length - 1];
const toggle = c.el.children.find((x) => x.className === "cc-script-toggle");
const pre = c.el.children.find((x) => x.className === "cc-script");
const script = toggle ? { label: toggle._text, hidden: pre.hidden, text: pre._text } : null;
if (toggle) { toggle.listeners.click({ stopPropagation() {} }); script.after = { label: toggle._text, hidden: pre.hidden }; }
console.log(JSON.stringify({ lines: plan.children.map((x) => x._text),
  buttons: buttons.children.map((b) => b._text), enter: card.keyAnswer("Enter", "plan"),
  esc: card.keyAnswer("Escape", "plan"), script }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_card_shows_the_lines_as_text(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    ev = {"id": "p1", "kind": "plan", "summary": "30 changes in Downloads",
          "lines": ["20 images → Downloads/Images", "<img src=x onerror=alert(1)> → Downloads/x"], "note": ""}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30, encoding="utf-8")  # not the Windows ANSI page
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["lines"] == ev["lines"]  # as text: the HTML is shown, never run
    assert got["buttons"] == ["Cancel", "Confirm"] and (got["enter"], got["esc"]) == ("confirm", "cancel")
    assert got["script"] is None  # no script, no toggle


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_show_script_reveals_the_script_as_text(tmp_path):
    """Phase 7.2 (e): the raw script sits behind "Show details" (phase 8's name), hidden until
    clicked, and is set as text: HTML in it is shown, never run."""
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    script = 'mkdir Images\nmv "<img src=x onerror=alert(1)>.png" Images/'
    ev = {"id": "p1", "kind": "plan", "summary": "4 changes in Downloads", "lines": ["4 images → Downloads/Images"],
          "note": "", "script": script}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)["script"]
    assert got == {"label": "Show details", "hidden": True, "text": script,
                   "after": {"label": "Hide details", "hidden": False}}


def test_the_plan_event_carries_the_script_as_written(tmp_path, monkeypatch, said):
    root = tmp_path / "Downloads"
    spec, reply = thirty(root)
    approve(root)
    script_model(monkeypatch, [reply])
    Cards(monkeypatch, answers=["confirm"])
    t = tidy_turn(root)
    run_files(t)
    card = t.of("confirm")[0]
    assert card["script"] == "mv IMG_*.jpg Images/\nmv doc*.pdf Documents/"
    rec = t.done()
    assert "IMG_*" not in json.dumps(rec)  # the script is never traced
