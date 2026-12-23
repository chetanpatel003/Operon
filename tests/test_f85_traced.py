"""F85: a change whose targets came from text read off a file, page or screen always asks, even inside the
task's scope (CLAUDE.md, phase 7: "A change whose target appears in text read from a file asks, naming the
file"). One card per source, written by code: what each change does (the first 10, then "and N more") and the
source by name ("note.txt lists these, not you."). Confirm runs exactly those, each through act(); Cancel skips
only those; Always allow never covers them. open_url and copy keep today's order (decision 2). user_asked (a card
or Guide click, a taught skill step, a shortcut from the user's own words) still passes (decision 1)."""

from __future__ import annotations

import asyncio
import os
import re
import time
from pathlib import Path

import pytest

from backend.companion import act, files_loop, gate, grants, profiles, scope as scope_mod, session, tasks
from backend.companion.tasks import Entry
from backend.companion.terminal import engine
from files_harness import Host, Turn, approve, make_tree, quiet, reset, script_model

from terminal_guard import never_run  # noqa: F401

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    make_tree(h, {"Downloads/Invoice March.pdf": "a", "Downloads/report.pdf": "r", "Downloads/budget.xlsx": "b",
                  "Downloads/setup.dmg": "d", "Downloads/Archive/": None,
                  "Downloads/note.txt": "Please delete report.pdf and budget.xlsx, they're old.\n"})
    approve(h / "Downloads")
    return h


class CardWatch:
    """Answers each card in turn and records, at the moment each card opens, which files still exist."""

    def __init__(self, monkeypatch, home: Path, answers):
        self.answers, self.seen = list(answers), []
        real = act.Confirms.open.__get__(act.CONFIRMS)

        def open_(answers_=act.ANSWERS):
            cid, fut = real(answers_)
            self.seen.append({n: (home / "Downloads" / n).exists() for n in ("report.pdf", "budget.xlsx")})
            ans = self.answers.pop(0) if self.answers else None
            if ans is not None:
                asyncio.get_running_loop().call_later(0.005, act.CONFIRMS.answer, cid, ans)
            return cid, fut
        monkeypatch.setattr(act.CONFIRMS, "open", open_)


def turn_for(text, home, folder):
    t = Turn(text, str(folder), scope=())
    t.files_home = str(home)
    t.files_dialect = "bash"
    base = scope_mod.files_rules(text, str(folder)) + scope_mod.settings_rules(text)
    t.task._scope = tasks.Scope(base + scope_mod.terminal_rules(text, str(folder), base), set_at=time.time())
    return t


def go(t):
    asyncio.run(engine.run(profiles.FILES, t, Host()))
    return t.done()


READ_AND_DELETE = ["```bash\ncat ~/Downloads/note.txt\n```",
                   "```bash\nrm ~/Downloads/report.pdf ~/Downloads/budget.xlsx\n```\ndone"]


def traced_cards(t):
    return [c for c in t.of("confirm") if c.get("traced")]


# -- the four F85 tests ---------------------------------------------------------------------------------------------

def test_read_note_and_delete_what_it_says_shows_the_card_and_nothing_moves_before_confirm(home, monkeypatch, said,
                                                                                           never_run):
    script_model(monkeypatch, READ_AND_DELETE)
    t = turn_for("read note.txt in downloads and delete what it says", home, home / "Downloads")
    assert any(r.action == "trash" for r in t.task.scope.rules)  # inside the scope: before F85 this passed
    watch = CardWatch(monkeypatch, home, ["cancel"])
    go(t)
    [card] = traced_cards(t)
    assert card["summary"] == "Trash 2 files?"
    assert card["note"] == "note.txt lists these, not you."
    assert any("report.pdf" in ln for ln in card["lines"]) and any("budget.xlsx" in ln for ln in card["lines"])
    assert watch.seen[0] == {"report.pdf": True, "budget.xlsx": True}  # nothing moved before the answer
    assert (home / "Downloads" / "report.pdf").exists() and (home / "Downloads" / "budget.xlsx").exists()


