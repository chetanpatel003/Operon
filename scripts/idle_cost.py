"""F30: what Oculiz costs while it waits.

Starts a backend of its own (a free port, a temporary data folder, the fake
brain, no keychain, muted), lets it sit idle, and samples CPU % and memory
(RSS) of the backend and every process it started, every --interval seconds,
with psutil. It never talks to another server and only stops what it started.

States:
  off      "Hey Oculiz" off.
  silence  wake on, fed generated near-silence through the test audio file
           switch (backend/voice/fake_input.py): no microphone is opened.
  noise    wake on, fed generated room noise (hum, keyboard clicks, a door,
           now and then a burst of distant voices), seeded.

CPU % is summed over the processes and per core, as Activity Monitor and
`top` show it (100 % = one core busy). Samples start --warmup seconds after
the backend is ready, so the start-up model loads aren't counted as idle.

    .venv/bin/python scripts/idle_cost.py --state all             # 10 min each
    .venv/bin/python scripts/idle_cost.py --state off --minutes 3 --max-cpu 0.5 --max-mb 250
    .venv/bin/python scripts/idle_cost.py --startup               # what loads at startup, each step's RSS and time

Exit code 1 when a state is over --max-cpu (average) or --max-mb (peak).
Results: eval/results/<date>-idle-cost-<label>.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SR = 16000
AUDIO_SWITCH = "OCULIZ_TEST_AUDIO_FILE"


# -- generated audio ------------------------------------------------------------------
def make_silence(seconds: float = 60.0, seed: int = 1):
    import numpy as np

    rng = np.random.default_rng(seed)
    return (rng.normal(0, 0.0003, int(seconds * SR))).astype(np.float32)  # a quiet mic's own hiss


def _pink(n: int, rng):
    import numpy as np

    white = rng.normal(0, 1, n)
    spec = np.fft.rfft(white)
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[1:] /= np.sqrt(f[1:])
    spec[0] = 0
    out = np.fft.irfft(spec, n)
    return out / (np.std(out) + 1e-9)


def make_noise(seconds: float = 120.0, seed: int = 7):
    """An office: fan hum, typing in runs, a door now and then, distant voices."""
    import numpy as np

    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    audio = 0.003 * _pink(n, rng) + 0.0015 * np.sin(2 * np.pi * 50 * t)
    # Typing: runs of 5-40 key clicks, 6-12 a second.
    pos = 0.0
    while pos < seconds - 5:
        pos += rng.uniform(2, 12)
        for _ in range(int(rng.integers(5, 40))):
            pos += rng.uniform(0.08, 0.17)
            i = int(pos * SR)
            if i + 160 >= n:
                break
            click = rng.normal(0, 1, 160) * np.exp(-np.arange(160) / 25)
            audio[i:i + 160] += rng.uniform(0.02, 0.06) * click
    # A door or a dropped cup every ~25 s.
    for at in np.arange(rng.uniform(5, 20), seconds - 1, 25):
        i = int(at * SR)
        m = min(4000, n - i)
        audio[i:i + m] += 0.15 * rng.normal(0, 1, m) * np.exp(-np.arange(m) / 600)
    # Distant voices: speech-band noise in syllables, 1-3 s, every ~15 s.
    for at in np.arange(rng.uniform(3, 10), seconds - 4, 15):
        length = rng.uniform(1, 3)
        m = int(length * SR)
        i = int(at * SR)
        band = np.convolve(rng.normal(0, 1, m), np.hanning(24), "same")
        syll = (np.sin(2 * np.pi * 4 * np.arange(m) / SR) > -0.2).astype(float)
        audio[i:i + m] += 0.02 * band / (np.std(band) + 1e-9) * syll
    return np.clip(audio, -1, 1).astype(np.float32)


# -- the backend ----------------------------------------------------------------------
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    if port == 7842:
        return free_port()
    return port


class Backend:
    """A backend this script started, and only that."""

    def __init__(self, wake: bool, audio_file: str | None) -> None:
        self.port = free_port()
        self.token = secrets.token_urlsafe(24)
        self.data = Path(tempfile.mkdtemp(prefix="oculiz-idle-"))
        (self.data / "settings.json").write_text(json.dumps({
            "onboarding_done": True, "companion_enabled": True, "wake_word_enabled": wake,
        }), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("OCULIZ_")}
        env.update({
            "OCULIZ_PORT": str(self.port), "OCULIZ_DATA_DIR": str(self.data), "OCULIZ_API_TOKEN": self.token,
            "OCULIZ_FAKE_BRAIN": "1", "OCULIZ_TEST_NO_KEYCHAIN": "1", "OCULIZ_TEST_MUTE": "1",
            "OCULIZ_SHELL_SOCKET": str(self.data / "no-shell.sock"), "PYTHONUNBUFFERED": "1",
        })
        if audio_file:
            env[AUDIO_SWITCH] = audio_file
        self.log = open(self.data / "backend.log", "w", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, str(ROOT / "run_server.py")], cwd=str(ROOT), env=env,
                                     stdout=self.log, stderr=subprocess.STDOUT)

    def get(self, path: str) -> dict:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                     headers={"X-Oculiz-Token": self.token, "Host": f"127.0.0.1:{self.port}"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())

    def wait_ready(self, wake: bool, timeout: float = 180) -> dict:
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise RuntimeError(f"backend exited ({self.proc.returncode}); see {self.data / 'backend.log'}")
            try:
                cfg = self.get("/api/companion/config")
                last = cfg.get("wake")
                if not wake or (last or {}).get("running"):
                    return last or {}
            except OSError:
                pass
            time.sleep(1)
        raise RuntimeError(f"backend not ready in {timeout:.0f} s (wake: {last})")

    def stop(self) -> None:
        import psutil

        try:
            kids = psutil.Process(self.proc.pid).children(recursive=True)
        except psutil.Error:
            kids = []
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        for k in kids:  # only processes this backend started
            try:
                k.kill()
            except psutil.Error:
                pass
        self.log.close()
        shutil.rmtree(self.data, ignore_errors=True)


def sample(pid: int, minutes: float, interval: float) -> list[dict]:
    import psutil

    root = psutil.Process(pid)
    seen: dict[int, psutil.Process] = {}

    def procs():
        out = [root]
        try:
            out += root.children(recursive=True)
        except psutil.Error:
            pass
        for p in out:
            if p.pid not in seen:
                seen[p.pid] = p
                try:
                    p.cpu_percent(None)  # prime
                except psutil.Error:
                    pass
        return [seen[p.pid] for p in out]

    procs()
    samples = []
    end = time.monotonic() + minutes * 60
    while time.monotonic() < end:
        time.sleep(interval)
        cpu = rss = own = 0.0
        wakeups = 0
        n = 0
        for p in procs():
            try:
                cpu += p.cpu_percent(None)
                rss += p.memory_info().rss
                fp = footprint(p.pid)
                if fp:
                    own += fp[0]
                    wakeups += fp[1]
                n += 1
            except psutil.Error:
                pass
        samples.append({"t": round(time.monotonic(), 1), "cpu": round(cpu, 2), "mb": round(rss / 1e6, 1),
                        "own_mb": round(own / 1e6, 1), "wakeups": wakeups, "procs": n})
        print(f"  {len(samples):3d}  cpu {cpu:6.2f} %  rss {rss / 1e6:7.1f} MB  own {own / 1e6:7.1f} MB  ({n} proc)",
              flush=True)
    return samples


def footprint(pid: int) -> tuple[float, int] | None:
    """A process's own memory, and (macOS) its wakeups so far.

    macOS: phys_footprint from proc_pid_rusage, what Activity Monitor's Memory
    column shows: it counts compressed pages, which RSS leaves out (on a Mac
    short of memory RSS drops while the models are still there), plus idle
    and interrupt wakeups. Windows: private bytes (Task Manager's Memory).
    Linux: USS."""
    if sys.platform == "darwin":
        import ctypes

        fields = ("user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins", "wired_size",
                  "resident_size", "phys_footprint", "proc_start_abstime", "proc_exit_abstime",
                  "child_user_time", "child_system_time", "child_pkg_idle_wkups", "child_interrupt_wkups",
                  "child_pageins", "child_elapsed_abstime", "diskio_bytesread", "diskio_byteswritten")

        class RusageV2(ctypes.Structure):
            _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(f, ctypes.c_uint64) for f in fields]

        buf = RusageV2()
        if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(int(pid), 2, ctypes.byref(buf)) != 0:
            return None
        return float(buf.phys_footprint), int(buf.pkg_idle_wkups + buf.interrupt_wkups)
    import psutil

    try:
        p = psutil.Process(pid)
        if sys.platform == "win32":
            return float(p.memory_info().private), 0
        return float(p.memory_full_info().uss), 0
    except psutil.Error:
        return None


OWN_MB_IS = {"darwin": "footprint", "win32": "private"}.get(sys.platform, "USS")


def stats(values: list[float]) -> dict:
    v = sorted(values)
    if not v:
        return {"avg": None, "p95": None, "peak": None}
    return {"avg": round(sum(v) / len(v), 2), "p95": round(v[min(len(v) - 1, int(0.95 * len(v)))], 2),
            "peak": round(v[-1], 2)}


def run_state(state: str, minutes: float, interval: float, warmup: float, tmp: Path) -> dict:
    from backend.voice import fake_input

    audio_file = None
    if state == "silence":
        audio_file = str(tmp / "silence.wav")
        fake_input.write_wav(audio_file, make_silence())
    elif state == "noise":
        audio_file = str(tmp / "noise.wav")
        fake_input.write_wav(audio_file, make_noise())
    wake = state != "off"
    print(f"== {state}: starting a backend (wake {'on' if wake else 'off'})", flush=True)
    b = Backend(wake, audio_file)
    try:
        t0 = time.monotonic()
        status = b.wait_ready(wake)
        ready_s = time.monotonic() - t0
        print(f"   ready in {ready_s:.1f} s on port {b.port}; wake {status}; warming up {warmup:.0f} s", flush=True)
        time.sleep(warmup)
        samples = sample(b.proc.pid, minutes, interval)
        clog = b.data / "companion.log"
        wake_lines = sum(1 for line in (clog.read_text(errors="ignore").splitlines() if clog.exists() else [])
                         if "wake: heard" in line)
    finally:
        b.stop()
    return {"state": state, "minutes": minutes, "interval_s": interval, "warmup_s": warmup,
            "ready_s": round(ready_s, 1), "wake": status, "wakes": wake_lines,
            "cpu": stats([s["cpu"] for s in samples]), "mb": stats([s["mb"] for s in samples]),
            "own_mb": stats([s["own_mb"] for s in samples]), "own_mb_is": OWN_MB_IS,
            "wakeups_per_s": (round((samples[-1]["wakeups"] - samples[0]["wakeups"]) / max(1.0, samples[-1]["t"] - samples[0]["t"]), 1)
                              if sys.platform == "darwin" and len(samples) > 1 else None),
            "samples": samples}


# -- startup breakdown (item 6) -------------------------------------------------------
def _child_breakdown() -> None:
    """Runs in a fresh Python: each start-up step's RSS and time, in order."""
    import asyncio

    import psutil

    me = psutil.Process()
    rows = []

    def uss() -> float:
        try:
            return me.memory_full_info().uss
        except psutil.Error:
            return 0.0

    def step(name, fn):
        a = me.memory_info().rss
        ua = uss()
        t = time.perf_counter()
        try:
            r = fn()
            if asyncio.iscoroutine(r):
                asyncio.run(r)
            err = None
        except Exception as e:  # report it, keep going
            err = f"{type(e).__name__}: {e}"[:120]
        rows.append({"step": name, "mb": round((me.memory_info().rss - a) / 1e6, 1),
                     "uss_mb": round((uss() - ua) / 1e6, 1),
                     "s": round(time.perf_counter() - t, 2), "error": err,
                     "total_mb": round(me.memory_info().rss / 1e6, 1), "total_uss_mb": round(uss() / 1e6, 1)})

    rows.append({"step": "python", "mb": round(me.memory_info().rss / 1e6, 1), "uss_mb": round(uss() / 1e6, 1),
                 "s": 0, "error": None, "total_mb": round(me.memory_info().rss / 1e6, 1),
                 "total_uss_mb": round(uss() / 1e6, 1)})
    step("import backend.main (the app, its routes and libraries)", lambda: __import__("backend.main"))
    from backend import capability_registry, oculiz_account
    from backend.connected_apps import service as connected_apps

    step("companion platform warm_up()",
         lambda: __import__("backend.companion.platform", fromlist=["get"]).get().warm_up())
    step("connected apps: statuses()", lambda: connected_apps.statuses(force=True)
         if connected_apps.mode() != "none" else None)
    step("connected AIs: registry.connected_tools()", capability_registry.connected_tools)
    step("guest pass: ensure_guest()", oculiz_account.ensure_guest)
    async def _scheduler():  # it needs the running loop, as in the backend
        __import__("backend.automations", fromlist=["x"]).start_scheduler()
        await asyncio.sleep(0.2)

    step("automations: start_scheduler()", _scheduler)
    from backend.voice import stt

    step("Whisper base (faster-whisper, int8)", stt._get_model)
    import numpy as np

    step("Whisper's first transcription (2.6 s)",
         lambda: list(stt._get_model().transcribe(np.zeros(int(2.6 * SR), np.float32), beam_size=1, language="en")[0]))
    from backend.voice import natural, tts

    step("system voice worker (tts._ensure_worker)", tts._ensure_worker)
    step("natural voice (Kokoro int8) load", natural.warm)
    step("natural voice: first sentence",
         lambda: natural._load() and natural._load().create("Hello, I'm ready.", voice="af_heart", speed=1.0, lang="en-us")
         if natural.available() else None)
    print(json.dumps(rows))


def startup_breakdown() -> list[dict]:
    data = Path(tempfile.mkdtemp(prefix="oculiz-idle-"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("OCULIZ_")}
    env.update({"OCULIZ_DATA_DIR": str(data), "OCULIZ_FAKE_BRAIN": "1", "OCULIZ_TEST_NO_KEYCHAIN": "1",
                "OCULIZ_TEST_MUTE": "1", "OCULIZ_API_TOKEN": "x", "OCULIZ_PORT": str(free_port())})
    try:
        out = subprocess.run([sys.executable, __file__, "--_child"], cwd=str(ROOT), env=env,
                             capture_output=True, text=True, timeout=600)
    finally:
        shutil.rmtree(data, ignore_errors=True)
    rows = json.loads(out.stdout.strip().splitlines()[-1])
    for r in rows:
        print(f"  {r['step']:58s} RSS {r['mb']:+7.1f}  USS {r['uss_mb']:+7.1f} MB  {r['s']:5.2f} s"
              f"  (total RSS {r['total_mb']:.0f} / USS {r['total_uss_mb']:.0f} MB)"
              + (f"  ! {r['error']}" if r["error"] else ""))
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", choices=["off", "silence", "noise", "all"], default="all")
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--warmup", type=float, default=30.0, help="seconds after ready before sampling")
    ap.add_argument("--max-cpu", type=float, default=None, help="fail when the average CPU %% is above this")
    ap.add_argument("--max-mb", type=float, default=None, help="fail when peak memory (MB) is above this")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default=None, help="results JSON (default eval/results/<date>-idle-cost-<label>.json)")
    ap.add_argument("--startup", action="store_true", help="only the start-up breakdown")
    ap.add_argument("--_child", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a._child:
        _child_breakdown()
        return 0
    if a.startup:
        print("== start-up, step by step (a fresh Python, fake brain, temp data)")
        startup_breakdown()
        return 0

    states = ["off", "silence", "noise"] if a.state == "all" else [a.state]
    tmp = Path(tempfile.mkdtemp(prefix="oculiz-idle-audio-"))
    results = []
    try:
        for s in states:
            results.append(run_state(s, a.minutes, a.interval, a.warmup, tmp))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    failed = []
    print(f"\nstate     cpu avg   p95    peak  | RSS MB avg  p95   peak  | {OWN_MB_IS} MB avg  p95  peak | wakeups/s | wakes")
    for r in results:
        c, m, u = r["cpu"], r["mb"], r["own_mb"]
        print(f"{r['state']:8s} {c['avg']:7.2f} {c['p95']:6.2f} {c['peak']:6.2f}  | {m['avg']:8.0f} {m['p95']:5.0f} {m['peak']:6.0f}"
              f"  | {u['avg']:12.0f} {u['p95']:5.0f} {u['peak']:5.0f} | {r['wakeups_per_s']} | {r['wakes']}")
        if a.max_cpu is not None and c["avg"] is not None and c["avg"] > a.max_cpu:
            failed.append(f"{r['state']}: CPU average {c['avg']} % > {a.max_cpu} %")
        if a.max_mb is not None and m["peak"] is not None and m["peak"] > a.max_mb:
            failed.append(f"{r['state']}: memory peak {m['peak']} MB > {a.max_mb} MB")

    out = Path(a.out) if a.out else ROOT / "eval" / "results" / (
        f"{dt.date.today().isoformat()}-idle-cost{'-' + a.label if a.label else ''}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"platform": sys.platform, "cpu_count": os.cpu_count(), "max_cpu": a.max_cpu,
                               "max_mb": a.max_mb, "failed": failed, "states": results}, indent=1), encoding="utf-8")
    print(f"\nwrote {out}")
    for f in failed:
        print("FAIL", f)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
