"""F88: eval and test runs leave no temp folders (tests/run_tmp.py).

For each prefix, three tests:
1. a real run (the runner, or a pytest session) leaves no folder with the prefix behind;
2. a crashed run's folder is deleted by the next run, while a running one's folder is kept;
3. the clean-up never touches anything outside the prefix (near names, files, links, other folders).

Runs happen in child processes with TMPDIR pointed at this test's own folder, so the real temp folder
is never listed or changed here.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import run_tmp

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PY = sys.executable


def _first_guide_task() -> str:
    return json.loads((HERE / "eval" / "tasks.json").read_text(encoding="utf-8"))["tasks"][0]["id"]


def _runs(prefix: str, out: Path) -> list[list[str]]:
    """The real entry points that make `prefix`'s folders."""
    if prefix == "oculiz-files-eval-":
        return [[PY, str(HERE / "files_terminal_eval.py"), "--ids", "a01", "--dialect", "bash"],
                [PY, str(HERE / "files_eval.py"), "--mode", "replay", "--tasks", "tidy_by_type", "--dialect", "bash",
                 "--out", str(out)]]
    if prefix == "oculiz-eval-":
        return [[PY, str(HERE / "guide_eval.py"), "--mode", "replay", "--tasks", _first_guide_task(), "--out", str(out)]]
    # oculiz-test-data- (conftest) and oculiz-test-home- (the home guard): a pytest session
    return [[PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--basetemp", str(out / "bt"),
             str(HERE / "test_home_guard.py"), "-k", "home_is_a_temp_folder"]]


def _env(tmp: Path) -> dict:
    env = dict(os.environ)
    env["TMPDIR"] = env["TEMP"] = env["TMP"] = str(tmp)
    env.pop("PYTEST_CURRENT_TEST", None)
    env.pop("PYTEST_ADDOPTS", None)
    return env


def _mine(tmp: Path, prefix: str) -> list[str]:
    return sorted(n for n in os.listdir(tmp) if n.startswith(prefix))


def _run_all(prefix: str, tmp: Path, out: Path) -> None:
    for cmd in _runs(prefix, out):
        p = subprocess.run(cmd, cwd=ROOT, env=_env(tmp), capture_output=True, text=True, timeout=300)
        assert p.returncode == 0, f"{cmd[1:4]} exited {p.returncode}:\n{p.stdout[-1500:]}\n{p.stderr[-1500:]}"


CHILD = """
import os, sys, time
sys.path.insert(0, {tests!r})
import run_tmp
d = run_tmp.mkdtemp({prefix!r})
open(os.path.join(d, "left.txt"), "w").write("x")
print(run_tmp.run_folder({prefix!r}).path, flush=True)
if sys.argv[1] == "crash":
    os._exit(0)  # no atexit, no clean-up: what a crash leaves
sys.stdin.readline()  # running: holds the lock until told to stop
"""


def _child(prefix: str, tmp: Path, how: str):
    code = CHILD.format(tests=str(HERE), prefix=prefix)
    p = subprocess.Popen([PY, "-c", code, how], env=_env(tmp), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    path = p.stdout.readline().strip()
    if how == "crash":
        p.wait(timeout=30)
    return p, Path(path)


@pytest.fixture
def tmp(tmp_path):
    t = tmp_path / "temp"
    t.mkdir()
    return Path(os.path.realpath(t))


@pytest.mark.parametrize("prefix", run_tmp.PREFIXES)
def test_a_run_leaves_no_folders_behind(prefix, tmp, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    _run_all(prefix, tmp, out)
    assert _mine(tmp, prefix) == []


@pytest.mark.parametrize("prefix", run_tmp.PREFIXES)
def test_a_crashed_runs_folders_go_at_the_next_run(prefix, tmp, tmp_path):
    running_p, running = _child(prefix, tmp, "run")  # first: its own start clean-up would take the crashed one
    crashed_p, crashed = _child(prefix, tmp, "crash")
    try:
        assert crashed.is_dir() and (crashed / run_tmp.LOCK).exists()  # the crash left it
        out = tmp_path / "out"
        out.mkdir()
        _run_all(prefix, tmp, out)
        assert not crashed.exists()  # the next run deleted it
        assert running.is_dir()  # a run still going keeps its folder
        assert _mine(tmp, prefix) == [running.name]
    finally:
        running_p.stdin.write("\n")
        running_p.stdin.flush()
        running_p.wait(timeout=30)
    assert _mine(tmp, prefix) == []  # and it deleted its own at exit


@pytest.mark.parametrize("prefix", run_tmp.PREFIXES)
def test_nothing_outside_the_prefix_is_touched(prefix, tmp, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    decoys = {
        prefix[:-1] + "X": "dir",  # near miss: "oculiz-files-evalX"
        "x" + prefix + "1": "dir",  # the prefix not at the start
        "other-folder": "dir",
        prefix + "a-file": "file",  # the prefix, but a file
        prefix + "a-link": "link",  # the prefix, but a link to a folder outside
    }
    for other in run_tmp.PREFIXES:
        if other != prefix:
            decoys[other + "neighbour"] = "dir"
    for name, kind in decoys.items():
        p = tmp / name
        if kind == "dir":
            p.mkdir()
            (p / "keep.txt").write_text("keep")
        elif kind == "file":
            p.write_text("keep")
        else:
            try:
                p.symlink_to(outside, target_is_directory=True)
            except OSError:  # Windows without Developer Mode: a junction is the same risk and needs no right
                import _winapi

                _winapi.CreateJunction(str(outside), str(p))
    nested = tmp / "inner"
    (nested / (prefix + "deep")).mkdir(parents=True)  # not directly in the temp folder
    old = tmp / (prefix + "old-left-over")  # what --remove-old is for
    old.mkdir()
    (old / "x").write_text("x")
    os.utime(old, (time.time() - 2 * run_tmp.OLD_AFTER_S,) * 2)
    fresh = tmp / (prefix + "started-a-minute-ago")  # no lock, but too new to be sure
    fresh.mkdir()

    root = str(tmp)
    assert run_tmp.sweep(prefix, root) == []  # the start clean-up takes only crashed run folders
    gone = run_tmp.remove_old(prefix, root)
    assert gone == [str(old)]
    assert not old.exists()
    assert fresh.is_dir()
    for name, kind in decoys.items():
        p = tmp / name
        assert os.path.lexists(p), name
        if kind == "link":
            assert run_tmp.is_link(str(p))
        elif kind == "dir":
            assert (p / "keep.txt").read_text() == "keep"
    assert (nested / (prefix + "deep")).is_dir()
    assert (outside / "keep.txt").read_text() == "keep"
    # And the check itself: a path outside the temp folder, or a link, is never a target.
    assert not run_tmp.safe_target(str(outside), prefix, root)
    assert not run_tmp.safe_target(str(tmp / (prefix + "a-link")), prefix, root)
    assert not run_tmp.safe_target(str(nested / (prefix + "deep")), prefix, root)


def test_a_prefix_that_isnt_an_eval_or_test_one_is_refused():
    with pytest.raises(ValueError):
        run_tmp.run_folder("Downloads-")
    assert not run_tmp.safe_target(str(ROOT), "oculiz-test-home-")  # the repo
    assert not run_tmp.safe_target(os.path.abspath(os.sep), "oculiz-test-home-")  # a disk root
