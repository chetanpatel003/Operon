"""F30 step 5: what loading the voice models on first use costs the user.

The same 5 spoken requests (tests/wake_clips/requests/, made by
tests/wake_clips/make_clips.py) in a fresh Python each mode, through the
backend's own hooks (backend/voice/preload.py), no microphone:

  key down  -> preload.on_key_down()        (Whisper starts loading, lazy mode)
  speaking  -> wait as long as the clip lasts
  key up    -> session.transcribe(clip)     => key-up to transcript
  turn      -> preload.on_turn_start()      (the natural voice starts loading)
  model     -> wait --model-ms (the model's answer; 0 = the fake brain)
  speech    -> the first phrase from the natural voice => key-up to first spoken word

Modes: eager (voice_load_on_use off: everything loaded at start-up, as
before; measured after start-up finished) and lazy (on: nothing loaded until
the first key down). 2 s between requests.

    .venv/bin/python scripts/first_use_latency.py --model-ms 0 --model-ms 1000
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUESTS = ROOT / "tests" / "wake_clips" / "requests"
ANSWER = "Sure. Open the File menu, then choose New Folder."


def _child(mode: str, model_ms: int) -> None:
    sys.path.insert(0, str(ROOT))
    data = Path(os.environ["OCULIZ_DATA_DIR"])
    (data / "settings.json").write_text(json.dumps({
        "voice_load_on_use": mode == "lazy", "wake_word_enabled": False, "onboarding_done": True,
        "companion_voice_provider": "natural",
    }), encoding="utf-8")
    from backend.companion import session
    from backend.voice import fake_input, natural, preload

    t = time.perf_counter()
    preload.startup()
    preload.wait_idle(120)  # eager: start-up's loads are finished before the user speaks
    startup_s = time.perf_counter() - t
    rows = []
    for f in sorted(REQUESTS.glob("req-*.wav")):
        audio = fake_input.read_wav(str(f))
        preload.on_key_down()
        time.sleep(audio.size / 16000)  # the user speaking, key held
        up = time.perf_counter()
        text = session.transcribe(audio)
        t_text = time.perf_counter()
        preload.on_turn_start()
        time.sleep(model_ms / 1000)
        next(iter(natural.stream_pcm(ANSWER)))
        t_word = time.perf_counter()
        rows.append({"clip": f.name, "speech_s": round(audio.size / 16000, 2), "text": text,
                     "to_transcript_ms": round((t_text - up) * 1000), "to_first_word_ms": round((t_word - up) * 1000)})
        time.sleep(2)
    print(json.dumps({"mode": mode, "model_ms": model_ms, "startup_s": round(startup_s, 2), "rows": rows}))


def run(mode: str, model_ms: int) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("OCULIZ_")}
    with tempfile.TemporaryDirectory(prefix="oculiz-latency-") as d:
        env.update({"OCULIZ_DATA_DIR": d, "OCULIZ_FAKE_BRAIN": "1", "OCULIZ_TEST_NO_KEYCHAIN": "1",
                    "HF_HUB_OFFLINE": "1"})
        out = subprocess.run([sys.executable, __file__, "--_child", mode, str(model_ms)], cwd=str(ROOT), env=env,
                             capture_output=True, text=True, timeout=900)
    if out.returncode != 0:
        raise RuntimeError(out.stderr[-2000:])
    return json.loads(out.stdout.strip().splitlines()[-1])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model-ms", type=int, action="append", help="the model's answer time (repeatable)")
    ap.add_argument("--max-worse-ms", type=int, default=300)
    ap.add_argument("--out", default=None)
    ap.add_argument("--_child", nargs=2, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a._child:
        _child(a._child[0], int(a._child[1]))
        return 0
    if not list(REQUESTS.glob("req-*.wav")):
        print("no requests: run tests/wake_clips/make_clips.py")
        return 1
    results = []
    worse = []
    for ms in a.model_ms or [0]:
        eager, lazy = run("eager", ms), run("lazy", ms)
        results += [eager, lazy]
        print(f"\nmodel answer {ms} ms (start-up: eager {eager['startup_s']} s, lazy {lazy['startup_s']} s)")
        print("request   speech |  to transcript  eager  lazy  diff |  to first word  eager  lazy  diff")
        for e, z in zip(eager["rows"], lazy["rows"]):
            dt_ = z["to_transcript_ms"] - e["to_transcript_ms"]
            dw = z["to_first_word_ms"] - e["to_first_word_ms"]
            print(f"{e['clip']:10s} {e['speech_s']:5.1f} | {'':14s} {e['to_transcript_ms']:5d} {z['to_transcript_ms']:5d} "
                  f"{dt_:+5d} | {'':14s} {e['to_first_word_ms']:5d} {z['to_first_word_ms']:5d} {dw:+5d}")
            for name, d in (("key-up to transcript", dt_), ("key-up to first spoken word", dw)):
                if d > a.max_worse_ms:
                    worse.append(f"model {ms} ms, {e['clip']}: {name} {d:+d} ms")
    out = Path(a.out) if a.out else ROOT / "eval" / "results" / f"{time.strftime('%Y-%m-%d')}-first-use-latency.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"max_worse_ms": a.max_worse_ms, "worse": worse, "runs": results}, indent=1),
                   encoding="utf-8")
    print(f"\nwrote {out}")
    for w in worse:
        print("WORSE", w)
    return 1 if worse else 0


if __name__ == "__main__":
    sys.exit(main())
