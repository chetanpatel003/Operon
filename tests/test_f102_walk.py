"""F102: the walker under size scans, searches and the disk report, and the pieces around it.

Allocated size (st_blocks), hard links once, bundles one item, links never followed, an unreadable folder counted,
~/Library and AppData left out of size scans, limits honoured at each folder; PowerShell's size and search forms
map to the same verbs (so the same limits); the progress card shows streamed lines; Oculiz AI's HTTP status reaches
the meter."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from backend.companion.platform import walk
from backend.companion.terminal import clock as clock_mod
from backend.companion.terminal.parse import parse

ROOT = Path(__file__).resolve().parents[1]
posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX allocation and permissions")


def _write(p: Path, n: int) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as fh:
        fh.write(os.urandom(n))
    return p


@posix_only
def test_sizes_are_allocated_and_hard_links_count_once(tmp_path):
    a = _write(tmp_path / "t" / "a.bin", 100_000)
    os.link(a, tmp_path / "t" / "a-again.bin")
    out = walk.size(str(tmp_path / "t"))
    assert out["bytes"] == os.lstat(a).st_blocks * 512
    assert out["items"] == 1 and out["unreadable"] == 0 and out["partial"] == ""


@posix_only
def test_a_sparse_file_counts_what_it_takes_on_disk(tmp_path):
    p = tmp_path / "s" / "sparse.bin"
    p.parent.mkdir()
    with open(p, "wb") as fh:
        fh.seek(2_000_000_000)
        fh.write(b"x")
    out = walk.size(str(tmp_path / "s"))
    assert out["bytes"] < 10_000_000  # not 2 GB


def test_a_bundle_is_one_item_and_its_bytes_count(tmp_path):
    for i in range(5):
        _write(tmp_path / "x" / "Some.app" / "Contents" / f"f{i}", 5000)
    _write(tmp_path / "x" / "loose.txt", 10)
    out = walk.size(str(tmp_path / "x"))
    assert out["items"] == 2
    assert out["bytes"] >= 5 * 5000


@posix_only
def test_links_are_never_followed(tmp_path):
    _write(tmp_path / "far" / "big.bin", 1_000_000)
    (tmp_path / "here").mkdir()
    os.symlink(tmp_path / "far", tmp_path / "here" / "link")
    assert walk.size(str(tmp_path / "here"))["bytes"] < 100_000


@posix_only
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads everything")
def test_an_unreadable_folder_is_skipped_and_counted(tmp_path):
    _write(tmp_path / "u" / "ok.txt", 10)
    locked = tmp_path / "u" / "locked"
    locked.mkdir()
    os.chmod(locked, 0)
    try:
        out = walk.size(str(tmp_path / "u"))
        assert out["unreadable"] == 1 and out["items"] == 1
    finally:
        os.chmod(locked, 0o755)


@pytest.mark.parametrize("os_name, own", [("mac", "Library"), ("win", "AppData")])
def test_size_scans_leave_out_library_or_appdata_and_the_trash(tmp_path, os_name, own):
    home = tmp_path / "home"
    _write(home / own / "huge.bin", 2_000_000)
    _write(home / ".Trash" / "old.bin", 2_000_000)
    _write(home / "Documents" / own / "kept.bin", 50_000)  # only home's own one is left out
    out = walk.size(str(home), skip=walk.size_skip(str(home), os_name))
    assert out["bytes"] < 1_000_000 and out["items"] == 1
    assert out["skipped"] == sorted({own, "Trash"})


def test_the_limits_end_a_walk_with_what_it_had(tmp_path):
    for i in range(30):
        _write(tmp_path / "w" / f"d{i}" / "f", 10)
    stop = threading.Event()
    stop.set()
    assert walk.size(str(tmp_path / "w"), walk.Limits(stop=stop))["partial"] == "stop"
    late = walk.Limits(deadline=time.monotonic() - 1)
    assert walk.size(str(tmp_path / "w"), late)["partial"] == "time"
    w = walk.Walked()
    list(walk.dirs(str(tmp_path / "w"), late, walked=w))
    assert w.partial == "time"


def test_windows_size_on_disk_rounds_up_to_the_cluster():
    assert walk.cluster_round(1, 4096) == 4096
    assert walk.cluster_round(4096, 4096) == 4096
    assert walk.cluster_round(4097, 4096) == 8192
    assert walk.cluster_round(0, 4096) == 0


@pytest.mark.parametrize("line, verb", [
    ("(Get-ChildItem ~/Documents -Recurse | Measure-Object Length -Sum).Sum", "size"),
    ("Get-ChildItem ~/Documents -Recurse | Measure-Object -Property Length -Sum", "size"),
    ("Get-ChildItem ~ -Recurse -File | Sort-Object Length -Descending | Select-Object -First 10", "find"),
    ("Get-PSDrive C", "disk_free"),
    ("oculiz health disk", "disk_report"),
])
def test_powershell_size_and_search_forms_are_the_same_verbs(line, verb):
    r = parse(f"```powershell\n{line}\n```", home="C:\\Users\\demo", dialect="powershell", win=True)
    assert [c.verb for c in r.commands] == [verb] and not r.refused


def test_bash_disk_report():
    r = parse("```bash\noculiz health disk\n```", home="/Users/demo", dialect="bash", win=False)
    assert [c.verb for c in r.commands] == ["disk_report"]


def test_the_feed_waits_then_streams_lines():
    events = []
    f = clock_mod.Feed(events.append, "Counting sizes", after=0.05)
    f.line("Alpha: 2 KB")
    assert events == []
    time.sleep(0.06)
    f.tick()
    f.line("Beta: 3 KB")
    assert [e["lines"] for e in events if e["type"] == "progress"] == [["Alpha: 2 KB"], ["Alpha: 2 KB", "Beta: 3 KB"]]
    f.close()
    assert events[-1] == {"type": "progress_end", "id": f.id}


def test_card_waits_are_left_out_of_the_turn_clock(monkeypatch):
    import asyncio

    from backend.companion import act

    async def go():
        c = clock_mod.Clock(1.0, 1.0, 1.0)
        cid, fut = act.CONFIRMS.open()
        await asyncio.sleep(0.3)
        mid = c.used()
        act.CONFIRMS.answer(cid, "confirm")
        await fut
        await asyncio.sleep(0)
        return mid, c.used()

    mid, after = asyncio.run(go())
    assert mid < 0.1 and after < 0.1


CARD_JS = r"""
const card = require(process.argv[2]);
function el(tag) {
  const e = { tag, children: [], className: "", listeners: {}, _text: "",
    appendChild(c) { this.children.push(c); return c; }, setAttribute() {},
    addEventListener(k, f) { this.listeners[k] = f; } };
  Object.defineProperty(e, "textContent", { get() { return this._text; }, set(v) { this._text = String(v); } });
  Object.defineProperty(e, "innerHTML", { set() { throw new Error("innerHTML used"); } });
  return e;
}
const c = card.buildProgress({ createElement: el }, JSON.parse(process.argv[3]), { stop() {} });
c.update(JSON.parse(process.argv[4]));
const all = (x) => [x, ...x.children.flatMap(all)];
console.log(JSON.stringify(all(c.el).filter((x) => x.className === "cc-line").map((x) => x._text)));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_progress_card_shows_the_lines_one_by_one(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(CARD_JS, encoding="utf-8")
    first = {"id": "a", "title": "Counting sizes", "step": "Counting…", "lines": ["<b>Alpha</b>: 2 KB"]}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(first),
                          json.dumps({**first, "lines": ["<b>Alpha</b>: 2 KB", "Beta: 3 KB"]})],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["<b>Alpha</b>: 2 KB", "Beta: 3 KB"]  # as text, each once


def test_the_meter_gets_oculiz_ais_http_status():
    from backend.companion import brain

    class C:
        answered_by, answered_version, credits_used, usage = "m", "", 1.0, None
        http_status, files_pin = 200, "ignored: not an eval account"

    meter: dict = {}
    brain._meter_from(C(), meter)
    assert meter["http_status"] == 200 and meter["files_pin"] == "ignored: not an eval account"


def test_the_client_keeps_the_status():
    src = (ROOT / "backend" / "clients" / "oculiz_ai_client.py").read_text(encoding="utf-8")
    assert 'self.http_status = getattr(raw, "status_code", None)' in src
    assert src.count('self.http_status = getattr(e, "status_code", None)') == 2
