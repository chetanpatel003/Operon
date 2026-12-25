"""Bugs 105 and 99: what one test file does must not reach the next. The guard itself (settings_guard.py, run by conftest
around every test), the eval runners, and two ways round conftest's own protection."""

from __future__ import annotations

import ast
import importlib
import os
import re
import sys
from pathlib import Path

import pytest

import settings_guard
from backend.companion import commits

TESTS = Path(__file__).resolve().parent
FILES = sorted(TESTS.rglob("*.py"))


def test_a_changed_setting_is_named_and_put_back(monkeypatch):
    before = settings_guard.take()
    commits.ONLY = False
    os.environ["OCULIZ_LEFT_BEHIND"] = "a value"
    monkeypatch.setattr(sys.modules[__name__], "FILES", FILES)  # a list isn't a plain setting
    left = settings_guard.put_back(before)
    assert left == ["backend.companion.commits.ONLY is False, was True", "the environment's OCULIZ_LEFT_BEHIND"]
    assert commits.ONLY is True and "OCULIZ_LEFT_BEHIND" not in os.environ
    assert settings_guard.put_back(before) == []


def test_what_a_module_keeps_about_itself_is_not_a_setting():
    from backend.companion import brain

    before = settings_guard.take()
    assert ("backend.companion.brain", "LAST_ANSWERED_BY") not in before[0]  # `global LAST_ANSWERED_BY` there
    assert before[0]["backend.companion.brain", "GAP_TIMEOUT_S"] == brain.GAP_TIMEOUT_S


NO_RUNS = {"passed": 0, "scripts": 0, "label_rate": 0.0}


@pytest.mark.parametrize("name,args,instead", [
    ("files_eval", ["--mode", "replay"], {"run_tasks": [], "write": Path("x.json"), "summary": {}, "by_task": {}}),
    ("guide_eval", ["--mode", "replay"], {"run_tasks": [], "write": Path("x.json")}),
    ("files_terminal_eval", ["--mode", "replay", "--ids", "a11", "--dialect", "bash"], {}),
    ("context_eval", [], {"run_all": [], "summary": NO_RUNS}),
    ("router_eval.run", ["--ids", "none", "--no-save"], {}),
    ("ui_executor_eval.runner", ["--task", "none", "--browser", "yours"], {}),
    ("ui_executor_eval.bakeoff", ["--dry", "--tasks", "pa01", "--pace-ms", "50"], {})])
def test_an_eval_runner_leaves_the_app_as_it_was(monkeypatch, tmp_path, name, args, instead):
    """Each pins what it measures (the old companion, every card, a browser) for its own run only."""
    runner = importlib.import_module(name)
    cards = []

    def answers(what):
        return lambda *a, **k: cards.append(commits.ONLY) or what
    for f, what in instead.items():
        monkeypatch.setattr(runner, f, answers(what))
    if name.endswith("bakeoff"):
        monkeypatch.setattr(runner, "RESULTS_DIR", tmp_path)
    pace = dict(getattr(runner, "PACE", {}))
    before = settings_guard.take()
    try:
        runner.main(args)
    except (ZeroDivisionError, ValueError, KeyError, OSError):  # an empty run has no summary or report: undone then too
        pass
    assert settings_guard.put_back(before) == [] and dict(getattr(runner, "PACE", {})) == pace
    if name in ("files_eval", "guide_eval"):
        assert cards and not any(cards)  # every card was on while it ran


def _fixtures(tree) -> dict:
    """Each module-level fixture: (runs for every test, the fixtures it asks for)."""
    out = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in n.decorator_list:
                text = ast.unparse(d)
                if re.match(r"pytest(_asyncio)?\.fixture\b", text):
                    out[n.name] = ("autouse=True" in text, {a.arg for a in n.args.args})
    return out


def _tree(path: Path):
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(path.read_text(encoding="utf-8"))


def test_no_file_replaces_a_fixture_that_protects_every_test():
    """Bug 99: a file's own fixture called `computer` replaced conftest's, whose fake programs then weren't there, and a
    real one was started. One that asks for conftest's by the same name adds to it, and is fine."""
    protects = {k for k, (every, _) in _fixtures(_tree(TESTS / "conftest.py")).items() if every}
    assert "computer" in protects and len(protects) > 10
    replaced = [f"{p.relative_to(TESTS)}: {k}" for p in FILES if p != TESTS / "conftest.py"
                for k, (_, asks) in _fixtures(_tree(p)).items() if k in protects and k not in asks]
    assert not replaced, f"rename these: conftest.py's fixture of that name no longer runs there: {replaced}"


def test_no_file_changes_a_setting_when_it_is_imported():
    """The guard sees what a test changes, not what loading a file does (files_terminal_eval.py pinned two settings then)."""
    bad = [f"{p.relative_to(TESTS)}:{n.lineno} {ast.unparse(t)}" for p in FILES for n in _tree(p).body
           if isinstance(n, ast.Assign) for t in n.targets
           if isinstance(t, ast.Attribute) and re.fullmatch(r"_?[A-Z][A-Z0-9_]*", t.attr)]
    assert not bad, bad
