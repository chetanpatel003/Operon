"""Live, 21 Dec: "search where traxen_be is located". Files wrote `mdfind -name 'traxen_be'`, but Oculiz turned it into a
walk of the whole home folder and stopped after 20 s with no answer. Now:

- a name search checks the name before it stats the file (a walk calls it for every file on the disk);
- `mdfind` and a plain-name find on a Mac ask Spotlight first, with a walk as the fallback;
- a name search leaves out dependency folders (node_modules, .git, .venv …) unless the name asks for one;
- a search has its own long limit (120 s), and the turn's clock doesn't count it."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from backend.companion.platform import files as F
from backend.companion.platform import walk
from backend.companion.terminal import clock as clock_mod, engine, run as run_mod
from files_harness import approve, reset

from terminal_guard import never_run  # noqa: F401

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


def _tree(root: Path) -> Path:
    for rel in ("proj/traxen_be/app.py", "proj/other/readme.md", "proj/node_modules/pkg/traxen_be/x.js",
                "proj/.git/objects/traxen_be", "Library/Application Support/traxen_be/meta"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    return root


def test_a_name_search_checks_the_name_before_it_stats_each_file(tmp_path, monkeypatch):
    home = _tree(tmp_path)
    for i in range(60):
        (home / "proj" / "other" / f"file{i}.txt").write_text("x")
    approve(home)
    calls = []
    real = F._entry
    monkeypatch.setattr(F, "_entry", lambda p: (calls.append(1), real(p))[1])
    out = F.search(str(home / "proj" / "other"), "t", anywhere=True, name="*readme*", type="")
    assert [r["name"] for r in out["entries"]] == ["readme.md"]
    assert len(calls) == 1  # the 60 other files were never statted


def test_spotlight_answers_a_plain_name_and_a_walk_never_runs(tmp_path, monkeypatch):
    home = _tree(tmp_path)
    asked = []
    monkeypatch.setattr(F, "_mdfind", lambda folder, lit: (asked.append((folder, lit)),
                                                           [str(home / "proj" / "traxen_be")])[1])
    monkeypatch.setattr(walk, "dirs", lambda *a, **k: pytest.fail("walked after Spotlight answered"))
    out = F.search(str(home), "t", anywhere=True, name="*traxen_be*", type="", spotlight=True,
                   prune=walk.search_skip(str(home), "mac", "*traxen_be*"))
    assert asked == [(str(home), "traxen_be")]
    assert out["via"] == "spotlight" and [r["name"] for r in out["entries"]] == ["proj/traxen_be"]


def test_spotlight_results_leave_out_library_dependencies_and_bundle_insides(tmp_path, monkeypatch):
    home = _tree(tmp_path)
    (home / "Apps" / "Thing.app" / "Contents").mkdir(parents=True)
    (home / "Apps" / "Thing.app" / "Contents" / "traxen_be").write_text("x")
    paths = [str(home / "Library/Application Support/traxen_be"), str(home / "proj/node_modules/pkg/traxen_be"),
             str(home / "proj/.git/objects/traxen_be"), str(home / "Apps/Thing.app/Contents/traxen_be"),
             str(home / "proj/traxen_be"), "/somewhere/else/traxen_be"]
    monkeypatch.setattr(F, "_mdfind", lambda folder, lit: paths)
    out = F.search(str(home), "t", anywhere=True, name="*traxen_be*", type="", spotlight=True,
                   prune=walk.search_skip(str(home), "mac", "*traxen_be*"))
    assert [r["name"] for r in out["entries"]] == ["proj/traxen_be"]
    assert {"Library", "Dependencies"} <= set(out["skipped"])


def test_a_miss_from_spotlight_falls_back_to_the_walk(tmp_path, monkeypatch):
    home = _tree(tmp_path)
    monkeypatch.setattr(F, "_mdfind", lambda folder, lit: [])
    out = F.search(str(home), "t", anywhere=True, name="*traxen_be*", type="", spotlight=True,
                   prune=walk.search_skip(str(home), "mac", "*traxen_be*"))
    assert "via" not in out and [r["name"] for r in out["entries"]] == ["proj/traxen_be"]
    monkeypatch.setattr(F, "_mdfind", lambda folder, lit: None)  # Spotlight off or another system
    out = F.search(str(home), "t", anywhere=True, name="*traxen_be*", type="", spotlight=True,
                   prune=walk.search_skip(str(home), "mac", "*traxen_be*"))
    assert [r["name"] for r in out["entries"]] == ["proj/traxen_be"]


def test_spotlight_is_not_asked_for_a_pattern_it_cannot_take(tmp_path, monkeypatch):
    home = _tree(tmp_path)
    monkeypatch.setattr(F, "_mdfind", lambda *a: pytest.fail("Spotlight takes plain names only"))
    F.search(str(home), "t", anywhere=True, name="*trax*_be*", type="", spotlight=True)
    F.search(str(home), "t", anywhere=True, name="*.py", type="", spotlight=True)


def test_the_real_mdfind_is_never_run_under_a_test():
    assert F._mdfind("/tmp", "x") is None


def test_the_walk_skips_dependency_folders_unless_the_name_asks_for_one(tmp_path):
    home = _tree(tmp_path)
    skip = walk.search_skip(str(home), "mac", "*traxen_be*")
    assert skip(str(home / "proj" / "node_modules"), "node_modules") == "Dependencies"
    assert skip(str(home / "proj" / ".git"), ".git") == "Dependencies"
    assert skip(str(home / "Library"), "Library") == "Library"
    assert skip(str(home / "proj" / "other"), "other") == ""
    asks = walk.search_skip(str(home), "mac", "*node_modules*")
    assert asks(str(home / "proj" / "node_modules"), "node_modules") == ""
    out = F.search(str(home), "t", anywhere=True, name="*traxen_be*", type="", prune=skip)
    assert [r["name"] for r in out["entries"]] == ["proj/traxen_be"]  # not the ones in node_modules, .git, Library
    assert {"Library", "Dependencies"} <= set(out["skipped"])


def test_mdfind_becomes_a_find_that_may_use_spotlight_and_a_delete_never_does():
    assert "spotlight" in run_mod._FIND_KEYS
    src = Path(run_mod.__file__).read_text("utf-8")
    assert 'k not in ("folder", "spotlight")' in src  # _found (find … -delete) reads the disk, never the index


def test_a_search_has_its_own_long_limit_that_the_turns_clock_does_not_count():
    assert engine.SEARCH_S >= 90 > engine.COMMAND_S
    c = clock_mod.Clock(60.0, 20.0, 1.5, 120.0)
    t0 = time.monotonic()
    assert 119 < c.search_deadline() - t0 <= 120.1
    assert c.command_deadline() - t0 <= 20.1
    c.t0 -= 100  # the search ran 100 s
    assert c.over()
    c.credit(100)
    assert not c.over() and c.left() > 50
