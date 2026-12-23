"""P10: with nobody there, a run does exactly what the user approved when making the automation: each kind to
the folder the card named, nothing else. And a run can be stopped between files."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

import files_terminal_harness as H
from backend import automations, testclock
from backend.agents import jobs
from backend.companion import grants
from backend.companion.platform import files as F
from backend.companion.terminal import did, files_auto, switches
from test_p9_automations import FRIDAY, THURSDAY, make, put
from conftest import dir_link

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

ROOT = Path(__file__).resolve().parent.parent
TIDY_LINES = ["Pictures and screenshots → Downloads/Images", "PDFs and documents → Downloads/Documents",
              "Installers → Downloads/Installers", "Zips and archives → Downloads/Archives",
              "Videos → Downloads/Videos", "Audio → Downloads/Audio", "Anything else stays where it is"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    (h / "Downloads").mkdir(parents=True)
    (h / "Documents").mkdir()
    monkeypatch.setattr(testclock, "now", lambda: THURSDAY)
    sent: list = []
    monkeypatch.setattr(jobs, "broadcast", sent.append)
    return h, sent


def turn(monkeypatch, dialect, text, answers):
    made: list = []

    def setup(mp):
        real = files_auto.create

        def create(spec, home_):
            made.append(real(spec, home_))
            return made[-1]

        mp.setattr(files_auto, "create", create)

    with monkeypatch.context() as mp:
        r = H.run_one({"id": "p10a", "text": text, "answers": answers,
                       "replies": {dialect: [f"```{dialect}\noculiz automation create\n```\ndone"]}},
                      dialect, mp, setup=setup)
    return r, made, [e for e in r.events if e.get("type") == "confirm"]


@pytest.mark.parametrize("dialect", ["bash", "powershell"])
def test_the_card_names_every_destination_and_that_is_what_is_saved(monkeypatch, dialect):
    r, made, (card,) = turn(monkeypatch, dialect, "every friday tidy my downloads", ["confirm"])
    assert card["lines"] == TIDY_LINES
    (a,) = made
    saved = {k: Path(v).relative_to(Path(a["moves_root"])).as_posix() for k, v in a["moves"].items()}
    assert saved == {"image": "Images", "screenshot": "Images", "pdf": "Documents", "document": "Documents",
                     "installer": "Installers", "archive": "Archives", "video": "Videos", "audio": "Audio"}


def test_an_arrival_card_names_its_one_destination(monkeypatch):
    _r, made, (card,) = turn(monkeypatch, "bash", "when a pdf arrives in downloads put it in invoices", ["confirm"])
    assert card["lines"] == ["PDFs → Downloads/Invoices", "Anything else stays where it is"]
    assert list(made[0]["moves"]) == ["pdf"]


def test_a_run_follows_what_was_approved_not_todays_table(home, monkeypatch):
    h, _ = home
    grants.add_files(str(h / "Downloads"))
    make(h, "every friday tidy my downloads")
    monkeypatch.setattr(files_auto, "TIDY_INTO", {"image": "Elsewhere", "other": "Everything"})
    put(h / "Downloads", "a.jpg")
    put(h / "Downloads", "b.unknown")
    files_auto.tick(FRIDAY)
    assert (h / "Downloads" / "Images" / "a.jpg").exists() and (h / "Downloads" / "b.unknown").exists()


def test_a_destination_that_became_a_link_stops_the_run(home):
    h, sent = home
    grants.add_files(str(h / "Downloads"))
    grants.add_files(str(h / "Documents"))
    make(h, "every friday tidy my downloads")
    dir_link(h / "Downloads" / "Images", h / "Documents")  # allowed, but not approved
    put(h / "Downloads", "a.jpg")
    put(h / "Downloads", "b.pdf")
    files_auto.tick(FRIDAY)
    assert (h / "Downloads" / "a.jpg").exists() and (h / "Downloads" / "b.pdf").exists()
    assert list((h / "Documents").iterdir()) == []
    assert "has changed since you made it" in sent[0]["message"]


def test_a_watched_folder_that_became_a_link_stops_the_run(home):
    h, sent = home
    grants.add_files(str(h / "Downloads"))
    grants.add_files(str(h / "Documents"))
    make(h, "every friday tidy my downloads")
    (h / "Downloads").rmdir()
    dir_link(h / "Downloads", h / "Documents")
    put(h / "Documents", "a.jpg")
    files_auto.tick(FRIDAY)
    assert (h / "Documents" / "a.jpg").exists() and sent


def test_an_automation_with_no_saved_approval_moves_nothing(home):
    h, _ = home
    grants.add_files(str(h / "Downloads"))
    a = make(h, "every friday tidy my downloads")
    items = automations._load()
    for x in items:
        x.pop("moves")
    automations._save(items)
    put(h / "Downloads", "a.jpg")
    files_auto.tick(FRIDAY)
    assert (h / "Downloads" / "a.jpg").exists() and a["id"]


@pytest.mark.parametrize("how", ["paused", "deleted", "switched off"])
def test_a_run_stops_between_files(home, monkeypatch, how):
    h, _ = home
    grants.add_files(str(h / "Downloads"))
    a = make(h, "every friday tidy my downloads")
    for i in range(5):
        put(h / "Downloads", f"p{i}.jpg")
    real = F.move

    def move(*args):
        out = real(*args)
        if how == "paused":
            automations.update(a["id"], enabled=False)
        elif how == "deleted":
            automations.delete(a["id"])
        else:
            switches.set_pack("P10", False)
        return out

    monkeypatch.setattr(F, "move", move)
    try:
        report = files_auto.tick(FRIDAY)[0]
    finally:
        switches.set_pack("P10", True)
    assert report["moved"] == 1 and len(list((h / "Downloads").glob("*.jpg"))) == 4
    (row,) = [r for r in did._load() if r["undo"]]
    assert "then stopped" in row["line"] and did.undo(row["id"])["ok"]


def test_resuming_a_watcher_from_the_hub_keeps_it_watching(home, monkeypatch):
    h, _ = home
    monkeypatch.setattr(testclock, "now", time.time)  # the store's own next_run reads the real clock
    a = make(h, "when a pdf arrives in downloads move it to Downloads/Filed")
    automations.update(a["id"], enabled=False)
    automations.update(a["id"], enabled=True)
    (now,) = files_auto.entries()
    assert now["next_run"] <= testclock.now()


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_card_draws_the_lines(tmp_path):
    js = tmp_path / "h.js"
    js.write_text(r"""
const card = require(process.argv[2]);
function el(tag) {
  const e = { tag, children: [], className: "", _text: "", appendChild(c) { this.children.push(c); return c; },
    setAttribute() {}, addEventListener() {} };
  Object.defineProperty(e, "textContent", { get() { return this._text; }, set(v) { this._text = String(v); } });
  return e;
}
const c = card.build({ createElement: el }, JSON.parse(process.argv[3]), { confirm() {}, cancel() {} });
const list = c.el.children.find((x) => x.className === "cc-plan");
console.log(JSON.stringify({ lines: list.children.map((x) => x._text), enter: card.keyAnswer("Enter") }));
""", encoding="utf-8")
    ev = {"id": "x", "summary": "Make this automation?", "lines": ["PDFs → <b>x</b>"]}
    out = subprocess.run(["node", str(js), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {"lines": ["PDFs → <b>x</b>"], "enter": "confirm"}
