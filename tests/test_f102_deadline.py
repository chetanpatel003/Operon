"""F102: a Files turn always ends, with words, inside its time limits.

The turn has one clock (engine.TURN_S, card waits not counted) over the model call and every command; each command
also has its own limit (engine.COMMAND_S). Walks (size, search, the disk report) check a stop event and the deadline
at each folder and return what they had with a reason. Stop ends a scan within about half a second. Changes stop
between files, never in the middle of one, and Undo covers what was done. Size scans leave out ~/Library (AppData on
Windows), count a folder they can't read, and never follow links. "give me the disk analysis" is the rules fast path:
free space plus the biggest folders in home, no model call.

Each test here fails on 59e0f47 (before F102)."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time

import pytest

from backend.companion import profiles, session
from backend.companion.platform import files as F
from backend.companion.terminal import engine
from files_harness import Cards, Host, approve, make_tree, quiet, reset, script_model, tree_of
from test_terminal_t11 import turn_for

from terminal_guard import never_run  # noqa: F401

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

TIMEOUT_LINE = "That was taking too long, so I stopped."


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


@pytest.fixture
def said(monkeypatch):
    return quiet(monkeypatch)


def _run(t, limit_s: float):
    """The turn, with a hard cap so a hang fails the test instead of stalling the suite. Returns seconds taken."""
    t0 = time.monotonic()
    try:
        asyncio.run(asyncio.wait_for(engine.run(profiles.FILES, t, Host()), limit_s))
    except (asyncio.TimeoutError, TimeoutError):
        pytest.fail(f"the turn didn't end inside {limit_s} s")
    return time.monotonic() - t0


class SlowDisk:
    """os.scandir that takes `delay` seconds per folder under `root` (a slow disk), and records who called it."""

    def __init__(self, monkeypatch, root, delay: float):
        self.root, self.delay, self.calls = str(root), delay, []
        real = os.scandir

        def scandir(path="."):
            p = os.fspath(path)
            if p.startswith(self.root):
                self.calls.append((time.monotonic(), threading.get_ident()))
                time.sleep(self.delay)
            return real(path)

        monkeypatch.setattr(os, "scandir", scandir)


def _folders(n: int, prefix: str) -> dict:
    return {f"{prefix}/f{i}/x.txt": "x" * 100 for i in range(n)}


# -- (a) a slow walk ends with the message inside the limit, with the partial lines ------------------------------------
@pytest.mark.parametrize("dialect, line", [("bash", "du -sh ~/*"),
                                           ("powershell", "(Get-ChildItem ~/Alpha -Recurse | Measure-Object Length "
                                                          "-Sum).Sum\n(Get-ChildItem ~/Beta -Recurse | Measure-Object "
                                                          "Length -Sum).Sum\n(Get-ChildItem ~/Gamma -Recurse | "
                                                          "Measure-Object Length -Sum).Sum")])
def test_a_slow_walk_ends_with_the_timeout_message_and_the_partial_lines(tmp_path, monkeypatch, said, never_run,
                                                                         dialect, line):
    home = make_tree(tmp_path / "home", {**_folders(2, "Alpha"), **_folders(2, "Beta"), **_folders(200, "Gamma")})
    monkeypatch.setattr(engine, "COMMAND_S", 0.8, raising=False)
    monkeypatch.setattr(engine, "STREAM_AFTER_S", 0.0, raising=False)
    SlowDisk(monkeypatch, home, 0.02)
    script_model(monkeypatch, [f"```{dialect}\n{line}\n```\ndone"])
    t = turn_for("how big are my folders", home)
    t.files_dialect = dialect
    took = _run(t, 6)
    assert took < 0.8 + 1.0, took
    text = " ".join(said)
    assert TIMEOUT_LINE in text, said
    assert "Alpha uses" in text and "Beta uses" in text, said           # the folders that finished
    assert "Gamma uses at least" in text, said                          # the one cut off, as a lower bound
    streamed = [ln for e in t.of("progress") for ln in e.get("lines", [])]
    assert any(ln.startswith("Alpha") for ln in streamed), t.of("progress")  # lines streamed on the card


# -- (b) a model call that hangs after its first token -----------------------------------------------------------------
def test_a_model_call_that_hangs_after_its_first_token_ends_inside_turn_s(tmp_path, monkeypatch, said, never_run):
    home = make_tree(tmp_path / "home", {"Documents/a.txt": "a"})
    monkeypatch.setattr(engine, "TURN_S", 1.0)

    async def resolve(choice="auto"):
        return "scripted", "files-model"

    async def stream(tool, model, system, messages, image_b64, meter=None, kind=""):
        yield "```bash\n"
        await asyncio.sleep(3600)  # never another token, never a gap long enough for the client's own timeout
        yield "done"

    from backend.companion import brain

    monkeypatch.setattr(brain, "resolve", resolve)
    monkeypatch.setattr(brain, "stream", stream)
    t = turn_for("how big is my documents folder", home)
    took = _run(t, 5)
    assert took < 1.0 + 0.5, took
    assert said and said[-1].startswith(TIMEOUT_LINE) and "Nothing changed." in said[-1], said
    assert t.tr.rec["terminal"]["ended"] == "timeout"


# -- (c) Stop during a scan --------------------------------------------------------------------------------------------
def test_stop_during_a_scan_ends_the_turn_fast_and_the_walk_thread_exits(tmp_path, monkeypatch, said, never_run):
    home = make_tree(tmp_path / "home", _folders(400, "Big"))
    disk = SlowDisk(monkeypatch, home, 0.025)  # 10 s to walk it all
    script_model(monkeypatch, ["```bash\ndu -sh ~/Big\n```\ndone"])
    t = turn_for("how big is the Big folder", home)
    stopped = {}

    def stop_soon():
        time.sleep(0.4)
        stopped["at"] = time.monotonic()
        t.cancel.set()  # what POST /api/companion/stop does

    threading.Thread(target=stop_soon, daemon=True).start()
    _run(t, 12)
    ended = time.monotonic()
    assert ended - stopped["at"] < 0.5, ended - stopped["at"]
    assert [e["message"] for e in t.of("notice")] == ["Stopped. Nothing changed."]
    time.sleep(0.3)
    late = [c for c in disk.calls if c[0] > stopped["at"] + 0.1]
    assert late == [], f"the walk went on after Stop: {len(late)} more folders"


# -- (d) a slow move stops between files; the message lists them; Undo restores them -----------------------------------
def test_a_slow_move_stops_between_files_and_undo_restores_them(tmp_path, monkeypatch, said, never_run):
    files = {f"Downloads/n{i}.txt": f"note {i}" for i in range(8)}
    home = make_tree(tmp_path / "home", {**files, "Documents/": None})
    for d in ("Downloads", "Documents"):
        approve(home / d)
    before = tree_of(home)
    monkeypatch.setattr(engine, "TURN_S", 1.0)
    real_move = F.move

    def slow_move(src, dst, task_id):
        time.sleep(0.3)
        return real_move(src, dst, task_id)

    monkeypatch.setattr(F, "move", slow_move)
    script_model(monkeypatch, ["```bash\nmv ~/Downloads/*.txt ~/Documents/\n```\ndone"])
    Cards(monkeypatch, answers=["confirm"])
    t = turn_for("move my notes to documents", home)
    _run(t, 10)
    moved = sorted(os.listdir(home / "Documents"))
    left = sorted(os.listdir(home / "Downloads"))
    assert 0 < len(moved) < 8, (moved, left)
    assert len(moved) + len(left) == 8                      # nothing lost, nothing half-moved
    for n in moved:
        assert (home / "Documents" / n).read_text() == f"note {n[1:-4]}"
    text = " ".join(said)
    assert TIMEOUT_LINE in text and f"Moved {len(moved)} files to Documents" in text, said
    assert "Undo takes it back." in text, said
    u = session.STATE.tasks.pop_undo()
    assert u is not None and u.kind == "files_undo"
    out = F.undo(u.args["journal"], u.args["task_id"])
    assert out == {"restored": len(moved), "skipped": 0}
    assert tree_of(home) == before


# -- (e) ~/Library is left out; an unreadable folder is counted --------------------------------------------------------
@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs a POSIX folder this user can't read")
def test_library_is_left_out_and_an_unreadable_folder_is_counted(tmp_path, monkeypatch, said, never_run):
    home = make_tree(tmp_path / "home", {"Documents/a.txt": "a", "Documents/locked/secret.txt": "s"})
    (home / "Library").mkdir()
    with open(home / "Library" / "big.bin", "wb") as fh:
        fh.write(os.urandom(3_000_000))                   # really on disk (allocated), not sparse
    with open(home / "Documents" / "photo.bin", "wb") as fh:
        fh.write(os.urandom(1_000_000))
    locked = home / "Documents" / "locked"
    os.chmod(locked, 0)
    try:
        script_model(monkeypatch, ["```bash\ndu -sh ~\n```\ndone"])
        _run(turn_for("how much space does my home folder use", home), 10)
    finally:
        os.chmod(locked, 0o755)
    text = " ".join(said)
    assert "Couldn't read 1 folder." in text, said
    m = __import__("re").search(r"uses ([\d.]+) (KB|MB|GB)", text)
    assert m, said
    got = float(m.group(1)) * {"KB": 1e3, "MB": 1e6, "GB": 1e9}[m.group(2)]
    assert 0.9e6 < got < 2e6, said                         # Documents' 1 MB, not Library's 3 MB


# -- (f) "give me the disk analysis" is the rules fast path, both dialects ---------------------------------------------
@pytest.mark.parametrize("dialect", ["bash", "powershell"])
def test_disk_analysis_uses_the_rule_and_no_model_call(tmp_path, monkeypatch, said, never_run, dialect):
    from backend.companion.terminal import rules

    spec = {f"Folder{i:02d}/f.bin": "x" * (16384 * (i + 1)) for i in range(12)}  # whole blocks apart
    home = make_tree(tmp_path / "home", spec)
    lib = "AppData" if dialect == "powershell" else "Library"
    with open(home / "Folder00" / "big.bin", "wb") as fh:
        fh.write(os.urandom(2_000_000))
    (home / lib).mkdir()
    with open(home / lib / "huge.bin", "wb") as fh:
        fh.write(os.urandom(4_000_000))
    win = dialect == "powershell"
    r = rules.answer("give me the disk analysis", str(home), win)
    assert r is not None and r.rule == "disk_report"
    calls = script_model(monkeypatch, ["done"])
    t = turn_for("give me the disk analysis", home)
    t.files_dialect = dialect
    t.files_rules = r
    _run(t, 15)
    assert calls == []                                       # no model call
    text = " ".join(said)
    assert " free of " in text, said
    assert "Folder00" in text and "Folder11" in text, said  # the biggest, by size
    assert "Folder01" not in text and "Folder02" not in text, said  # 12 folders: only the top 10
    assert lib not in text.replace(f"{lib} (app data) isn't counted", ""), said
    assert f"{lib} (app data) isn't counted." in text, said
    assert t.tr.rec["terminal"]["rule"] == "disk_report"


def test_the_router_sends_disk_analysis_to_files():
    from backend.companion import router

    for words in ("give me the disk analysis", "disk usage", "what's taking up space on my disk"):
        assert router.route(router.Request(text=words)).profile == "files", words


# -- (g) the trace: the round's verbs, the HTTP status, read times; no paths or prompt text ---------------------------
def test_the_trace_has_verbs_status_and_read_times_and_no_paths(tmp_path, monkeypatch, said, never_run):
    home = make_tree(tmp_path / "home", {"Documents/a.txt": "a", "Pictures/p.png": "p"})

    async def resolve(choice="auto"):
        return "scripted", "files-model"

    async def stream(tool, model, system, messages, image_b64, meter=None, kind=""):
        if meter is not None:
            meter["http_status"], meter["files_pin"] = 200, ""
        for ln in ("```bash", "df -h", "du -sh ~/Documents", "```", "done"):
            yield ln + "\n"

    from backend.companion import brain

    monkeypatch.setattr(brain, "resolve", resolve)
    monkeypatch.setattr(brain, "stream", stream)
    t = turn_for("how much room is left and how big is documents", home)
    _run(t, 10)
    rec = t.done()
    rnd = [s for s in rec["steps"] if s["cmd"] == "round"][0]["files"]
    assert rnd["verbs"] == ["disk_free", "size"]
    assert rnd["http_status"] == 200 and rnd["files_pin"] == ""
    reads = [s for s in rec["steps"] if s["cmd"] == "term_read"]
    assert len(reads) == 2 and all(isinstance(s["files"].get("ms"), (int, float)) for s in reads), reads
    assert all("partial" in s["files"] for s in reads)
    blob = json.dumps(rec)
    assert str(home) not in blob and "Documents" not in blob and "how much room" not in blob