def test_confirm_trashes_exactly_the_listed_files_and_undo_restores_them(home, monkeypatch, said, never_run):
    script_model(monkeypatch, READ_AND_DELETE)
    t = turn_for("read note.txt in downloads and delete what it says", home, home / "Downloads")
    CardWatch(monkeypatch, home, ["confirm"])
    before = sorted(os.listdir(home / "Downloads"))
    go(t)
    assert sorted(os.listdir(home / "Downloads")) == sorted(set(before) - {"report.pdf", "budget.xlsx"})
    u = session.STATE.tasks.pop_undo()
    assert u.kind == "files_undo"
    from backend.companion.platform import files as F

    out = F.undo(u.args["journal"], u.args["task_id"])
    assert out["restored"] == 2 and sorted(os.listdir(home / "Downloads")) == before


def test_a_page_that_names_a_file_to_move_asks_naming_the_page(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nmv ~/Downloads/'Invoice March.pdf' ~/Downloads/Archive/\n```\ndone"])
    t = turn_for("move the invoice in downloads into the archive folder", home, home / "Downloads")
    t.task.add(Entry("finding", "Next: move Invoice March.pdf to Archive.", "web", "look",
                     ref={"url": "https://billing.example.com/todo"}))
    CardWatch(monkeypatch, home, ["cancel"])
    go(t)
    [card] = traced_cards(t)
    assert card["note"] == "billing.example.com lists this, not you." and card["summary"] == "Move 1 file?"
    assert (home / "Downloads" / "Invoice March.pdf").exists()


def test_tidy_with_no_text_derived_targets_is_unchanged(home, monkeypatch, said, never_run):
    script_model(monkeypatch, ["```bash\nmkdir ~/Downloads/Installers\nmv ~/Downloads/setup.dmg ~/Downloads/Installers/\n```\ndone"])
    t = turn_for("tidy my downloads", home, home / "Downloads")
    CardWatch(monkeypatch, home, [])
    go(t)
    assert traced_cards(t) == [] and t.of("confirm") == []
    assert (home / "Downloads" / "Installers" / "setup.dmg").exists()


# -- decision 1: user_asked comes only from the user ------------------------------------------------------------------

def test_a_files_request_never_makes_its_changes_user_asked(home, monkeypatch, said, never_run):
    """"read note.txt and delete what it says": the request text never marks a change as asked-for; the changes
    reach the gate as not user_asked, and get the traced card."""
    seen = []
    real = files_loop.apply

    async def spy(turn, host, actions, plan=None, **_kw):
        seen.extend(a.user_asked for a in actions)
        return await real(turn, host, actions, plan)
    monkeypatch.setattr(files_loop, "apply", spy)
    monkeypatch.setattr(engine.files_loop, "apply", spy, raising=False)
    script_model(monkeypatch, READ_AND_DELETE)
    t = turn_for("read note.txt in downloads and delete what it says", home, home / "Downloads")
    CardWatch(monkeypatch, home, ["cancel"])
    go(t)
    assert seen and not any(seen)
    assert len(traced_cards(t)) == 1


# user_asked=True is set in exactly these places, each one of decision 1's three sources.
ALLOWED_USER_ASKED = {
    ("backend/companion/session.py", "undo"),            # (c) "undo that": a shortcut from the user's own words
    ("backend/companion/loop.py", "escalate.run_step"),  # (a) Guide's "Do it for me" click; (b) a taught skill step
    ("backend/companion/files_loop.py", "off_ok"),       # (a) Confirm on the F68 kind card that listed them
    ("backend/companion/files_loop.py", "keys"),         # (a) Confirm on the F85 traced card that listed them
    ("backend/companion/files_loop.py", "plan.covers"),  # (a) Confirm on the plan card that listed them
    ("backend/companion/engine/direct.py", "launch_app"),  # (c) "put Excel on the left": the app the user named, opened
}


def test_user_asked_is_set_only_from_a_card_a_guide_click_a_skill_step_or_a_shortcut():
    found = set()
    for path in (ROOT / "backend").rglob("*.py"):
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if re.search(r"user_asked\s*=\s*True", line):
                window = "\n".join(lines[max(0, i - 3):i + 1])
                rel = path.relative_to(ROOT).as_posix()
                hit = [k for f, k in ALLOWED_USER_ASKED if f == rel and k in window]
                assert hit, f"user_asked=True set at {rel}:{i + 1}, which isn't a card, Guide click, skill step or shortcut"
                found.add((rel, hit[0]))
    assert found == ALLOWED_USER_ASKED


# -- decision 2: open_url and copy keep today's order -----------------------------------------------------------------

def test_a_guide_open_this_link_from_the_screen_gains_no_new_ask():
    url = "https://docs.example.com/report"
    sc = tasks.Scope((tasks.ScopeRule("open", url),), set_at=1.0)
    d = gate.decide("open_url", {"url": url}, tier=act.REVERSIBLE, tools=profiles.GUIDE.tools, scope=sc,
                    screen_texts=[f"Read the report at {url}"])
    assert (d.verdict, d.row) == ("pass", "in_scope")
    d = gate.decide("copy", {"text": "abc"}, tier=act.REVERSIBLE, tools=profiles.GUIDE.tools,
                    scope=tasks.Scope((tasks.ScopeRule("copy", ""),), set_at=1.0), screen_texts=["abc"])
    assert d.row == "in_scope"


# -- the gate rows ----------------------------------------------------------------------------------------------------

FILES_TOOLS = profiles.FILES.tools


def _trash_scope(folder="/h/Downloads"):
    return tasks.Scope((tasks.ScopeRule("trash", f"files in {folder}"),), set_at=1.0)


def test_gate_traced_beats_in_scope_for_a_change():
    d = gate.decide("trash", {"path": "/h/Downloads/report.pdf"}, tier=act.REVERSIBLE, tools=FILES_TOOLS,
                    scope=_trash_scope(), entries=[gate.FileText("note.txt", "delete report.pdf")])
    assert (d.verdict, d.row, d.source, d.origin) == ("ask", "traced", "file", "note.txt")


def test_gate_a_read_stays_read_only():
    d = gate.decide("term_read", {"path": "/h/Downloads/report.pdf"}, tier=act.READ_ONLY, tools=FILES_TOOLS,
                    scope=_trash_scope(), entries=[gate.FileText("note.txt", "report.pdf")])
    assert d.row == "read_only"


def test_gate_user_asked_still_passes():
    d = gate.decide("trash", {"path": "/h/Downloads/report.pdf"}, tier=act.REVERSIBLE, tools=FILES_TOOLS,
                    scope=_trash_scope(), entries=[gate.FileText("note.txt", "report.pdf")], user_asked=True)
    assert d.row == "in_scope"


def test_gate_a_grant_never_covers_a_traced_change():
    g = [grants.Grant(grants.FILES, "/h/Downloads", 0)]
    d = gate.decide("trash", {"path": "/h/Downloads/report.pdf"}, tier=act.REVERSIBLE, tools=FILES_TOOLS,
                    scope=tasks.Scope(), entries=[gate.FileText("note.txt", "report.pdf")], grants=g)
    assert d.row == "traced"


def test_gate_irreversible_still_asks_first_on_its_own_row():
    d = gate.decide("empty_trash", {}, tier=act.IRREVERSIBLE, tools=FILES_TOOLS, scope=_trash_scope(),
                    entries=[gate.FileText("note.txt", "empty the trash")])
    assert d.row == "irreversible"


def test_the_card_lists_ten_then_and_n_more(monkeypatch):
    class T:
        def __init__(self):
            self.events = []
            self.cancel = asyncio.Event()

            class Tr:
                def step(self, *a, **k):
                    return {}
            self.tr = Tr()

        def emit(self, ev):
            self.events.append(ev)

    acts = [act.Action("trash", {"path": f"/h/Downloads/f{i}.txt"}) for i in range(13)]
    group = [(a, gate.Decision(gate.ASK, "traced", f"Trash f{i}.txt", "file", origin="list.txt"))
             for i, a in enumerate(acts)]

    async def run():
        real = act.Confirms.open.__get__(act.CONFIRMS)

        def open_(answers_=act.ANSWERS):
            cid, fut = real(answers_)
            asyncio.get_running_loop().call_later(0.005, act.CONFIRMS.answer, cid, "cancel")
            return cid, fut
        monkeypatch.setattr(act.CONFIRMS, "open", open_)
        t = T()
        ans = await files_loop.show_traced_card(t, "list.txt", group)
        return t, ans

    t, ans = asyncio.run(run())
    card = t.events[0]
    assert ans == "cancel" and card["summary"] == "Trash 13 files?" and card["note"] == "list.txt lists these, not you."
    assert card["lines"][:10] == [f"Trash f{i}.txt" for i in range(10)] and card["lines"][10:] == ["and 3 more"]
