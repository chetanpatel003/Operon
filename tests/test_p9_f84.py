"""F84: a long install or download shows a progress card, and Stop ends it: the brew or winget process
Oculiz started is interrupted, a partial download is removed, and the reply says what had happened."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import files_terminal_harness as H
from backend.companion.platform import apps, proc
from backend.companion.platform.files import FilesError

REAL_STREAM = proc.stream
ROOT = Path(__file__).resolve().parent.parent

BREW = """#!{python}
import pathlib, signal, sys, time
cellar = pathlib.Path({cellar!r})
keg = None
def stop(*_):
    if keg is not None:
        for f in keg.iterdir():
            f.unlink()
        keg.rmdir()
    sys.exit(130)
signal.signal(signal.SIGINT, stop)
print("==> Downloading https://example.com/libdvd.bottle", flush=True)
(cellar / "libdvd").mkdir()
(cellar / "libdvd" / "done").write_text("1")
print("==> Pouring libdvd--1.0.bottle.tar.gz", flush=True)
print("🍺  /opt/homebrew/Cellar/libdvd/1.0: 4 files", flush=True)
keg = cellar / "vlc"
keg.mkdir()
(keg / "half").write_text("1")
print("==> Installing Cask vlc", flush=True)
time.sleep(0.2 if "--finish" in sys.argv else 30)
(keg / "done").write_text("1")
print("🍺  vlc was successfully installed!", flush=True)
"""


def brew(tmp_path) -> tuple[str, "os.PathLike"]:
    cellar = tmp_path / "Cellar"
    cellar.mkdir()
    script = tmp_path / "fakebrew"
    script.write_text(BREW.format(python=sys.executable, cellar=str(cellar)), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script), cellar


def turn(monkeypatch, text, reply, *, answers=("confirm",), stop_on="", dialect="bash", before=None):
    """One real Files turn; Stop is pressed when the program says `stop_on`."""
    def stream(argv, *, timeout, cancel=None, on_line=None):
        def line(x):
            on_line(x)
            if stop_on and stop_on in x:
                cancel.set()
        return REAL_STREAM(argv, timeout=timeout, cancel=cancel, on_line=line)

    with monkeypatch.context() as mp:
        def setup(mp_):
            mp_.setattr(proc, "stream", stream)
            if before:
                before(mp_)
        p = {"id": "f84", "text": text, "replies": {dialect: [reply]}, "answers": list(answers)}
        return H.run_one(p, dialect, mp, setup=setup)


@pytest.mark.skipif(sys.platform == "win32", reason="a shebang script")
def test_stop_mid_install_leaves_nothing_half_installed(monkeypatch, tmp_path):
    script, cellar = brew(tmp_path)
    r = turn(monkeypatch, "install vlc", "brew install --cask vlc\ndone", stop_on="Installing Cask",
             before=lambda mp: mp.setattr(apps, "_brew", lambda: script))
    assert not (cellar / "vlc").exists()  # brew cleaned up when interrupted
    assert (cellar / "libdvd" / "done").exists()
    assert "Stopped installing vlc" in r.said and "libdvd" in r.said
    assert "Undo takes it back" not in r.said and "Installed vlc" not in r.said


@pytest.mark.skipif(sys.platform == "win32", reason="a shebang script")
def test_the_progress_card_follows_the_install_and_closes(monkeypatch, tmp_path):
    script, _cellar = brew(tmp_path)

    def finishing(mp):
        mp.setattr(apps, "_brew", lambda: script)
        inner = proc.stream
        mp.setattr(proc, "stream", lambda argv, **kw: inner(argv + ["--finish"], **kw))

    r = turn(monkeypatch, "install vlc", "brew install --cask vlc\ndone", before=finishing)
    progress = [e for e in r.events if e.get("type") == "progress"]
    assert progress[0]["title"] == "Installing vlc" and progress[0]["n"] == 1 and progress[0]["of"] == 1
    assert [e["step"] for e in progress][-2:] == ["Installing Cask vlc", "Installed vlc"]
    assert any(e.get("type") == "progress_end" for e in r.events)


class Slow:
    """A server that sends a little at a time."""

    def __init__(self, url, cancel_after=0, event=None, total=50, size=1000):
        self.url, self.sent, self.total, self.size = url, 0, total, size
        self.headers = {"Content-Length": str(total * size)}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def geturl(self):
        return self.url

    def read(self, n=-1):
        if self.sent >= self.total:
            return b""
        self.sent += 1
        time.sleep(0.02)
        return b"x" * self.size

    read1 = read


def test_stop_mid_download_leaves_nothing(tmp_path, monkeypatch):
    from backend.companion import folders

    dest = tmp_path / "Downloads"
    dest.mkdir()
    folders.allow(dest, always=True)
    monkeypatch.setattr(apps.urllib.request, "urlopen", lambda req, timeout=30: Slow(req.full_url))
    cancel, seen = threading.Event(), []

    def progress(text):
        seen.append(text)
        cancel.set()

    with pytest.raises(FilesError) as e:
        apps.download("https://example.com/big.zip", str(dest), "big.zip", "t1", cancel=cancel, progress=progress)
    assert e.value.code == "stopped" and "nothing was saved" in e.value.message
    assert list(dest.iterdir()) == [] and seen and "KB" in seen[0]


def test_a_finished_download_has_its_name_and_no_partial_file(tmp_path, monkeypatch):
    from backend.companion import folders

    dest = tmp_path / "Downloads"
    dest.mkdir()
    folders.allow(dest, always=True)
    monkeypatch.setattr(apps.urllib.request, "urlopen", lambda req, timeout=30: Slow(req.full_url, total=3))
    out = apps.download("https://example.com/a.zip", str(dest), "a.zip", "t1")
    assert [p.name for p in dest.iterdir()] == ["a.zip"] and out["bytes"] == 3000


@pytest.mark.parametrize("server", [
    lambda u: Slow("http://elsewhere.example/a.zip", total=1),                       # redirected off https
    lambda u: (lambda s: (s.headers.update({"Content-Length": "999999"}), s)[1])(Slow(u, total=1)),  # cut short
])
def test_a_download_that_goes_wrong_leaves_nothing(tmp_path, monkeypatch, server):
    from backend.companion import folders

    dest = tmp_path / "Downloads"
    dest.mkdir()
    folders.allow(dest, always=True)
    monkeypatch.setattr(apps.urllib.request, "urlopen", lambda req, timeout=30: server(req.full_url))
    with pytest.raises(FilesError):
        apps.download("https://example.com/a.zip", str(dest), "a.zip", "t1")
    assert list(dest.iterdir()) == []


def test_stop_mid_download_in_a_turn(monkeypatch):
    def server(mp):
        mp.setattr(apps.urllib.request, "urlopen", lambda req, timeout=30: Slow(req.full_url))
        real = apps.download

        def stopping(url, dest, name, task_id, cancel=None, progress=None):
            def p(text):
                progress(text)
                cancel.set()
            return real(url, dest, name, task_id, cancel=cancel, progress=p)
        mp.setattr(apps, "download", stopping)

    r = turn(monkeypatch, "download https://example.com/big.zip",
             "curl -o ~/Downloads/big.zip https://example.com/big.zip\ndone", before=server)
    assert "nothing was saved" in r.said, r.said
    assert any(e.get("type") == "progress" and e["title"] == "Downloading big.zip" for e in r.events)
    assert not r.after_has("Downloads/big.zip")


def test_windows_says_the_installer_may_finish_by_itself(monkeypatch, computer):
    def winget(argv, cancel, on_line):
        on_line("Found VLC [VideoLAN.VLC]")
        on_line("Starting package install...")
        cancel.set()
        raise proc.Stopped(["Found VLC [VideoLAN.VLC]", "Starting package install..."])

    computer.on_stream = winget
    monkeypatch.setattr(apps, "_winget", lambda: "winget.exe")
    with pytest.raises(FilesError) as e:
        apps.install("VideoLAN.VLC", os_name="win", cancel=threading.Event(), progress=lambda t: None)
    assert e.value.code == "stopped"
    assert "may finish on its own" in e.value.message


CARD_JS = r"""
const card = require(process.argv[2]);
function el(tag) {
  const e = { tag, children: [], className: "", listeners: {}, hidden: false, disabled: false, _text: "",
    appendChild(c) { this.children.push(c); return c; }, setAttribute() {},
    addEventListener(k, f) { this.listeners[k] = f; } };
  Object.defineProperty(e, "textContent", { get() { return this._text; }, set(v) { this._text = String(v); } });
  Object.defineProperty(e, "innerHTML", { set() { throw new Error("innerHTML used"); } });
  return e;
}
let stops = 0;
const c = card.buildProgress({ createElement: el }, JSON.parse(process.argv[3]), { stop() { stops += 1; } });
const all = (x) => [x, ...x.children.flatMap(all)];
const text = (cls) => all(c.el).find((x) => (x.className || "").split(" ").includes(cls))._text;
const seen = () => [text("cc-summary"), text("cc-step"), text("cc-count")];
const out = { first: seen() };
c.update(JSON.parse(process.argv[4]));
out.second = seen();
const button = all(c.el).find((x) => x.tag === "button");
out.button = button._text;
button.listeners.click({ stopPropagation() {} });
button.listeners.click({ stopPropagation() {} });
out.after = [button._text, button.disabled, stops];
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_progress_card_renders_updates_and_stops(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(CARD_JS, encoding="utf-8")
    first = {"id": "a1", "title": "Installing <b>vlc</b>", "step": "Downloading", "n": 1, "of": 2}
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js"), json.dumps(first),
                          json.dumps({**first, "step": "Pouring"})], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["first"] == ["Installing <b>vlc</b>", "Downloading", "Step 1 of 2"]
    assert got["second"][1] == "Pouring" and got["button"] == "Stop"
    assert got["after"] == ["Stopping…", True, 1]


