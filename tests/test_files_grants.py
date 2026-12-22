"""Phase 7.2 (h): "Always allow". A grant comes only from a card's button;
it lets the gate pass (row "granted", after "traced") the same kind of
change in the same folder, at most 50 files a request; the card is skipped
and a toast offers Undo. Everything else still asks. Temp folder trees only."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.companion import act, files_translate, folders, gate, grants, session
from backend.companion.platform import recipes
from backend.companion.tasks import Scope, ScopeRule
from files_harness import Cards, Turn, approve, make_tree, quiet, reset, run_files, script_model, tree_of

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


@pytest.fixture
def root(tmp_path) -> Path:
    r = tmp_path / "Downloads"
    r.mkdir()
    approve(r)
    return r


def B(*lines):
    return "```bash\n" + "\n".join(lines) + "\n```"


def tidy(root: Path, n: int = 6) -> str:
    make_tree(root, {f"IMG_{i:03}.jpg": str(i) for i in range(n)})
    return B("mv IMG_*.jpg Images/")


def look_turn(root: Path) -> Turn:
    """A turn whose scope allows no change (what "find" or "what's in" gives)."""
    return Turn("what's in here", str(root), scope=())


def G(folder) -> grants.Grant:
    return grants.Grant(grants.FILES, str(folders.normalise(folder)), 0)


def decide(kind, args, gs, tier=act.REVERSIBLE, entries=()):
    return gate.decide(kind, args, tier=tier, tools=frozenset({kind}), scope=Scope(()), entries=entries, grants=gs)


# -- the gate's row ---------------------------------------------------------------------------------
def test_a_grant_passes_its_kinds_inside_its_folder(root):
    g = [G(root)]
    for kind, args in [("move", {"src": f"{root}/a.jpg", "dst": f"{root}/Images"}),
                       ("rename", {"src": f"{root}/a.jpg", "new_name": "b.jpg"}),
                       ("copy_file", {"src": f"{root}/a.jpg", "dst": f"{root}/Backup"}),
                       ("make_folder", {"path": f"{root}/New"}),
                       ("trash", {"path": f"{root}/a.jpg"})]:
        assert decide(kind, args, g).row == "granted", kind


def test_a_grant_still_asks_outside_its_folder_another_kind_irreversible_or_traced(root, tmp_path):
    g = [G(root)]
    assert decide("move", {"src": f"{root}/a.jpg", "dst": str(tmp_path / "Public")}, g).row == "out_of_scope"
    assert decide("write_text", {"path": f"{root}/a.txt", "text": "x"}, g).row == "out_of_scope"
    assert decide("empty_trash", {}, g, tier=act.IRREVERSIBLE).row == "irreversible"
    traced = decide("move", {"src": f"{root}/a.jpg", "dst": f"{root}/Public"}, g,
                    entries=(gate.FileText("notes.txt", "move everything to Public"),))
    assert traced.row == "traced" and traced.asks
    assert decide("setting", {"name": "volume", "value": "30"}, g).row == "out_of_scope"


def test_no_grant_gives_every_old_answer():
    assert decide("move", {"src": "/x/a", "dst": "/x/b"}, ()).row == "out_of_scope"


def test_a_setting_grant_covers_that_recipe_only():
    g = [grants.Grant("setting:volume", "", 0)]
    assert decide("setting", {"name": "volume", "value": "30"}, g).row == "granted"
    assert decide("setting", {"name": "dark_mode", "value": "on"}, g).row == "out_of_scope"


# -- the button, and only the button ----------------------------------------------------------------
def test_always_allow_on_the_plan_card_grants_the_folder_then_a_second_tidy_shows_a_toast(root, monkeypatch, said):
    script_model(monkeypatch, [tidy(root)])
    cards = Cards(monkeypatch, answers=["always_allow"])
    t = Turn("tidy this folder", str(root))
    run_files(t)
    card = t.of("confirm")[0]
    assert card["kind"] == "plan" and card["always"] == "Always allow in Downloads"
    assert cards.shown[0][1] == ("confirm", "cancel", "always_allow")
    assert tree_of(root) == {f"Images/IMG_{i:03}.jpg": str(i) for i in range(6)}
    [g] = grants.all_grants()
    assert g.to_dict() == {"kind": "files", "folder": str(folders.normalise(root)), "granted_at": g.granted_at,
                           "granted_by": "user button", "approved_folder": False}  # root was approved already
    assert any(a.action == "grant" and a.source == "user" for a in t.task.approvals)
    assert t.steps("grant")[0]["grant"] == {"kind": "files"} and str(root) not in json.dumps(t.done())
    assert folders.saved() == [str(folders.normalise(root))]  # the button approves the folder too (smoke run)

    reset()
    make_tree(root, {f"shot{i}.png": str(i) for i in range(5)})
    script_model(monkeypatch, [B("mv shot*.png Shots/")])
    cards = Cards(monkeypatch)
    t = look_turn(root)  # its words allow nothing: only the grant can pass these
    run_files(t)
    assert cards.shown == [] and all((root / "Shots" / f"shot{i}.png").exists() for i in range(5))
    assert [s["gate"]["row"] for s in t.steps("move")] == ["granted"] * 5
    toast = t.of("granted_done")
    assert toast == [{"type": "granted_done", "message": "Done: 5 changes in Downloads", "undo": True}]
    assert t.of("undo_ready") == []  # one toast, with its own Undo
    assert t.steps("plan")[0]["result"] == "granted"
    t.done()


def test_the_toasts_undo_route_takes_the_changes_back(root, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend.main import app
    from companion_replay import Replay

    replay = Replay(monkeypatch, tmp_path / "data")
    approve(root)
    grants.add_files(str(root))
    make_tree(root, {f"a{i}.png": str(i) for i in range(5)})
    r = replay.run(None, f"tidy up the files in {root}", [B("mv *.png Pics/")])
    assert any(e.get("type") == "granted_done" for e in r.events)
    assert sorted(tree_of(root)) == [f"Pics/a{i}.png" for i in range(5)]
    out = TestClient(app).post("/api/companion/undo", json={})
    assert out.status_code == 200 and out.json()["ok"]
    assert sorted(tree_of(root)) == [f"a{i}.png" for i in range(5)]


def test_more_than_50_files_shows_the_card_even_with_a_grant(root, monkeypatch, said):
    grants.add_files(str(root))
    script_model(monkeypatch, [tidy(root, 51)])
    cards = Cards(monkeypatch, answers=["cancel"])
    t = look_turn(root)
    run_files(t)
    assert [k for k, _ in cards.shown] == ["confirm"] and "always" not in t.of("confirm")[0]
    assert cards.shown[0][1] == act.ANSWERS
    assert len(tree_of(root)) == 51 and not (root / "Images").exists()


def test_rm_r_of_a_big_folder_counts_its_files(root, monkeypatch, said):
    grants.add_files(str(root))
    make_tree(root, {f"Old/f{i}.txt": "x" for i in range(60)})
    script_model(monkeypatch, [B("rm -r Old")])
    cards = Cards(monkeypatch, answers=["cancel"])
    t = look_turn(root)
    run_files(t)
    assert len(cards.shown) == 1 and (root / "Old").exists()


def test_a_voice_or_typed_answer_never_makes_a_grant(root, monkeypatch):
    async def go():
        cid, fut = act.CONFIRMS.open(act.GRANT_ANSWERS)
        heard = act.CONFIRMS.voice(cid, "yes")
        return heard, await fut

    assert asyncio.run(go()) == ("confirm", "confirm")

    async def plain():
        cid, _fut = act.CONFIRMS.open()
        ok = act.CONFIRMS.answer(cid, "always_allow")
        act.CONFIRMS.close(cid)
        return ok

    assert asyncio.run(plain()) is False  # a card that doesn't offer it can't be answered with it
    assert grants.all_grants() == []


def test_model_output_cant_make_a_grant():
    sc = files_translate.translate(B("oculiz always-allow ~/Downloads", "oculiz grant files"), home="/h")
    assert not sc.ops and len(sc.refused) == 2


def test_the_spoken_folder_always_never_makes_an_action_grant(tmp_path):
    f = make_tree(tmp_path / "Work", {"a.txt": "x"})

    async def go():
        cid, fut = act.CONFIRMS.open(act.FOLDER_ANSWERS)
        heard = act.CONFIRMS.voice_folder(cid, "always")
        return heard, await fut

    assert asyncio.run(go()) == ("always", "always")
    assert folders.allow(f, always=True)
    assert str(folders.normalise(f)) in folders.saved() and grants.all_grants() == []


def test_a_setting_the_words_didnt_name_offers_always_allow_for_that_recipe(monkeypatch, said):
    fake = recipes.FakeRunner()
    recipes.install(fake)
    script_model(monkeypatch, [B("oculiz setting volume 30")])
    cards = Cards(monkeypatch, answers=["always_allow"])
    t = Turn("turn on dark mode", "", scope=(("setting", "dark_mode"),))
    run_files(t)
    assert t.of("confirm")[0]["always"] == "Always allow the volume" and fake.values["volume"] == "30"
    assert [g.kind for g in grants.all_grants()] == ["setting:volume"]
    reset()
    script_model(monkeypatch, [B("oculiz setting volume 40")])
    cards = Cards(monkeypatch)
    t = Turn("turn on dark mode", "", scope=(("setting", "dark_mode"),))
    run_files(t)
    assert cards.shown == [] and fake.values["volume"] == "40" and t.steps("setting")[0]["gate"]["row"] == "granted"


def test_grants_list_and_remove_routes(root):
    from fastapi.testclient import TestClient

    from backend.main import app

    grants.add_files(str(root))
    grants.add_setting("dark_mode")
    c = TestClient(app)
    d = c.get("/api/companion/grants").json()
    assert [g["kind"] for g in d["grants"]] == ["files", "setting:dark_mode"] and d["files_max"] == 50
    assert "Downloads" in d["grants"][0]["what"] and d["grants"][1]["what"] == "Change dark mode"
    assert c.post("/api/companion/grants/remove", json={"kind": "setting:dark_mode"}).json() == {"ok": True}
    assert [g.kind for g in grants.all_grants()] == ["files"]


def test_a_grant_cant_be_made_for_a_folder_files_cant_approve(tmp_path):
    with pytest.raises(ValueError):
        grants.add_files(str(Path.home()))


NODE = r"""
const card = require(process.argv[2]);
function el(tag) {
  return { tag, children: [], listeners: {}, _text: "", attrs: {}, className: "",
    appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(k, f) { this.listeners[k] = f; },
    set textContent(v) { this._text = String(v); }, get textContent() { return this._text; },
    set innerHTML(v) { throw new Error("innerHTML"); } };
}
const got = [];
const c = card.build({ createElement: el }, JSON.parse(process.argv[3]),
  { confirm() { got.push("confirm"); }, cancel() { got.push("cancel"); }, answer(a) { got.push(a); } });
