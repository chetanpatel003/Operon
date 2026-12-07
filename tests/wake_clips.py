"""Wake-word clips: false wakes and misses of "Hey Oculiz" (phase 7.6, F30).

Runs the real listener (backend/companion/wake.py: its energy detector,
_detect, then Whisper and the phrase match, _check) on recorded clips,
offline: blocks go in as fast as they're handled, no microphone, no real-time
wait. Each clip has 3 s of room sound before it (so the detector's noise
floor settles, as it has in real life) and 1.5 s after.

Clips:
  tests/wake_clips/synth/  made by make_clips.py with the natural voice,
                           mixed at three levels: quiet, office, loud.
  tests/wake_clips/real/   recordings (docs/idle-cost.md: wake-NN.wav says
                           "Hey Oculiz", other-NN.wav doesn't), as recorded,
                           when present.

    .venv/bin/python tests/wake_clips.py --label before
    .venv/bin/python tests/wake_clips.py --baseline eval/results/<file>.json   # exit 1 if worse

Needs the Whisper model (faster-whisper base) on this computer; never
downloads it (HF_HUB_OFFLINE). Writes eval/results/<date>-wake-clips-<label>.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import queue
import sys
import tempfile
import time
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CLIPS = HERE / "wake_clips"
SR = 16000
BLOCK = 480
LEVELS = {"quiet": 0.0, "office": 1.0, "loud": 3.0}


def _setup_env() -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ["OCULIZ_DATA_DIR"] = tempfile.mkdtemp(prefix="oculiz-wakeclips-")
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts"))


def clips() -> list[dict]:
    """Every clip: its file, kind (wake/other), source (synth/real)."""
    out = []
    for source in ("synth", "real"):
        d = CLIPS / source
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.wav")):
            kind = "wake" if f.name.startswith("wake-") else "other" if f.name.startswith("other-") else None
            if kind:
                out.append({"file": f, "kind": kind, "source": source})
    return out


class _Feed(queue.Queue):
    """The listener's block queue; empty means the clip is over: stop _detect."""

    def __init__(self, listener) -> None:
        super().__init__()
        self.listener = listener

    def get(self, block=True, timeout=None):
        try:
            return super().get(block=False)
        except queue.Empty:
            self.listener._stop.set()
            raise


def make_listener():
    from backend.companion import platform, wake

    class Stub:
        def cursor(self):
            return (0, 0)

    platform.get = lambda: Stub()  # _check asks where the pointer is when it wakes

    class Offline(wake.WakeListener):
        def __init__(self) -> None:
            super().__init__()
            self.events: list[dict] = []
            self.checks = 0
            self._fake = True  # no microphone checks in _detect

        def _paused(self) -> bool:
            return False

        def publish(self, ev: dict) -> None:
            self.events.append(ev)

    return Offline()


def run_one(lis, audio: np.ndarray) -> dict:
    """One clip through _detect then _check. Returns what happened."""
    lis.events.clear()
    lis.last_wake_at = 0.0
    lis._pause_until = 0.0
    while not lis._bursts.empty():
        lis._bursts.get_nowait()
    feed = _Feed(lis)
    n = audio.size // BLOCK * BLOCK
    for b in audio[:n].reshape(-1, BLOCK):
        feed.put(b.copy())
    lis._stop.clear()
    lis._detect(feed)
    lis._stop.clear()
    bursts = 0
    t = time.perf_counter()
    while not lis._bursts.empty():
        burst = lis._bursts.get_nowait()
        if burst is None:
            continue
        bursts += 1
        lis.checks += 1
        lis._check(burst)
    return {"woke": bool(lis.events), "bursts": bursts, "check_s": round(time.perf_counter() - t, 2),
            "heard": lis.last_heard if lis.events else ""}


def with_room(clip: np.ndarray, level: float, seed: int) -> np.ndarray:
    import idle_cost

    pre, post = 3.0, 1.5
    total = pre + clip.size / SR + post
    room = idle_cost.make_silence(total, seed=seed)
    if level:
        noise = idle_cost.make_noise(max(total, 30.0), seed=seed)[: room.size]
        room = room + level * noise
    out = room.copy()
    i = int(pre * SR)
    out[i:i + clip.size] += clip
    return np.clip(out, -1, 1).astype(np.float32)


def evaluate(label: str = "") -> dict:
    from backend.voice import fake_input

    lis = make_listener()
    rows = []
    for c in clips():
        audio = fake_input.read_wav(str(c["file"]))
        levels = LEVELS if c["source"] == "synth" else {"as recorded": None}
        for name, level in levels.items():
            mixed = audio if level is None else with_room(audio, level, seed=zlib.crc32(c["file"].name.encode()) % 1000)
            r = run_one(lis, mixed)
            rows.append({"clip": c["file"].name, "kind": c["kind"], "source": c["source"], "level": name, **r})
            mark = "ok " if r["woke"] == (c["kind"] == "wake") else "BAD"
            print(f"  {mark} {c['source']:5s} {name:11s} {c['file'].name:32s} woke={r['woke']!s:5s} "
                  f"bursts={r['bursts']} {r['heard']!r}", flush=True)
    groups: dict[str, dict] = {}
    for r in rows:
        g = groups.setdefault(f"{r['source']}/{r['level']}", {"wake": 0, "misses": 0, "other": 0, "false_wakes": 0,
                                                             "bursts": 0})
        g["bursts"] += r["bursts"]
        if r["kind"] == "wake":
            g["wake"] += 1
            g["misses"] += 0 if r["woke"] else 1
        else:
            g["other"] += 1
            g["false_wakes"] += 1 if r["woke"] else 0
    total = {k: sum(g[k] for g in groups.values()) for k in ("wake", "misses", "other", "false_wakes", "bursts")}
    return {"label": label, "groups": groups, "total": total, "whisper_runs": lis.checks, "rows": rows}


def worse_than(result: dict, baseline: dict) -> list[str]:
    out = []
    for name, g in result["groups"].items():
        b = baseline["groups"].get(name)
        if not b:
            continue
        for k in ("misses", "false_wakes"):
            if g[k] > b[k]:
                out.append(f"{name}: {k} {g[k]} > {b[k]} before")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", default="")
    ap.add_argument("--baseline", default=None, help="a saved result: exit 1 if any group has more misses or false wakes")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    _setup_env()
    if not clips():
        print("no clips: run tests/wake_clips/make_clips.py")
        return 1
    res = evaluate(a.label)
    print("\ngroup               wake  misses | other  false wakes | bursts")
    for name, g in res["groups"].items():
        print(f"{name:18s} {g['wake']:5d} {g['misses']:7d} | {g['other']:5d} {g['false_wakes']:12d} | {g['bursts']}")
    t = res["total"]
    print(f"{'total':18s} {t['wake']:5d} {t['misses']:7d} | {t['other']:5d} {t['false_wakes']:12d} | {t['bursts']}")
    out = Path(a.out) if a.out else ROOT / "eval" / "results" / (
        f"{dt.date.today().isoformat()}-wake-clips{'-' + a.label if a.label else ''}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(f"wrote {out}")
    if a.baseline:
        bad = worse_than(res, json.loads(Path(a.baseline).read_text()))
        for b in bad:
            print("WORSE", b)
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