def test_the_overlay_shows_the_card_and_stop_keeps_the_stream():
    js = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    assert 'case "progress":' in js and 'case "progress_end":' in js
    stop = js[js.index("function stopProgress"):][:300]
    assert "/api/companion/stop" in stop and "abort" not in stop  # the reply still has to arrive
    esc = js[js.index('listen("oc:escape"'):][:300]
    assert "stopProgress()" in esc
    clear = js[js.index("function clearAnswer"):][:500]
    assert "hideProgress()" in clear


def test_a_stopped_install_is_in_what_oculiz_did(monkeypatch, computer):
    from backend.companion.terminal import did

    def winget(argv, cancel, on_line):
        cancel.set()
        raise proc.Stopped([])

    def fake(mp):
        mp.setattr(apps, "_brew", lambda: "/opt/homebrew/bin/brew")
        mp.setattr(proc, "stream", lambda argv, **kw: winget(argv, kw["cancel"], kw.get("on_line")))
        seen.append(mp)

    seen: list = []
    logged: list = []
    monkeypatch.setattr(did, "add", lambda text, **kw: logged.append(text))
    p = {"id": "f84d", "text": "install vlc", "replies": {"bash": ["brew install --cask vlc\ndone"]},
         "answers": ["confirm"]}
    with monkeypatch.context() as mp:
        H.run_one(p, "bash", mp, setup=fake)
    assert logged == ["Stopped installing vlc. Nothing had finished installing."]