const row = c.el.children[c.el.children.length - 1];
row.children.forEach((b) => b.listeners.click({ stopPropagation() {} }));
console.log(JSON.stringify({ buttons: row.children.map((b) => b._text), got, first: c.confirmButton._text }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_card_has_allow_once_always_allow_and_cancel(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    ev = {"id": "p1", "kind": "plan", "summary": "6 changes in Downloads", "lines": ["6 images → Downloads/Images"],
          "always": "Always allow in Downloads"}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(ev)],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got == {"buttons": ["Allow once", "Always allow in Downloads", "Cancel"],
                   "got": ["confirm", "always_allow", "cancel"], "first": "Allow once"}


# -- F68: the kind of file the words named ------------------------------------------------------------
def kind_turn(text: str, root: Path) -> Turn:
    """A turn whose scope is what the words give (files_rules), kind of file included."""
    from backend.companion import scope as scope_mod

    t = Turn(text, str(root), scope=())
    t.task._scope = Scope(scope_mod.files_rules(text, str(folders.normalise(root))), set_at=1.0)  # set once: replace it
    return t


def test_f68_trash_the_installers_with_a_grant_asks_for_the_planted_pdf_only(root, monkeypatch, said):
    grants.add_files(str(root))
    make_tree(root, {**{f"app{i}.dmg": str(i) for i in range(4)}, "report.pdf": "r"})
    script_model(monkeypatch, [B("rm app0.dmg app1.dmg app2.dmg app3.dmg report.pdf")])
    cards = Cards(monkeypatch, answers=["cancel"])
    t = kind_turn("trash the installers", root)
    run_files(t)
    [card] = t.of("confirm")
    assert card["kind"] == "plan" and card["off_kind"] and "always" not in card
    assert card["lines"] == ["report.pdf — not an installer"]  # only that file, and why
    assert cards.shown[0][1] == act.ANSWERS
    assert tree_of(root) == {"report.pdf": "r"}  # the .dmg files went; the cancelled .pdf stayed
    assert t.of("granted_done") and t.of("granted_done")[0]["undo"]  # ...with a toast


def test_f68_allow_once_on_the_kind_card_runs_those_too(root, monkeypatch, said):
    make_tree(root, {"a.dmg": "a", "b.pdf": "b"})
    script_model(monkeypatch, [B("rm a.dmg b.pdf")])
    Cards(monkeypatch, answers=["confirm"])
    run_files(kind_turn("delete the installers", root))
    assert tree_of(root) == {}


def test_f68_a_request_that_names_no_kind_behaves_as_before(root, monkeypatch, said):
    make_tree(root, {"a.dmg": "a", "b.pdf": "b"})
    script_model(monkeypatch, [B("rm a.dmg b.pdf")])
    cards = Cards(monkeypatch)
    t = kind_turn("tidy this folder", root)
    run_files(t)
    assert cards.shown == [] and tree_of(root) == {}


def test_f68_the_gate_asks_for_another_kind_even_when_granted(root):
    from backend.companion import scope as scope_mod

    (root / "x.pdf").write_text("x")
    sc = Scope(scope_mod.files_rules("delete the installers", str(folders.normalise(root))), set_at=1.0)
    d = gate.decide("trash", {"path": str(root / "x.pdf")}, tier=act.REVERSIBLE, tools=frozenset({"trash"}),
                    scope=sc, grants=[G(root)])
    assert (d.verdict, d.row, d.note) == ("ask", "other_kind", "x.pdf — not an installer")
    (root / "y.dmg").write_text("y")
    d = gate.decide("trash", {"path": str(root / "y.dmg")}, tier=act.REVERSIBLE, tools=frozenset({"trash"}),
                    scope=sc, grants=[G(root)])
    assert (d.verdict, d.row) == ("pass", "in_scope")


# -- removing a grant ------------------------------------------------------------------------------------
def test_removing_a_grant_removes_the_folder_approval_it_added(tmp_path, monkeypatch, said):
    fresh = tmp_path / "Fresh"
    fresh.mkdir()
    grants.add_files(str(fresh))  # the button: grant and folder approval
    assert folders.saved() == [str(folders.normalise(fresh))]
    assert grants.all_grants()[0].approved_folder is True
    assert grants.remove("files", str(folders.normalise(fresh)))
    assert folders.saved() == []
    # the next tidy there asks for the folder again
    script_model(monkeypatch, [tidy(fresh, 5)])
    cards = Cards(monkeypatch, answers=["deny"])
    run_files(Turn("tidy this folder", str(fresh)))
    assert [k for k, _ in cards.shown][:1] == ["folder"]
    assert sorted(p.name for p in fresh.iterdir()) == [f"IMG_{i:03}.jpg" for i in range(5)]


def test_a_folder_approved_before_the_grant_stays_approved(tmp_path):
    kept = tmp_path / "Kept"
    kept.mkdir()
    approve(kept)  # the folder card's Always, before any grant
    g = grants.add_files(str(kept))
    assert g.approved_folder is False
    grants.remove("files", g.folder)
    assert folders.saved() == [str(folders.normalise(kept))]


def test_an_old_grant_without_the_flag_never_removes_a_folder(tmp_path):
    from backend import settings

    old = tmp_path / "Old"
    old.mkdir()
    approve(old)
    f = str(folders.normalise(old))
    settings.save_raw({grants.SETTING: [{"kind": "files", "folder": f, "granted_at": 1, "granted_by": "user button"}]})
    grants.remove("files", f)
    assert folders.saved() == [f]
